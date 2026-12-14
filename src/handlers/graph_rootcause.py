"""Workflow tool: use the incident knowledge graph to find a likely root cause with evidence.

Switched off by default (CLOUDOPS_GRAPH=off): the analysis passes through unchanged. When enabled it records this
incident in the graph, runs the graph queries, and merges the result into the analysis. An unclear case keeps a low
confidence, so the workflow's CheckEscalation step hands it to a person exactly as before.
"""
from __future__ import annotations

from knowledge_graph.backends import get_graph
from knowledge_graph.reasoning import apply_graph_result, investigate

from ..logging_utils import log


def handler(state: dict, context=None) -> dict:
    analysis = state["analysis"]
    graph = get_graph()
    if graph is None:
        return analysis

    inc = state["incident"]
    graph.upsert_incident(
        id=inc["incident_id"], ts=inc["event_ts"], service=inc["service"], severity=analysis["severity"],
        category=analysis["category"], confidence=analysis["confidence"], alarm=inc["alarm_name"],
        root_cause=analysis["root_cause"],
    )
    result = investigate(graph, inc["incident_id"], inc["service"])
    merged = apply_graph_result(analysis, result)
    if result["decision"] == "upstream":
        graph.link_cause(inc["incident_id"], result["root_incident_id"])
    log("graph_root_cause", incident_id=inc["incident_id"], decision=result["decision"],
        root_service=result["root_service"], root_incident_id=result["root_incident_id"], confidence=result["confidence"])
    return merged
