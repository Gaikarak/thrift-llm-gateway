"""Semantic cache: exact-match fast path + cosine similarity over embeddings. TTL + LRU bound.
A wrong hit is worse than a miss, so the threshold is conservative and configurable per request."""

import re
import time
from collections import OrderedDict

import numpy as np

from .embed import HashEmbedder


def literals(prompt: str) -> frozenset:
    """Numbers and identifiers-with-digits. Embeddings blur these; a different number is a different question."""
    return frozenset(re.findall(r"\d+(?:\.\d+)?|\b\w*\d\w*\b", prompt.lower()))


class SemanticCache:
    """Entries are indexed by (scope, literals) so a lookup only scores candidates that could legally match,
    and expiry is checked lazily on the entries a lookup touches, so latency does not grow with cache size."""

    def __init__(self, threshold=0.92, ttl_s=3600, max_items=2000, embedder=None, clock=time.time):
        self.th, self.ttl, self.max, self.emb, self.clock = (
            threshold,
            ttl_s,
            max_items,
            embedder or HashEmbedder(),
            clock,
        )
        # prompt -> (vec, answer, ts, scope, literals)
        self.items: OrderedDict[str, tuple[np.ndarray, str, float, str, frozenset]] = OrderedDict()
        self._index: dict[tuple[str, frozenset], dict[str, None]] = {}

    def _drop(self, key: str) -> None:
        _, _, _, scope, lit = self.items.pop(key)
        bucket = self._index.get((scope, lit))
        if bucket is not None:
            bucket.pop(key, None)
            if not bucket:
                del self._index[(scope, lit)]

    def _expired(self, entry, now: float) -> bool:
        return now - entry[2] > self.ttl

    def get(self, prompt: str, scope: str = "") -> tuple[str, float] | None:
        now = self.clock()
        hit = self.items.get(prompt)
        if hit is not None and self._expired(hit, now):
            self._drop(prompt)
            hit = None
        if hit is not None and hit[3] == scope:
            self.items.move_to_end(prompt)
            return hit[1], 1.0
        bucket = self._index.get(
            (scope, literals(prompt))
        )  # guard: embedding similarity alone conflated "item 3" with "item 7"
        if not bucket:
            return None
        q = self.emb.embed(prompt)
        best, best_s = None, -1.0
        for k in list(bucket):
            entry = self.items[k]
            if self._expired(entry, now):
                self._drop(k)
                continue
            s = float(entry[0] @ q)
            if s > best_s:
                best, best_s = k, s
        if best is not None and best_s >= self.th:
            self.items.move_to_end(best)
            return self.items[best][1], best_s
        return None

    def put(self, prompt: str, answer: str, scope: str = ""):
        if prompt in self.items:
            self._drop(prompt)
        lit = literals(prompt)
        self.items[prompt] = (self.emb.embed(prompt), answer, self.clock(), scope, lit)
        self._index.setdefault((scope, lit), {})[prompt] = None
        while len(self.items) > self.max:
            self._drop(next(iter(self.items)))
