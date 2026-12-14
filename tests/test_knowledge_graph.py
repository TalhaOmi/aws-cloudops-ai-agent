"""Knowledge-graph tests. Cypher runs on embedded Kuzu; the Neo4j backend is covered with a fake driver only."""
import hashlib
import json

import pytest

pytest.importorskip("kuzu")

from knowledge_graph import backends  # noqa: E402
from knowledge_graph.backends import KuzuGraph, Neo4jGraph, set_graph  # noqa: E402
from knowledge_graph.load_graph import load_reports  # noqa: E402
from knowledge_graph.reasoning import apply_graph_result, investigate  # noqa: E402
from knowledge_graph.service_map import dependents, drop_edges, load_service_map, shortest_path, validate  # noqa: E402
from simulator.generate_incidents import generate  # noqa: E402
from src.pipeline import simulate  # noqa: E402

T0 = 1_800_000_000
SMAP = {"web": ["api"], "api": ["db"], "db": [], "cron": ["db"], "lonely": []}


def fp(**kw):
    incs = generate(**kw)
    return hashlib.sha256(json.dumps([(i.event, i.logs, i.truth) for i in incs], sort_keys=True).encode()).hexdigest()


@pytest.fixture
def g():
    graph = KuzuGraph(":memory:", service_map=SMAP)
    graph.ensure_ready()
    return graph


def inc(g, id, svc, dt_s, cat="unknown", conf=0.3):
    g.upsert_incident(id=id, ts=T0 + dt_s, service=svc, severity="high", category=cat, confidence=conf)


# ---- service map ----
def test_shipped_map_is_valid_and_covers_simulator_services():
    from simulator.generate_incidents import SCENARIOS

    m = load_service_map()
    used = {s for sc in SCENARIOS.values() for s in sc["services"]} if isinstance(next(iter(SCENARIOS.values())), dict) else set()
    assert used <= set(m)


def test_cycle_and_undeclared_rejected():
    with pytest.raises(ValueError):
        validate({"a": ["b"], "b": ["a"]})
    with pytest.raises(ValueError):
        validate({"a": ["zzz"]})


def test_dependents_path_and_drop_edges():
    assert dependents(SMAP, "db") == {"api": 1, "cron": 1, "web": 2}
    assert shortest_path(SMAP, "web", "db") == ["web", "api", "db"]
    assert shortest_path(SMAP, "db", "web") is None
    full = load_service_map()
    thin = drop_edges(full, 0.2, seed=1)
    assert sum(map(len, thin.values())) < sum(map(len, full.values()))


# ---- simulator ----
def test_simulator_default_output_is_unchanged():
    assert fp(count=16, seed=5, inject_rate=0.2, noise_rate=0.3) == "7788d0657c7655c0881bdfe947053c8e0a5ba86d0417be371281f8522c727fa8"
    assert fp(count=80, seed=11, inject_rate=0.15, noise_rate=0.3) == "d7077284c809e8b75d26919ebad17d104ee8bee6daa0dd0bb1c531e47224a1da"


def test_cascades_have_ground_truth_and_vague_symptom_logs():
    incs = generate(80, seed=11, cascade_rate=0.3)
    sym = [i for i in incs if i.truth["role"] == "symptom"]
    roots = {i.event["detail"]["incident_id"]: i for i in incs if i.truth["role"] == "root"}
    assert sym and roots
    smap = load_service_map()
    for s in sym:
        r = roots[s.truth["root_incident_id"]]
        assert r.event["detail"]["service"] == s.truth["root_service"]
        assert shortest_path(smap, s.event["detail"]["service"], s.truth["root_service"])
        assert 60 <= (backends_ts(s) - backends_ts(r)) <= 600
        assert any("timed out" in l["message"] for l in s.logs)
    assert len({i.event["detail"]["incident_id"] for i in incs}) == 80


def backends_ts(i):
    import datetime as dt

    return dt.datetime.fromisoformat(i.event["time"]).timestamp()


# ---- the six queries ----
def test_queries_on_a_hand_built_graph(g):
    inc(g, "db1", "db", 0, "db_connection_exhaustion", 0.9)
    inc(g, "api1", "api", 120)
    inc(g, "web1", "web", 240)
    inc(g, "db2", "db", 5000, "db_connection_exhaustion", 0.9)  # much later: outside the window of web1
    assert [(r["service"], r["hops"]) for r in g.upstream_services("web")] == [("api", 1), ("db", 2)]
    assert [(r["service"], r["hops"]) for r in g.downstream_impact("db")] == [("api", 1), ("cron", 1), ("web", 2)]
    up = g.upstream_incidents("web1")
    assert {(r["incident_id"], r["hops"]) for r in up} == {("api1", 1), ("db1", 2)}
    cands = g.root_cause_candidates("web1")
    assert [(c["incident_id"], c["service"]) for c in cands] == [("db1", "db")]  # api1 is itself downstream of a failing db
    rep = g.repeat_offenders(2)
    assert rep and rep[0]["service"] == "db" and rep[0]["n"] == 2
    g.link_cause("web1", "db1")
    g.link_cause("api1", "db1")
    sh = g.shared_root_cause(2)
    assert sh[0]["root_incident_id"] == "db1" and sh[0]["symptoms"] == 2 and set(sh[0]["symptom_ids"]) == {"web1", "api1"}


def test_hops_count_dependency_edges_only(g):
    inc(g, "db1", "db", 0, "disk_full", 0.9)
    inc(g, "web1", "web", 100)
    assert g.upstream_incidents("web1")[0]["hops"] == 2


# ---- reasoning ----
def test_decisions_self_upstream_ambiguous(g):
    inc(g, "x", "lonely", 0)
    assert investigate(g, "x", "lonely")["decision"] == "self"
    inc(g, "db1", "db", 0, "disk_full", 0.9)
    inc(g, "api1", "api", 100)
    r = investigate(g, "api1", "api")
    assert r["decision"] == "upstream" and r["root_incident_id"] == "db1" and r["root_category"] == "disk_full"
    assert r["confidence"] == 0.75 and any("depends on db" in e for e in r["evidence"])
    # two different failing upstream services -> a person decides
    g2 = KuzuGraph(":memory:", service_map={"top": ["l", "r"], "l": [], "r": []})
    g2.ensure_ready()
    g2.upsert_incident(id="l1", ts=T0, service="l", severity="high", category="disk_full", confidence=0.9)
    g2.upsert_incident(id="r1", ts=T0 + 10, service="r", severity="high", category="cert_expired", confidence=0.9)
    g2.upsert_incident(id="t1", ts=T0 + 100, service="top", severity="high", category="unknown", confidence=0.3)
    assert investigate(g2, "t1", "top")["decision"] == "ambiguous"


def A(cat, conf):
    return {"category": cat, "confidence": conf, "root_cause": "x", "evidence": ["e"], "recommended_actions": [], "guardrail_flags": []}


UP = {"decision": "upstream", "root_service": "db", "root_incident_id": "db1", "root_category": "disk_full", "root_confidence": 0.9,
      "confidence": 0.8, "hops": 1, "evidence": ["from graph"], "candidates": []}


def test_merge_policies():
    a = apply_graph_result(A("unknown", 0.3), UP)  # unclear -> graph answers
    assert a["category"] == "disk_full" and a["confidence"] == 0.8 and "graph_root_cause" in a["guardrail_flags"]
    assert a["evidence"][-1] == "from graph" and a["graph"]["own_category"] == "unknown"
    b = apply_graph_result(A("memory_leak_oom", 0.9), UP)  # confident own diagnosis stays
    assert b["category"] == "memory_leak_oom" and b["confidence"] == 0.9 and "graph_upstream_failure_present" in b["guardrail_flags"]
    c = apply_graph_result(A("unknown", 0.3), {**UP, "root_category": None})  # root cause itself unknown -> stay low
    assert c["confidence"] <= 0.45 and "graph_root_service_only" in c["guardrail_flags"] and "upstream at db" in c["root_cause"]
    d = apply_graph_result(A("unknown", 0.3), {**UP, "decision": "ambiguous", "root_service": None, "root_incident_id": None})
    assert d["confidence"] <= 0.4 and "graph_ambiguous" in d["guardrail_flags"]


# ---- handler + workflow ----
def test_handler_passthrough_when_off(aws, no_sleep):
    set_graph(None)
    res = simulate(1, seed=1, sleep=no_sleep)[0]
    assert "graph" not in res["output"]["analysis"]


def test_workflow_with_graph_on_attributes_symptoms(aws, no_sleep, monkeypatch):
    set_graph(KuzuGraph(":memory:"))
    try:
        from simulator.generate_incidents import upload_logs
        from src.pipeline import run_incident

        incs = sorted(generate(40, seed=11, cascade_rate=0.4), key=lambda i: i.event["time"])
        upload_logs(incs)
        hits = total = 0
        for i in incs:
            res = run_incident(i.event, sleep=no_sleep)
            assert res["status"] == "SUCCEEDED"
            g = res["output"]["analysis"]["graph"]
            if i.truth["role"] == "symptom":
                total += 1
                hits += g["root_incident_id"] == i.truth["root_incident_id"]
                assert res["output"]["analysis"]["category"] == i.truth["root_category"] or res["output"]["needs_human"]
        assert total >= 5 and hits / total >= 0.9
        from src.storage import dynamo_store

        rep = dynamo_store.get_report(next(i.event["detail"]["incident_id"] for i in incs if i.truth["role"] == "symptom"))
        assert rep["graph"]["decision"] == "upstream" and rep["event_ts"]
    finally:
        set_graph(None)


def test_graph_failure_falls_through_to_escalation(aws, no_sleep):
    class Broken(KuzuGraph):
        def root_cause_candidates(self, *a, **k):
            raise RuntimeError("neo4j down")

    set_graph(Broken(":memory:"))
    try:
        res = simulate(1, seed=2, sleep=no_sleep)[0]
        assert res["status"] == "SUCCEEDED"
        assert any(h["state"] == "GraphRootCause" and h["status"] == "caught" for h in res["history"])
        assert "graph" not in res["output"]["analysis"]
    finally:
        set_graph(None)


def test_env_switch(monkeypatch):
    backends.reset_graph()
    monkeypatch.setenv("CLOUDOPS_GRAPH", "off")
    assert backends.get_graph() is None
    backends.reset_graph()
    monkeypatch.setenv("CLOUDOPS_GRAPH", "bogus")
    with pytest.raises(ValueError):
        backends.get_graph()
    backends.reset_graph()


# ---- neo4j backend, fake driver ----
class FakeRecord:
    def __init__(self, d): self.d = d
    def data(self): return self.d


class FakeSession:
    def __init__(self, log, kwargs): self.log, self.kwargs = log, kwargs
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def run(self, q, p): self.log.append((q.strip().split("\n")[0], p, self.kwargs)); return [FakeRecord({"ok": 1})]


class FakeDriver:
    def __init__(self): self.log = []
    def session(self, **kw): return FakeSession(self.log, kw)


def test_neo4j_backend_issues_the_same_cypher_with_params():
    d = FakeDriver()
    n = Neo4jGraph(driver=d, service_map={"a": ["b"], "b": []}, database="neo4j")
    n.ensure_ready()
    assert any("CREATE CONSTRAINT" in q for q, _, _ in d.log)
    assert any(p == {"service": "a", "depends_on": "b"} for _, p, _ in d.log)
    assert n.upstream_services("a") == [{"ok": 1}]
    assert d.log[-1][1] == {"service": "a"} and d.log[-1][2] == {"database": "neo4j"}


# ---- loader ----
def test_loader_links_and_is_idempotent(g):
    reports = [
        {"incident_id": "db1", "service": "db", "event_ts": T0, "severity": "high", "category": "disk_full", "confidence": 0.9},
        {"incident_id": "api1", "service": "api", "event_ts": T0 + 90, "severity": "high", "category": "unknown", "confidence": 0.3},
        {"incident_id": "old", "service": "api", "severity": "low", "category": "unknown", "confidence": 0.3},
    ]
    out = load_reports(g, reports)
    assert out == {"loaded": 2, "skipped_no_event_ts": 1, "attributed_to_upstream_root": 1}
    assert load_reports(g, reports)["loaded"] == 2
    assert g.shared_root_cause(1)[0]["symptom_ids"] == ["api1"]


# ---- accuracy gates (thresholds sit well below measured values) ----
def test_eval_clean_condition_meets_gates():
    from evals.run_graph_evals import run_once

    r = run_once(60, 11, 0.25, None, 0.0, 0.0, 0.0)
    assert r["symptoms"] >= 8
    assert r["sym_graph_points_to_planted_root_incident"] >= 0.9
    assert r["sym_confident_and_wrong"] <= 0.05
    assert r["nonsym_false_upstream_attribution"] <= 0.05
