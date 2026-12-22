"""Micro-benchmark: semantic cache lookup latency as the cache fills.

Run:  python bench/bench_cache.py
Prints median and p95 lookup time (microseconds) for misses and hits at several cache sizes.
"""

import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gateway.cache import SemanticCache  # noqa: E402

TOPICS = [
    "refund policy",
    "shipping times",
    "password reset",
    "invoice export",
    "api rate limits",
    "data retention",
]


def prompt(i: int) -> str:
    return f"How does the {TOPICS[i % len(TOPICS)]} work for customer ticket {i} on the enterprise plan?"


def timed(fn, n):
    xs = []
    for i in range(n):
        t = time.perf_counter()
        fn(i)
        xs.append((time.perf_counter() - t) * 1e6)
    xs.sort()
    return statistics.median(xs), xs[int(len(xs) * 0.95)]


WORDS = [
    "alpha",
    "bravo",
    "cedar",
    "delta",
    "ember",
    "fjord",
    "grove",
    "haven",
    "iris",
    "jade",
    "krill",
    "lumen",
    "mango",
    "nectar",
    "onyx",
    "pearl",
    "quartz",
    "raven",
    "sable",
    "tundra",
    "umber",
    "vivid",
    "wren",
    "xenon",
]


def prompt_no_digits(i: int) -> str:
    """Worst case for the literal index: no numbers, so every entry shares one bucket."""
    a, b, c = WORDS[i % 24], WORDS[(i // 24) % 24], WORDS[(i // 576) % 24]
    return f"Explain how {a} relates to {b} when handling {c} requests for the enterprise plan"


def run(size: int, probes: int = 200, make=prompt, unrelated=None):
    c = SemanticCache(max_items=size + 10)
    for i in range(size):
        c.put(make(i), f"a{i}")
    unrelated = unrelated or (
        lambda i: f"Unrelated question number {size + 1000 + i} about quarterly planning"
    )
    miss = timed(lambda i: c.get(unrelated(i)), probes)
    hit = timed(lambda i: c.get(make(i % size)), probes)
    return miss, hit


if __name__ == "__main__":
    head = (
        f"{'items':>7} | {'miss p50':>10} {'miss p95':>10} | {'hit p50':>9} {'hit p95':>9}   (microseconds)"
    )
    print("prompts containing numbers (typical):")
    print(head)
    for size in (100, 500, 1000, 2000):
        (m50, m95), (h50, h95) = run(size)
        print(f"{size:>7} | {m50:>10.0f} {m95:>10.0f} | {h50:>9.0f} {h95:>9.0f}")
    print("\nprompts with no numbers (worst case, one shared bucket):")
    print(head)
    for size in (100, 500, 1000, 2000):
        (m50, m95), (h50, h95) = run(
            size,
            make=prompt_no_digits,
            unrelated=lambda i: f"Describe the weather pattern {WORDS[i % 24]} over mountains",
        )
        print(f"{size:>7} | {m50:>10.0f} {m95:>10.0f} | {h50:>9.0f} {h95:>9.0f}")
