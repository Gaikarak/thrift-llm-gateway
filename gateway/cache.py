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
    def __init__(self, threshold=0.92, ttl_s=3600, max_items=2000, embedder=None, clock=time.time):
        self.th, self.ttl, self.max, self.emb, self.clock = threshold, ttl_s, max_items, embedder or HashEmbedder(), clock
        self.items: OrderedDict[str, tuple[np.ndarray, str, float, str]] = OrderedDict()   # prompt -> (vec, answer, ts, scope)

    def get(self, prompt: str, scope: str = "") -> tuple[str, float] | None:
        now = self.clock()
        for k in [k for k, v in self.items.items() if now - v[2] > self.ttl]:
            del self.items[k]
        hit = self.items.get(prompt)
        if hit and hit[3] == scope:
            self.items.move_to_end(prompt)
            return hit[1], 1.0
        if not self.items:
            return None
        q = self.emb.embed(prompt)
        lit = literals(prompt)
        best, best_s = None, -1.0
        for k, (v, a, ts, sc) in self.items.items():
            if sc != scope or literals(k) != lit:      # guard: embedding similarity alone conflated "item 3" with "item 7"
                continue
            s = float(v @ q)
            if s > best_s:
                best, best_s = k, s
        if best is not None and best_s >= self.th:
            self.items.move_to_end(best)
            return self.items[best][1], best_s
        return None

    def put(self, prompt: str, answer: str, scope: str = ""):
        self.items[prompt] = (self.emb.embed(prompt), answer, self.clock(), scope)
        self.items.move_to_end(prompt)
        while len(self.items) > self.max:
            self.items.popitem(last=False)
