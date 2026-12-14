"""Step 1: validate and normalise an EventBridge event into an incident record.

Accepts the simulator's 'Incident Detected' events and real CloudWatch alarm state-change events.
"""
from __future__ import annotations

import datetime as dt
import time

from ..logging_utils import log
from ..taxonomy import SEVERITIES


class InvalidEvent(Exception):
    pass


def _event_ts(event: dict) -> int:
    """Epoch seconds of the alarm (event time); falls back to arrival time if missing or unparseable."""
    raw = event.get("time")
    try:
        return int(dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return int(time.time())


def _normalise(event: dict) -> dict:
    for f in ("id", "source", "detail-type", "detail"):
        if f not in event:
            raise InvalidEvent(f"missing envelope field '{f}'")
    d = event["detail"]
    if not isinstance(d, dict):
        raise InvalidEvent("detail must be an object")

    if event["source"] == "aws.cloudwatch":
        if d.get("state", {}).get("value") != "ALARM":
            raise InvalidEvent("only ALARM state changes are investigated")
        alarm = d.get("alarmName")
        reason = d.get("state", {}).get("reason", "")
        service = (d.get("tags") or {}).get("service") or (alarm or "unknown").split("-")[0]
        hint = (d.get("tags") or {}).get("severity", "medium")
        metrics, incident_id = {}, f"cw-{event['id']}"
    else:
        alarm = d.get("alarm_name")
        reason = d.get("reason", "")
        service = d.get("service")
        hint = d.get("severity_hint", "medium")
        metrics = d.get("metrics") or {}
        incident_id = d.get("incident_id") or event["id"]

    if not alarm or not service:
        raise InvalidEvent("alarm name and service are required")
    if hint not in SEVERITIES:
        raise InvalidEvent(f"severity_hint '{hint}' not one of {SEVERITIES}")

    return {
        "incident_id": str(incident_id),
        "source": event["source"],
        "service": str(service),
        "alarm_name": str(alarm),
        "reason": str(reason)[:500],
        "severity_hint": hint,
        "metrics": metrics,
        "event_time": event.get("time"),
        "event_ts": _event_ts(event),
        "received_at_epoch": time.time(),
    }


def handler(state: dict, context=None) -> dict:
    # Via EventBridge -> Step Functions the state IS the event; accept {"event": ...} too.
    event = state.get("event", state)
    incident = _normalise(event)
    log("incident_ingested", incident_id=incident["incident_id"], service=incident["service"], alarm=incident["alarm_name"])
    return incident
