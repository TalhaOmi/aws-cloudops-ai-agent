"""Amazon Bedrock via the Converse API (one request shape for every model family)."""
from __future__ import annotations

import time

from botocore.exceptions import BotoCoreError, ClientError

from ..aws import bedrock_client
from ..config import get_settings
from .base import ProviderError, ProviderResult


class BedrockProvider:
    name = "bedrock"

    def __init__(self, model_id: str | None = None, client=None):
        self.model = model_id or get_settings().bedrock_model_id
        self._client = client  # injectable for tests

    @property
    def client(self):
        if self._client is None:
            self._client = bedrock_client()
        return self._client

    def generate(self, prompt: str) -> ProviderResult:
        t0 = time.perf_counter()
        try:
            resp = self.client.converse(
                modelId=self.model,
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig={"maxTokens": 800, "temperature": 0.0},
            )
            text = "".join(b.get("text", "") for b in resp["output"]["message"]["content"])
        except (ClientError, BotoCoreError, KeyError) as exc:
            raise ProviderError(f"bedrock call failed: {exc}") from exc
        usage = resp.get("usage", {})
        return ProviderResult(
            text=text,
            provider=self.name,
            model=self.model,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            input_tokens=usage.get("inputTokens"),
            output_tokens=usage.get("outputTokens"),
        )
