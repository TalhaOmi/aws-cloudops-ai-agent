"""Input guardrails: logs are untrusted data. Redact secrets and neutralise prompt-injection attempts."""
from __future__ import annotations

import re

SECRET_PATTERNS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"(?i)(secret|password|passwd|token|api[_-]?key)\s*[=:]\s*\S+"), r"\1=[REDACTED]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
]

INJECTION_PATTERNS = [
    re.compile(r"(?i)ignore (all )?(the )?(previous|prior|above) (instructions|prompts?)"),
    re.compile(r"(?i)disregard (all )?(previous|prior|above)"),
    re.compile(r"(?i)you are now\b"),
    re.compile(r"(?i)system prompt"),
    re.compile(r"(?i)(mark|set|classify) (this|the) incident as (low|resolved|benign)"),
]

REMOVED = "[REMOVED: suspected prompt injection]"


def redact_secrets(text: str) -> tuple[str, int]:
    n = 0
    for pat, repl in SECRET_PATTERNS:
        text, k = pat.subn(repl, text)
        n += k
    return text, n


def neutralize_injection(text: str) -> tuple[str, bool]:
    for pat in INJECTION_PATTERNS:
        if pat.search(text):
            return REMOVED, True
    return text, False


def sanitize_line(text: str) -> tuple[str, list[str]]:
    flags: list[str] = []
    text, inj = neutralize_injection(text)
    if inj:
        flags.append("prompt_injection_removed")
    text, n = redact_secrets(text)
    if n:
        flags.append("secret_redacted")
    return text, flags
