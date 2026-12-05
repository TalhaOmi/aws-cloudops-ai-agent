"""Step 2: fetch the incident's log lines (S3 stands in for CloudWatch Logs export) and sanitise them."""
from __future__ import annotations

import json

from ..config import get_settings
from ..guardrails import sanitize_line
from ..logging_utils import log
from ..storage import s3_store

SEVERE = {"ERROR", "FATAL", "WARN", "CRITICAL"}


def handler(state: dict, context=None) -> dict:
    s = get_settings()
    incident_id = state["incident"]["incident_id"]
    raw = s3_store.get_text(s.log_bucket, f"logs/{incident_id}.jsonl")
    if raw is None:
        log("logs_missing", incident_id=incident_id)
        return {"lines": [], "count": 0, "found": False, "flags": ["no_logs_found"]}

    lines, flags = [], set()
    for row in raw.splitlines():
        if not row.strip():
            continue
        try:
            rec = json.loads(row)
        except json.JSONDecodeError:
            rec = {"level": "INFO", "message": row}
        msg, f = sanitize_line(str(rec.get("message", "")))
        flags.update(f)
        lines.append({"timestamp": rec.get("timestamp"), "level": str(rec.get("level", "INFO")).upper(), "message": msg[:400]})

    # Keep the most informative lines under the prompt budget: severe lines first, original order preserved.
    if len(lines) > s.max_log_lines:
        severe = [l for l in lines if l["level"] in SEVERE]
        rest = [l for l in lines if l["level"] not in SEVERE]
        keep = (severe + rest)[: s.max_log_lines]
        keep_ids = {id(l) for l in keep}
        lines = [l for l in lines if id(l) in keep_ids]
        flags.add("logs_truncated")

    log("logs_collected", incident_id=incident_id, count=len(lines), flags=sorted(flags))
    return {"lines": lines, "count": len(lines), "found": True, "flags": sorted(flags)}
