"""Difficulty -> tier. Transparent heuristics (inspectable, free, ~0 latency). A learned router can replace
`score()`; the cascade in the gateway is the safety net for when the heuristic is wrong."""

import re

HARD = [
    "prove",
    "derive",
    "refactor",
    "architecture",
    "debug",
    "multi-step",
    "step by step",
    "optimi",
    "analy",
    "trade-off",
    "tradeoff",
    "design a",
    "implement",
    "algorithm",
    "concurren",
    "security",
    "migrate",
]
EASY = [
    "what is",
    "define",
    "translate",
    "hello",
    "capital of",
    "spell",
    "synonym",
    "convert",
    "summarize in one",
]
TIERS = ["small", "medium", "large"]


def score(prompt: str) -> int:
    p, s = prompt.lower(), 0
    n = len(prompt) // 4
    s += 2 if n > 600 else 1 if n > 200 else 0
    s += sum(1 for k in HARD if k in p)
    s += 1 if "```" in prompt or re.search(r"\bdef |\bclass |function\s*\(", prompt) else 0
    s += 1 if re.search(r"json schema|regex|sql", p) else 0
    s -= sum(1 for k in EASY if k in p)
    return s


def pick_tier(prompt: str) -> str:
    s = score(prompt)
    return "small" if s <= 0 else "medium" if s <= 2 else "large"
