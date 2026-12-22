"""Deterministic hashing embedder (word + char-trigram features, L2-normalised).
Dependency-free and reproducible for tests. It is LEXICAL, not semantic: swap in
a real embedding model by implementing `Embedder.embed(text) -> np.ndarray`."""

import hashlib
import re
import numpy as np

DIM = 512


class HashEmbedder:
    dim = DIM

    def embed(self, text: str) -> np.ndarray:
        v = np.zeros(DIM, dtype=np.float32)
        words = re.findall(r"[a-z0-9]+", text.lower())
        feats = [("w", w) for w in words] + [
            ("c", w[i : i + 3]) for w in words if len(w) > 3 for i in range(len(w) - 2)
        ]
        for kind, f in feats:
            h = int.from_bytes(hashlib.blake2b(f"{kind}:{f}".encode(), digest_size=8).digest(), "big")
            v[h % DIM] += (1.0 if kind == "w" else 0.35) * (1 if (h >> 63) & 1 else -1)
        n = np.linalg.norm(v)
        return v / n if n else v


def tokens(text: str) -> int:
    """Cheap token estimate (~4 chars/token). Good enough to compare strategies; not billing-accurate."""
    return max(1, (len(text) + 3) // 4)
