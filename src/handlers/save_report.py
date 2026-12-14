"""Step 5: persist the investigation report to DynamoDB."""
from __future__ import annotations

import datetime as dt
import time

from ..logging_utils import log
from ..storage import dynamo_store


def handler(state: dict, context=None) -> dict:
    inc, analysis = state["incident"], state["analysis"]
    report = {
        "incident_id": inc["incident_id"],
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "service": inc["service"],
        "alarm_name": inc["alarm_name"],
        "event_time": inc.get("event_time"),
        "event_ts": inc.get("event_ts"),
        "severity": analysis["severity"],
        "severity_hint": inc["severity_hint"],
        "status": "degraded" if analysis.get("degraded") else "analyzed",
        "needs_human": bool(state.get("needs_human")) or bool(analysis.get("degraded")),
        "root_cause": analysis["root_cause"],
        "category": analysis["category"],
        "confidence": analysis["confidence"],
        "evidence": analysis.get("evidence", []),
        "recommended_actions": analysis.get("recommended_actions", []),
        "runbook_ids": analysis.get("runbook_ids", []),
        "guardrail_flags": analysis.get("guardrail_flags", []),
        "graph": analysis.get("graph"),
        "provider": analysis.get("provider", "none"),
        "model": analysis.get("model", "none"),
        "llm_latency_ms": analysis.get("llm_latency_ms", 0),
        "total_latency_ms": int((time.time() - inc["received_at_epoch"]) * 1000),
    }
    dynamo_store.put_report(report)
    log("report_saved", incident_id=report["incident_id"], status=report["status"], total_latency_ms=report["total_latency_ms"])
    return {"incident_id": report["incident_id"], "status": report["status"], "total_latency_ms": report["total_latency_ms"]}
