import json
import threading
import urllib.request
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from gateway.breaker import CircuitBreaker
from gateway.cache import SemanticCache
from gateway.core import Gateway
from gateway.http import make_server
from gateway.providers import FakeProvider, ProviderError
from gateway.router import pick_tier


class Clk:
    t = 0.0

    def __call__(self):
        return self.t


def tiers(small=None, medium=None, large=None):
    return {
        "small": small or [FakeProvider("s1")],
        "medium": medium or [FakeProvider("m1")],
        "large": large or [FakeProvider("l1")],
    }


def tracer():
    ex = InMemorySpanExporter()
    tp = TracerProvider()
    tp.add_span_processor(SimpleSpanProcessor(ex))
    return tp.get_tracer("t"), ex


def test_router_tiers():
    assert pick_tier("What is the capital of France?") == "small"
    assert pick_tier("Refactor this module and explain the architecture trade-offs step by step") == "large"
    assert pick_tier("Debug why this list is slow:\n```python\ndef f(x): return sorted(x)\n```") in (
        "medium",
        "large",
    )


def test_easy_goes_small_hard_goes_large_cost_is_lower_than_baseline():
    gw = Gateway(tiers())
    a = gw.complete("What is the capital of France?")
    b = gw.complete("Design a concurrent algorithm and prove it correct step by step")
    assert a["tier"] == "small" and b["tier"] == "large"
    assert a["cost"] < b["cost"] and gw.stats.cost < gw.stats.baseline_cost


def test_cascade_escalates_when_cheap_model_gives_weak_answer():
    weak_small = FakeProvider("s1", quality=0.2)
    gw = Gateway(tiers(small=[weak_small]))
    r = gw.complete("implement a thing", force_tier="small")  # weak model answers "I'm not sure."
    assert r["tier"] == "medium" and r["escalated"] and gw.stats.escalations == 1
    assert r["cost"] > 0  # we paid for the failed small attempt too


def test_semantic_cache_exact_near_miss_and_scope():
    gw = Gateway(tiers(), cache=SemanticCache(threshold=0.9))
    p = "What is the capital of France please?"
    first = gw.complete(p)
    assert gw.complete(p)["tier"] == "cache"
    assert gw.complete("What is the capital of France please??")["tier"] == "cache"  # near-duplicate
    assert (
        gw.complete("What is the capital of Germany please?")["tier"] != "cache"
    )  # different meaning must miss
    assert gw.complete(p, scope="tenant-b")["tier"] != "cache"  # tenants never share answers
    assert gw.stats.cache_hits == 2 and first["tier"] != "cache"


def test_cache_never_conflates_prompts_that_differ_only_by_a_number():
    """Regression: found by the synthetic benchmark (29 of 30 distinct hard prompts were answered from one cached entry)."""
    cache = SemanticCache(threshold=0.9)
    cache.put("Design a concurrent algorithm number 3 and prove it correct step by step", "answer-3")
    assert cache.get("Design a concurrent algorithm number 7 and prove it correct step by step") is None
    assert (
        cache.get("Design a concurrent algorithm number 3 and prove it correct step by step!")[0]
        == "answer-3"
    )


def test_cache_ttl_expiry():
    c = Clk()
    cache = SemanticCache(ttl_s=10, clock=c)
    cache.put("hello there friend", "hi")
    assert cache.get("hello there friend")
    c.t = 11
    assert cache.get("hello there friend") is None


def test_breaker_state_machine():
    c = Clk()
    b = CircuitBreaker(threshold=2, cooldown_s=10, clock=c)
    assert b.allow()
    b.failure()
    b.failure()
    assert b.state == "open" and not b.allow()
    c.t = 11
    assert b.state == "half_open" and b.allow() and not b.allow()  # a single probe only
    b.failure()
    assert b.state == "open"  # failed probe re-opens
    c.t = 22
    assert b.allow()
    b.success()
    assert b.state == "closed"


def test_failover_and_open_breaker_stops_hammering_a_dead_provider():
    dead, backup = FakeProvider("dead", fail=True), FakeProvider("backup")
    c = Clk()
    gw = Gateway(
        tiers(small=[dead, backup]),
        breaker_factory=lambda: CircuitBreaker(threshold=3, cooldown_s=60, clock=c),
    )
    for i in range(10):
        assert gw.complete(f"What is item {i}?")["provider"] == "backup"
    assert dead.calls == 3  # tried 3x, then the breaker shielded it for the other 7
    assert gw.stats.failovers >= 10


def test_total_outage_raises_not_hangs():
    gw = Gateway(
        {
            "small": [FakeProvider("a", fail=True)],
            "medium": [FakeProvider("b", fail=True)],
            "large": [FakeProvider("c", fail=True)],
        }
    )
    with pytest.raises(ProviderError):
        gw.complete("What is x?")


def test_every_hop_is_traced_with_cost_attributes():
    tr, ex = tracer()
    gw = Gateway(tiers(), cache=SemanticCache(), tracer=tr)
    gw.complete("What is the capital of France?")
    names = [s.name for s in ex.get_finished_spans()]
    assert {"gateway.request", "cache.lookup", "router.decide", "provider.call", "validate"} <= set(names)
    root = [s for s in ex.get_finished_spans() if s.name == "gateway.request"][0]
    call = [s for s in ex.get_finished_spans() if s.name == "provider.call"][0]
    assert (
        root.attributes["cost.usd"] > 0
        and call.attributes["llm.tokens.in"] > 0
        and call.attributes["breaker.state"] == "closed"
    )
    # all spans belong to ONE trace
    assert len({s.context.trace_id for s in ex.get_finished_spans()}) == 1


def test_synthetic_workload_unit_economics():
    """1000 requests: 70% easy / 20% medium / 10% hard, 35% repeated prompts. Prices are EXAMPLE prices."""
    import random

    rng = random.Random(7)
    easy = [f"What is the definition of term number {i}?" for i in range(200)]
    med = [f"Summarize and analyze document section {i} for key risks" for i in range(60)]
    hard = [f"Design a concurrent algorithm number {i} and prove it correct step by step" for i in range(30)]
    gw = Gateway(tiers(), cache=SemanticCache(threshold=0.95, max_items=5000))
    pool = easy * 3 + med * 3 + hard * 3
    for _ in range(1000):
        gw.complete(rng.choice(pool))
    s = gw.stats
    saving = 1 - s.cost / (s.baseline_cost or 1)
    print(
        f"cache_hit={s.cache_hits / s.requests:.1%} by_tier={s.by_tier} cost=${s.cost:.4f} always-large-no-cache baseline "
        f"(for non-cached calls)=${s.baseline_cost:.4f} routing saving on paid calls={saving:.1%}"
    )
    assert s.cost < s.baseline_cost and s.cache_hits > 300 and s.by_tier.get("large", 0) > 20


def test_http_front():
    gw = Gateway(tiers())
    srv = make_server(gw)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(obj):
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/complete", data=json.dumps(obj).encode(), method="POST"
        )
        try:
            return urllib.request.urlopen(req).status, json.load(urllib.request.urlopen(req))
        except urllib.error.HTTPError as e:
            return e.code, None

    assert post({"prompt": "What is two plus two?"})[0] == 200
    assert post({"nope": 1})[0] == 400
    srv.shutdown()


# ---- cache index invariants (added with the literal-index optimisation) ----
def _clocked():
    class C:
        t = 0

        def __call__(self):
            return self.t

    return C()


def test_cache_expired_entry_is_never_returned_and_is_removed():
    clk = _clocked()
    c = SemanticCache(ttl_s=10, clock=clk)
    c.put("reset my password please", "a")
    clk.t = 5
    assert c.get("reset my password please")[0] == "a"
    clk.t = 11
    assert c.get("reset my password please") is None
    assert len(c.items) == 0 and not c._index


def test_cache_scope_isolation_and_reput_moves_scope():
    c = SemanticCache()
    c.put("what is the refund window", "A", scope="tenant-a")
    assert c.get("what is the refund window", scope="tenant-b") is None
    c.put("what is the refund window", "B", scope="tenant-b")  # same prompt re-put under a new scope
    assert c.get("what is the refund window", scope="tenant-b")[0] == "B"
    assert c.get("what is the refund window", scope="tenant-a") is None
    assert sum(len(b) for b in c._index.values()) == len(c.items) == 1


def test_cache_eviction_keeps_index_consistent():
    c = SemanticCache(max_items=3)
    for i in range(10):
        c.put(f"distinct prompt number {i} about topic", f"a{i}")
    assert len(c.items) == 3
    assert sum(len(b) for b in c._index.values()) == 3
    assert c.get("distinct prompt number 9 about topic")[0] == "a9"
    assert c.get("distinct prompt number 0 about topic") is None
