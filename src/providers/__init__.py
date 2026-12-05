from __future__ import annotations

from ..config import get_settings
from .base import LLMProvider, ProviderError, ProviderResult  # noqa: F401


def get_provider(name: str | None = None) -> LLMProvider:
    name = (name or get_settings().provider).lower()
    if name == "ollama":
        from .ollama import OllamaProvider

        return OllamaProvider()
    if name == "bedrock":
        from .bedrock import BedrockProvider

        return BedrockProvider()
    if name == "mock":
        from .mock import MockProvider

        return MockProvider()
    raise ValueError(f"unknown provider '{name}' (expected mock, ollama or bedrock)")
