# Cost-Aware Routing Gateway

[![CI](https://github.com/Gaikarak/thrift-llm-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/Gaikarak/thrift-llm-gateway/actions/workflows/ci.yml)

> **Part of [concord-agent-platform](https://github.com/Gaikarak/concord-agent-platform)**: this component is composed with eight others into one durable, approval-gated agent platform ([live demo](https://concord-agent-platform.onrender.com)).

Routes easy prompts to small models and hard ones to frontier models, with a semantic cache, per-provider circuit breakers, failover, a quality cascade, and OpenTelemetry spans on every hop.

## Architecture

```mermaid
flowchart LR
  REQ[request] --> CA{semantic cache<br/>scope-isolated}
  CA -- hit --> RESP[response, $0]
  CA -- miss --> RT[router: difficulty → tier]
  RT --> P["tier providers<br/>breaker-guarded, failover in order"]
  P --> VAL{valid answer?}
  VAL -- yes --> PUT[cache put] --> RESP
  VAL -- "no: escalate small→medium→large" --> P
  P -. all providers down .-> ERR[502]
```
Spans: `gateway.request` ▸ `cache.lookup` · `router.decide` · `provider.call` (provider, tier, tokens in/out, latency, breaker state) · `validate`. One trace per request; `cost.usd` on the root span.

## What is verified (12 tests, all pass)
Router tiers · cost below the always-frontier baseline · cascade escalates a weak small-model answer (and **charges for the failed attempt**) · cache: exact, near-duplicate, different-meaning miss, tenant isolation, TTL · breaker state machine incl. single half-open probe · a dead provider is hit exactly 3× then shielded for the next 7 requests while traffic fails over · total outage raises instead of hanging · all hops traced in a single trace with cost/token/breaker attributes · HTTP front.

**Synthetic workload (1000 requests; EXAMPLE prices, FakeProvider)**: cache hit rate 71.7%; paid calls routed small 196 / medium 58 / large 29; spend $0.0466 vs $0.2992 had every paid call gone to the large tier → **84.4% saving on paid calls**. This measures the *mechanism*; your numbers depend on your traffic mix, real prices, and how often small models actually pass validation.

## Teardown: what broke
**A wrong-answer cache bug the unit tests missed.** The first benchmark run showed 76.4% hits but only **1** large-tier call, though the workload had 30 distinct hard prompts. The hashing embedder rated "…algorithm number 7…" ≈ "…algorithm number 3…" above the 0.95 threshold, so 29 different questions got one cached answer. Fix: a literal-match guard (numbers/identifiers must be equal for a semantic hit) plus a regression test. A cache hit that's wrong is worse than a miss; the fix dropped the reported hit rate to 71.7%.

**Scope**: a transparent heuristic router with a validated cascade as the safety net. `FakeProvider` drives the tests; `OpenAICompatProvider` targets any OpenAI-compatible endpoint. Prices in `DEFAULT_PRICES` are configurable examples; set your contracted rates. Embeddings are a lexical hashing embedder, so keep the literal guard when you swap in a real model.

## Run
```
pip install -r requirements.txt && python -m pytest -q -s
```

## Evidence

- CI runs on every push and pull request on Python 3.11 and 3.12 (lint, format check, tests); the full test log is attached to each run. Status: the badge at the top of this page.
- [Recorded local run](docs/proof/test-run.txt) with the environment header: 15 passed in 0.81s.
- [Cache lookup benchmark](docs/proof/bench_cache_after.txt) against the [previous implementation](docs/proof/bench_cache_before.txt) (`python bench/bench_cache.py`). Median miss latency at 2,000 cached entries: 16,625 us before, 6 us after for typical prompts; 20,932 us before, 3,210 us after in the worst case of 2,000 number-free prompts that all share one bucket. Lookups now use a `(scope, literals)` index and lazy expiry instead of scanning every entry.

<a href="https://github.com/Gaikarak"><img src="https://raw.githubusercontent.com/Gaikarak/relapse/main/docs/images/signature.svg" alt="Designed and developed by Ak" width="260"></a>
