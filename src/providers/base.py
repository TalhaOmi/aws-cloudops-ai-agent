from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class ProviderResult:
    text: str
    provider: str
    model: str
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None


class ProviderError(Exception):
    """Provider call failed (network, throttling, bad status). The workflow retries these."""


class LLMProvider(Protocol):
    name: str

    def generate(self, prompt: str) -> ProviderResult: ...
