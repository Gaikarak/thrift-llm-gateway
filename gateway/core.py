"""Gateway: cache -> route -> (breaker-guarded provider call, cascade on weak answer) -> record cost.
Every hop is an OpenTelemetry span; every span carries the numbers you need to debug cost."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from opentelemetry import trace

from .breaker import CircuitBreaker
from .cache import SemanticCache
from .providers import ProviderError
from .router import TIERS, pick_tier

# EXAMPLE prices (USD per 1M tokens). Replace with your contracted rates before trusting any number.
DEFAULT_PRICES = {"small": (0.15, 0.60), "medium": (1.00, 4.00), "large": (5.00, 25.00)}
BAD = ("i'm not sure", "i cannot", "as an ai")


def default_validator(prompt: str, text: str) -> bool:
    t = text.strip().lower()
    return bool(t) and not any(b in t for b in BAD)


@dataclass
class Stats:
    requests: int = 0
    cache_hits: int = 0
    escalations: int = 0
    failovers: int = 0
    cost: float = 0.0
    baseline_cost: float = 0.0  # what always-largest would have cost for the same tokens
    by_tier: dict = field(default_factory=dict)


class Gateway:
    def __init__(
        self,
        providers: dict[str, list],
        prices=None,
        cache: SemanticCache | None = None,
        validator=default_validator,
        breaker_factory=lambda: CircuitBreaker(),
        tracer=None,
    ):
        """providers: tier -> ordered list of providers (first = primary, rest = failover)."""
        self.providers, self.prices = providers, prices or DEFAULT_PRICES
        self.cache, self.validate = cache, validator
        self.breakers = {p.name: breaker_factory() for ps in providers.values() for p in ps}
        self.tracer = tracer or trace.get_tracer("llm-gateway")
        self.stats = Stats()

    def _cost(self, tier, cin, cout):
        pi, po = self.prices[tier]
        return (cin * pi + cout * po) / 1e6

    def complete(self, prompt: str, scope: str = "", force_tier: str | None = None) -> dict:
        s = self.stats
        s.requests += 1
        with self.tracer.start_as_current_span("gateway.request") as root:
            root.set_attribute("prompt.chars", len(prompt))
            if self.cache:
                with self.tracer.start_as_current_span("cache.lookup") as sp:
                    hit = self.cache.get(prompt, scope)
                    sp.set_attribute("cache.hit", hit is not None)
                    if hit:
                        sp.set_attribute("cache.similarity", hit[1])
                if hit:
                    s.cache_hits += 1
                    root.set_attribute("cost.usd", 0.0)
                    return {"text": hit[0], "tier": "cache", "cost": 0.0, "cache_similarity": hit[1]}
            with self.tracer.start_as_current_span("router.decide") as sp:
                tier = force_tier or pick_tier(prompt)
                sp.set_attribute("router.tier", tier)
            total_cost, last_err = 0.0, None
            for t in TIERS[TIERS.index(tier) :]:  # cascade: only ever escalate UP, bounded by tier list
                comp, used = self._call_tier(t, prompt)
                if comp is None:
                    last_err = f"tier {t} unavailable"
                    continue
                c = self._cost(t, comp.in_tokens, comp.out_tokens)
                total_cost += c
                s.baseline_cost += (
                    self._cost("large", comp.in_tokens, comp.out_tokens)
                    if t == tier or total_cost == c
                    else 0
                )
                s.by_tier[t] = s.by_tier.get(t, 0) + 1
                with self.tracer.start_as_current_span("validate") as sp:
                    ok = self.validate(prompt, comp.text)
                    sp.set_attribute("validate.ok", ok)
                if ok or t == TIERS[-1]:
                    s.cost += total_cost
                    if ok and self.cache:
                        self.cache.put(prompt, comp.text, scope)
                    root.set_attribute("cost.usd", total_cost)
                    root.set_attribute("router.final_tier", t)
                    return {
                        "text": comp.text,
                        "tier": t,
                        "provider": used,
                        "cost": total_cost,
                        "escalated": t != tier,
                    }
                s.escalations += 1
            s.cost += total_cost
            root.set_attribute("error", True)
            raise ProviderError(last_err or "all tiers failed")

    def _call_tier(self, tier, prompt):
        for p in self.providers[tier]:
            br = self.breakers[p.name]
            with self.tracer.start_as_current_span("provider.call") as sp:
                sp.set_attribute("llm.provider", p.name)
                sp.set_attribute("llm.tier", tier)
                sp.set_attribute("breaker.state", br.state)
                if not br.allow():
                    sp.set_attribute("skipped", "breaker_open")
                    self.stats.failovers += 1
                    continue
                t0 = time.perf_counter()
                try:
                    comp = p.complete(prompt)
                except ProviderError as e:
                    br.failure()
                    sp.set_attribute("error", True)
                    sp.record_exception(e)
                    self.stats.failovers += 1
                    continue
                br.success()
                sp.set_attribute("llm.tokens.in", comp.in_tokens)
                sp.set_attribute("llm.tokens.out", comp.out_tokens)
                sp.set_attribute("latency.ms", (time.perf_counter() - t0) * 1000)
                return comp, p.name
        return None, None
