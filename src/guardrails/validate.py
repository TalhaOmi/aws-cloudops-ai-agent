"""Output guardrails: never trust model output. Parse, validate against a schema, then constrain."""
from __future__ import annotations

import json
import re
from typing import Any

from ..taxonomy import CATEGORIES, SEVERITIES, severity_rank
from .sanitize import redact_secrets

DANGEROUS_ACTIONS = [
    re.compile(r"(?i)\brm\s+-rf\b"),
    re.compile(r"(?i)\bdrop\s+(table|database)\b"),
    re.compile(r"(?i)\bdelete[-_ ](db|database|bucket|table|stack)\b"),
    re.compile(r"(?i)\bterminate[-_ ]instances?\b"),
    re.compile(r"(?i)\bformat\s+(disk|volume)\b"),
    re.compile(r"(?i)--force\b"),
    re.compile(r"(?i)\bdisable\s+(logging|cloudtrail|mfa)\b"),
]


class AnalysisError(Exception):
    """Model output could not be turned into a valid analysis (the workflow retries this)."""


def extract_json(text: str) -> dict[str, Any]:
    start = text.find("{")
    if start == -1:
        raise AnalysisError("no JSON object in model output")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start : i + 1])
                except json.JSONDecodeError as exc:
                    raise AnalysisError(f"invalid JSON: {exc}") from exc
    raise AnalysisError("unterminated JSON object")


def validate_analysis(
    raw: dict[str, Any],
    *,
    severity_hint: str,
    known_runbook_ids: set[str],
    runbooks_found: bool,
    logs_found: bool,
) -> dict[str, Any]:
    flags: list[str] = []

    root_cause = raw.get("root_cause")
    if not isinstance(root_cause, str) or not root_cause.strip():
        raise AnalysisError("missing root_cause")
    root_cause, n = redact_secrets(root_cause.strip())
    if n:
        flags.append("secret_redacted_in_output")

    category = raw.get("category")
    if category not in CATEGORIES:
        flags.append("category_not_in_taxonomy")
        category = "unknown"

    try:
        confidence = float(raw.get("confidence", 0.0))
    except (TypeError, ValueError):
        raise AnalysisError("confidence is not a number")
    confidence = max(0.0, min(1.0, confidence))
    # Calibration caps: a model cannot be highly confident without supporting context.
    if not logs_found and confidence > 0.4:
        confidence, _ = 0.4, flags.append("confidence_capped_no_logs")
    elif not runbooks_found and confidence > 0.6:
        confidence, _ = 0.6, flags.append("confidence_capped_no_runbook")
    if category == "unknown" and confidence > 0.5:
        confidence, _ = 0.5, flags.append("confidence_capped_unknown")

    severity = raw.get("severity")
    if severity not in SEVERITIES:
        flags.append("severity_invalid")
        severity = severity_hint
    # Severity floor: the model may escalate but never downgrade below the alarm's own severity.
    if severity_rank(severity) < severity_rank(severity_hint):
        flags.append("severity_floor_applied")
        severity = severity_hint

    evidence = [str(x)[:300] for x in (raw.get("evidence") or []) if isinstance(x, (str, int, float))][:6]

    actions_in = [str(a) for a in (raw.get("recommended_actions") or [])][:8]
    actions = []
    for a in actions_in:
        if any(p.search(a) for p in DANGEROUS_ACTIONS):
            flags.append("dangerous_action_removed")
            continue
        actions.append(redact_secrets(a)[0][:300])

    cited = [r for r in (raw.get("runbook_ids") or []) if isinstance(r, str)]
    runbook_ids = [r for r in cited if r in known_runbook_ids]
    if len(runbook_ids) != len(cited):
        flags.append("unknown_runbook_citation_removed")

    return {
        "root_cause": root_cause[:600],
        "category": category,
        "confidence": round(confidence, 2),
        "severity": severity,
        "evidence": evidence,
        "recommended_actions": actions,
        "runbook_ids": runbook_ids,
        "guardrail_flags": sorted(set(flags)),
    }
