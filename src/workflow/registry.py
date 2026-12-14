"""Maps the logical function names used in the ASL file to the local Python handlers."""
from __future__ import annotations

from typing import Callable

from ..handlers import analyze_incident, collect_logs, graph_rootcause, ingest_event, retrieve_runbook, save_report
from .runner import function_name

HANDLERS: dict[str, Callable] = {
    "IngestEvent": ingest_event.handler,
    "CollectLogs": collect_logs.handler,
    "RetrieveRunbook": retrieve_runbook.handler,
    "AnalyzeIncident": analyze_incident.handler,
    "GraphRootCause": graph_rootcause.handler,
    "SaveReport": save_report.handler,
}


def resolve(resource: str) -> Callable:
    return HANDLERS[function_name(resource)]
