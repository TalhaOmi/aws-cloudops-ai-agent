"""Load incident reports and the service dependency map into the graph.

  # Neo4j (docker compose -f knowledge_graph/docker-compose.yml up -d), reports read from DynamoDB/Moto:
  python -m knowledge_graph.load_graph --backend neo4j --source dynamodb --reset --link

  # no server: embedded engine, reports from a JSON-lines export
  python -m knowledge_graph.load_graph --backend kuzu --kuzu-path graph.kuzu --jsonl reports.jsonl --link

--link runs the root-cause query for every incident in time order and writes CAUSED_BY edges (query 5 reads them).
All incidents come from the SIMULATOR; nothing here is production data.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .backends import CypherGraph, KuzuGraph, Neo4jGraph
from .reasoning import investigate


def read_reports(source: str, jsonl: str | None) -> list[dict]:
    if jsonl:
        return [json.loads(l) for l in Path(jsonl).read_text(encoding="utf-8").splitlines() if l.strip()]
    from src.pipeline import ensure_local_credentials
    from src.storage import dynamo_store

    ensure_local_credentials()
    return dynamo_store.list_reports(limit=5000)


def load_reports(graph: CypherGraph, reports: list[dict], link: bool = True) -> dict:
    """Upsert incidents in event-time order; optionally attribute each to its top-most failing upstream service."""
    usable = [r for r in reports if r.get("event_ts") is not None]
    skipped = len(reports) - len(usable)
    usable.sort(key=lambda r: (r["event_ts"], r["incident_id"]))
    linked = 0
    for r in usable:
        own = (r.get("graph") or {}).get("own_category") or r["category"]  # the incident's own diagnosis, not the merged one
        graph.upsert_incident(id=r["incident_id"], ts=r["event_ts"], service=r["service"], severity=r["severity"],
                              category=own, confidence=(r.get("graph") or {}).get("own_confidence", r["confidence"]),
                              needs_human=bool(r.get("needs_human")), alarm=r.get("alarm_name", ""),
                              root_cause=r.get("root_cause", ""))
        if link:
            res = investigate(graph, r["incident_id"], r["service"])
            if res["decision"] == "upstream":
                graph.link_cause(r["incident_id"], res["root_incident_id"])
                linked += 1
    return {"loaded": len(usable), "skipped_no_event_ts": skipped, "attributed_to_upstream_root": linked}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="load_graph")
    ap.add_argument("--backend", choices=["neo4j", "kuzu"], default="neo4j")
    ap.add_argument("--kuzu-path", default=":memory:")
    ap.add_argument("--source", choices=["dynamodb"], default="dynamodb")
    ap.add_argument("--jsonl", help="read reports from a JSON-lines file instead of DynamoDB")
    ap.add_argument("--export", help="write the DynamoDB reports to this JSON-lines file and exit")
    ap.add_argument("--reset", action="store_true", help="delete existing incidents first")
    ap.add_argument("--link", action="store_true", help="write CAUSED_BY edges from the root-cause query")
    a = ap.parse_args(argv)

    reports = read_reports(a.source, a.jsonl)
    if a.export:
        Path(a.export).write_text("\n".join(json.dumps(r, default=str) for r in reports) + "\n", encoding="utf-8")
        print(f"exported {len(reports)} reports to {a.export}")
        return

    graph = Neo4jGraph() if a.backend == "neo4j" else KuzuGraph(a.kuzu_path)
    graph.ensure_ready()
    if a.reset:
        graph.clear()
    print(load_reports(graph, reports, link=a.link))
    print("repeat offenders:", graph.repeat_offenders(2)[:5])
    print("shared root causes:", graph.shared_root_cause(1)[:5])


if __name__ == "__main__":
    main()
