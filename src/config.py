"""Runtime settings, read from environment variables on every call (so tests can change them)."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    region: str
    runbook_bucket: str
    log_bucket: str
    table_name: str
    provider: str  # mock | ollama | bedrock
    ollama_url: str
    ollama_model: str
    bedrock_model_id: str
    llm_timeout_s: float
    max_log_lines: int


def get_settings() -> Settings:
    e = os.environ.get
    return Settings(
        region=e("AWS_REGION", e("AWS_DEFAULT_REGION", "us-east-1")),
        runbook_bucket=e("RUNBOOK_BUCKET", "cloudops-runbooks"),
        log_bucket=e("LOG_BUCKET", "cloudops-logs"),
        table_name=e("REPORTS_TABLE", "cloudops-incident-reports"),
        provider=e("CLOUDOPS_PROVIDER", "mock").lower(),
        ollama_url=e("OLLAMA_URL", "http://localhost:11434"),
        ollama_model=e("OLLAMA_MODEL", "llama3.2"),
        bedrock_model_id=e("BEDROCK_MODEL_ID", "anthropic.claude-3-haiku-20240307-v1:0"),
        llm_timeout_s=float(e("LLM_TIMEOUT_S", "60")),
        max_log_lines=int(e("MAX_LOG_LINES", "40")),
    )
