"""Local, free LLM via Ollama's HTTP API (https://github.com/ollama/ollama/blob/main/docs/api.md)."""
from __future__ import annotations

import time

import requests

from ..config import get_settings
from .base import ProviderError, ProviderResult


class OllamaProvider:
    name = "ollama"

    def __init__(self, url: str | None = None, model: str | None = None, timeout_s: float | None = None):
        s = get_settings()
        self.url = (url or s.ollama_url).rstrip("/")
        self.model = model or s.ollama_model
        self.timeout_s = timeout_s or s.llm_timeout_s

    def generate(self, prompt: str) -> ProviderResult:
        t0 = time.perf_counter()
        try:
            r = requests.post(
                f"{self.url}/api/generate",
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                    "options": {"temperature": 0},
                },
                timeout=self.timeout_s,
            )
            r.raise_for_status()
            body = r.json()
        except (requests.RequestException, ValueError) as exc:
            raise ProviderError(f"ollama call failed: {exc}") from exc
        return ProviderResult(
            text=body.get("response", ""),
            provider=self.name,
            model=self.model,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            input_tokens=body.get("prompt_eval_count"),
            output_tokens=body.get("eval_count"),
        )
