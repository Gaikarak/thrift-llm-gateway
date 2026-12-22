# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.1.0]

- Cost-aware LLM gateway: difficulty routing, scope-isolated semantic cache, circuit breakers and failover.
- Cache lookup indexed by scope and literals with lazy TTL expiry: a miss at 2,000 entries went from 16,625 us to about 6 us (worst case 20,932 us to 3,210 us). Benchmarks and before/after output in `bench/` and `docs/proof/`.
- CI on Python 3.11 and 3.12 with ruff; 15 tests including cache invariants.
- 15 tests in CI. Dependabot, CodeQL, security policy, contributing guide, templates and pre-commit added.
