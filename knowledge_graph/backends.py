"""Graph backends. The read queries are shared (queries.py); only the connection and schema differ.

  Neo4jGraph  - the real target (docker compose in this folder, or Neo4j Aura Free).
  KuzuGraph   - an embedded engine that runs the same Cypher with no server; used for tests, evals and demos.
"""
from __future__ import annotations

import os
from typing import Any

from . import queries as Q
from .service_map import load_service_map

SLACK_S = 60
WINDOW_S = 900


class CypherGraph:
    """Base class: subclasses provide _run() and ensure_schema()."""

    name = "base"

    def __init__(self, service_map: dict[str, list[str]] | None = None):
        self.service_map = service_map if service_map is not None else load_service_map()
        self._ready = False

    # --- to implement ---
    def _run(self, query: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        raise NotImplementedError

    def ensure_schema(self) -> None:
        raise NotImplementedError

    def clear(self) -> None:
        raise NotImplementedError

    # --- setup ---
    def ensure_ready(self) -> None:
        if self._ready:
            return
        self.ensure_schema()
        self.load_service_map()
        self._ready = True

    def load_service_map(self) -> None:
        for svc in self.service_map:
            self._run(Q.MERGE_SERVICE, {"name": svc})
        for svc, deps in self.service_map.items():
            for d in deps:
                self._run(Q.LINK_DEPENDENCY, {"service": svc, "depends_on": d})

    # --- writes ---
    def upsert_incident(self, *, id: str, ts: int, service: str, severity: str, category: str, confidence: float,
                        needs_human: bool = False, alarm: str = "", root_cause: str = "") -> None:
        self._run(Q.MERGE_SERVICE, {"name": service})  # services missing from the map still get a node
        self._run(Q.MERGE_INCIDENT, {"id": id, "ts": int(ts), "severity": severity, "category": category,
                                      "confidence": float(confidence), "needs_human": bool(needs_human),
                                      "alarm": alarm, "root_cause": root_cause[:500]})
        self._run(Q.LINK_AFFECTED, {"id": id, "service": service})

    def link_cause(self, symptom_id: str, root_id: str) -> None:
        self._run(Q.LINK_CAUSE, {"symptom_id": symptom_id, "root_id": root_id})

    # --- the six reads ---
    def upstream_services(self, service: str) -> list[dict]:
        return self._run(Q.UPSTREAM_SERVICES, {"service": service})

    def downstream_impact(self, service: str) -> list[dict]:
        return self._run(Q.DOWNSTREAM_IMPACT, {"service": service})

    def upstream_incidents(self, incident_id: str, window_s: int = WINDOW_S, slack_s: int = SLACK_S) -> list[dict]:
        return self._run(Q.UPSTREAM_INCIDENTS, {"incident_id": incident_id, "window": window_s, "slack": slack_s})

    def repeat_offenders(self, min_count: int = 2) -> list[dict]:
        return self._run(Q.REPEAT_OFFENDERS, {"min_count": min_count})

    def shared_root_cause(self, min_symptoms: int = 1) -> list[dict]:
        return self._run(Q.SHARED_ROOT_CAUSE, {"min_symptoms": min_symptoms})

    def root_cause_candidates(self, incident_id: str, window_s: int = WINDOW_S, slack_s: int = SLACK_S) -> list[dict]:
        return self._run(Q.ROOT_CAUSE_CANDIDATES, {"incident_id": incident_id, "window": window_s, "slack": slack_s})


class KuzuGraph(CypherGraph):
    name = "kuzu"

    def __init__(self, path: str = ":memory:", service_map: dict[str, list[str]] | None = None):
        super().__init__(service_map)
        import kuzu  # imported lazily: only needed for this backend

        self._db = kuzu.Database(path)
        self._conn = kuzu.Connection(self._db)

    def _run(self, query, params=None):
        res = self._conn.execute(query, params or {})
        cols = res.get_column_names()
        rows = []
        while res.has_next():
            rows.append(dict(zip(cols, res.get_next())))
        return rows

    def ensure_schema(self) -> None:
        for ddl in (
            "CREATE NODE TABLE IF NOT EXISTS Service(name STRING PRIMARY KEY)",
            "CREATE NODE TABLE IF NOT EXISTS Incident(id STRING PRIMARY KEY, ts INT64, severity STRING, "
            "category STRING, confidence DOUBLE, needs_human BOOLEAN, alarm STRING, root_cause STRING)",
            "CREATE REL TABLE IF NOT EXISTS DEPENDS_ON(FROM Service TO Service)",
            "CREATE REL TABLE IF NOT EXISTS AFFECTED(FROM Incident TO Service)",
            "CREATE REL TABLE IF NOT EXISTS CAUSED_BY(FROM Incident TO Incident)",
        ):
            self._conn.execute(ddl)

    def clear(self) -> None:
        self._conn.execute("MATCH (i:Incident) DETACH DELETE i")


class Neo4jGraph(CypherGraph):
    name = "neo4j"

    def __init__(self, uri: str | None = None, user: str | None = None, password: str | None = None,
                 database: str | None = None, service_map=None, driver=None):
        super().__init__(service_map)
        self.database = database or os.environ.get("NEO4J_DATABASE")
        if driver is None:
            from neo4j import GraphDatabase  # lazy: only needed for this backend

            driver = GraphDatabase.driver(
                uri or os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687"),  # 127.0.0.1, not localhost (slow on Windows)
                auth=(user or os.environ.get("NEO4J_USER", "neo4j"), password or os.environ.get("NEO4J_PASSWORD", "")),
            )
        self._driver = driver

    def _run(self, query, params=None):
        kwargs = {"database": self.database} if self.database else {}
        with self._driver.session(**kwargs) as session:
            return [r.data() for r in session.run(query, params or {})]

    def ensure_schema(self) -> None:
        for stmt in (
            "CREATE CONSTRAINT service_name IF NOT EXISTS FOR (s:Service) REQUIRE s.name IS UNIQUE",
            "CREATE CONSTRAINT incident_id IF NOT EXISTS FOR (i:Incident) REQUIRE i.id IS UNIQUE",
            "CREATE INDEX incident_ts IF NOT EXISTS FOR (i:Incident) ON (i.ts)",
        ):
            self._run(stmt)

    def clear(self) -> None:
        self._run("MATCH (i:Incident) DETACH DELETE i")

    def close(self) -> None:
        self._driver.close()


# ---- process-wide backend used by the workflow handler ----
_graph: CypherGraph | None | bool = False  # False = not resolved yet


def get_graph() -> CypherGraph | None:
    """CLOUDOPS_GRAPH = off (default) | neo4j | kuzu. Returns None when the graph step is switched off."""
    global _graph
    if _graph is False:
        kind = os.environ.get("CLOUDOPS_GRAPH", "off").lower()
        if kind == "neo4j":
            _graph = Neo4jGraph()
        elif kind == "kuzu":
            _graph = KuzuGraph(os.environ.get("CLOUDOPS_KUZU_PATH", ":memory:"))
        elif kind in ("off", ""):
            _graph = None
        else:
            raise ValueError(f"unknown CLOUDOPS_GRAPH '{kind}' (expected off, kuzu or neo4j)")
    if _graph:
        _graph.ensure_ready()
    return _graph or None


def set_graph(graph: CypherGraph | None) -> None:
    """Inject a backend (tests, evals) or None to switch the step off."""
    global _graph
    _graph = graph


def reset_graph() -> None:
    global _graph
    _graph = False
