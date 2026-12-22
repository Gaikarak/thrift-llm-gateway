import json
import urllib.request
from dataclasses import dataclass


@dataclass
class Completion:
    text: str
    in_tokens: int
    out_tokens: int


class ProviderError(Exception):
    pass


class FakeProvider:
    """Deterministic provider for tests/benchmarks. `quality` in [0,1] = probability-free rule: answers
    containing a hard-marker fail validation when quality is low."""

    def __init__(self, name, fail=False, quality=1.0):
        self.name, self.fail, self.quality, self.calls = name, fail, quality, 0

    def complete(self, prompt: str) -> Completion:
        self.calls += 1
        if self.fail:
            raise ProviderError(f"{self.name} unavailable")
        hard = any(
            k in prompt.lower()
            for k in ("prove", "derive", "refactor", "architecture", "design a", "implement")
        )
        text = "I'm not sure." if (hard and self.quality < 0.7) else f"[{self.name}] answer to: {prompt[:40]}"
        return Completion(text, max(1, len(prompt) // 4), 40)


class OpenAICompatProvider:
    """Any OpenAI-compatible /chat/completions endpoint (OpenAI, vLLM, Ollama, LiteLLM, ...). Not exercised by tests."""

    def __init__(self, name, base_url, api_key, model, timeout=30):
        self.name, self.base, self.key, self.model, self.timeout = (
            name,
            base_url.rstrip("/"),
            api_key,
            model,
            timeout,
        )

    def complete(self, prompt: str) -> Completion:
        req = urllib.request.Request(
            f"{self.base}/chat/completions",
            method="POST",
            data=json.dumps(
                {"model": self.model, "messages": [{"role": "user", "content": prompt}]}
            ).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                d = json.load(r)
        except Exception as e:
            raise ProviderError(f"{self.name}: {type(e).__name__}") from e
        u = d.get("usage", {})
        return Completion(
            d["choices"][0]["message"]["content"], u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
        )
