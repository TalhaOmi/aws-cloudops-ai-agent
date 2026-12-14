"""How often does the knowledge graph point to the PLANTED root cause?   (SIMULATED data only)

  python -m evals.run_graph_evals                    # 80 incidents x 5 seeds, three conditions
  python -m evals.run_graph_evals --count 80 --seeds 11 12 13

The simulator plants cascades: a root incident plus 1-3 downstream symptoms whose logs only say "upstream timed out".
Ground truth is truth["root_incident_id" / "root_service" / "root_category"]. The graph queries run as real Cypher on an
embedded engine (Kuzu); the Neo4j backend uses the very same query text but is NOT exercised here.
Incidents are processed in event-time order, like a live stream.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
from pathlib import Path

os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("CLOUDOPS_PROVIDER", "mock")

from moto import mock_aws  # noqa: E402

from knowledge_graph.backends import KuzuGraph, set_graph  # noqa: E402
from knowledge_graph.service_map import drop_edges, load_service_map  # noqa: E402
from simulator.generate_incidents import generate, upload_logs  # noqa: E402
from src.pipeline import run_incident  # noqa: E402
from src.storage.bootstrap import bootstrap  # noqa: E402

CONDITIONS = {
    "A_clean": dict(span_hours=None, noise_rate=0.0, inject_rate=0.0, drop_edges=0.0),
    "B_busy_day": dict(span_hours=24.0, noise_rate=0.3, inject_rate=0.1, drop_edges=0.0),
    "C_busy_day_stale_map": dict(span_hours=24.0, noise_rate=0.3, inject_rate=0.1, drop_edges=0.2),
}


def rate(rows, pred):
    return round(sum(1 for r in rows if pred(r)) / len(rows), 3) if rows else None


def run_once(count: int, seed: int, cascade_rate: float, span_hours, noise_rate, inject_rate, drop_edges_fraction) -> dict:
    logging.getLogger("cloudops").setLevel(logging.WARNING)
    truth_map = load_service_map()
    graph_map = drop_edges(truth_map, drop_edges_fraction, seed) if drop_edges_fraction else truth_map
    with mock_aws():
        bootstrap()
        incs = generate(count, seed=seed, inject_rate=inject_rate, noise_rate=noise_rate,
                        cascade_rate=cascade_rate, span_hours=span_hours, service_map=truth_map)
        upload_logs(incs)
        set_graph(KuzuGraph(":memory:", service_map=graph_map))
        try:
            rows = []
            for inc in sorted(incs, key=lambda i: i.event["time"]):
                res = run_incident(inc.event, sleep=lambda s: None)
                assert res["status"] == "SUCCEEDED", res
                a = res["output"]["analysis"]
                rows.append({"truth": inc.truth, "a": a, "g": a.get("graph") or {}, "human": bool(res["output"].get("needs_human"))})
        finally:
            set_graph(None)

    sym = [r for r in rows if r["truth"]["role"] == "symptom"]
    non = [r for r in rows if r["truth"]["role"] != "symptom"]
    root = [r for r in rows if r["truth"]["role"] == "root"]
    return {
        "incidents": len(rows), "roots": len(root), "symptoms": len(sym), "standalone": len(non) - len(root),
        # --- on symptoms: does the graph find the planted root? ---
        "sym_graph_points_to_planted_root_incident": rate(sym, lambda r: r["g"].get("root_incident_id") == r["truth"]["root_incident_id"]),
        "sym_graph_points_to_planted_root_service": rate(sym, lambda r: r["g"].get("root_service") == r["truth"]["root_service"]),
        "sym_final_category_matches_planted": rate(sym, lambda r: r["a"]["category"] == r["truth"]["root_category"]),
        "sym_category_without_graph": rate(sym, lambda r: r["g"].get("own_category") == r["truth"]["root_category"]),
        "sym_handed_to_person": rate(sym, lambda r: r["human"]),
        "sym_confident_and_wrong": rate(sym, lambda r: not r["human"] and r["a"]["category"] != r["truth"]["root_category"]),
        "sym_graph_ambiguous": rate(sym, lambda r: r["g"].get("decision") == "ambiguous"),
        "sym_graph_found_nothing": rate(sym, lambda r: r["g"].get("decision") == "self"),
        "sym_graph_wrong_root_service": rate(sym, lambda r: r["g"].get("decision") == "upstream" and r["g"].get("root_service") != r["truth"]["root_service"]),
        # --- on roots and independent incidents: does the graph wrongly blame something upstream? ---
        "nonsym_graph_says_self": rate(non, lambda r: r["g"].get("decision") == "self"),
        "nonsym_false_upstream_attribution": rate(non, lambda r: r["g"].get("decision") == "upstream"),
        "nonsym_category_correct": rate(non, lambda r: r["a"]["category"] == r["truth"]["root_category"]),
    }


def mean_range(per_seed: list[dict], key: str):
    vals = [r[key] for r in per_seed if r[key] is not None]
    return {"mean": round(statistics.mean(vals), 3), "min": min(vals), "max": max(vals)} if vals else None


def run(count: int, seeds: list[int], cascade_rate: float, conditions: dict | None = None) -> dict:
    out = {"config": {"count": count, "seeds": seeds, "cascade_rate": cascade_rate, "provider": os.environ["CLOUDOPS_PROVIDER"],
                      "data": "SIMULATED"}, "conditions": {}}
    for name, c in (conditions or CONDITIONS).items():
        per_seed = [run_once(count, s, cascade_rate, c["span_hours"], c["noise_rate"], c["inject_rate"], c["drop_edges"]) for s in seeds]
        keys = [k for k in per_seed[0] if k not in ("incidents", "roots", "symptoms", "standalone")]
        out["conditions"][name] = {
            "settings": c,
            "avg_counts": {k: round(statistics.mean(r[k] for r in per_seed), 1) for k in ("incidents", "roots", "symptoms", "standalone")},
            "metrics": {k: mean_range(per_seed, k) for k in keys},
            "per_seed": per_seed,
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=80)
    ap.add_argument("--seeds", type=int, nargs="+", default=[11, 12, 13, 14, 15])
    ap.add_argument("--cascade-rate", type=float, default=0.25)
    ap.add_argument("--out", default="evals/results/graph_latest.json")
    a = ap.parse_args()
    res = run(a.count, a.seeds, a.cascade_rate)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=2))
    print(json.dumps({"config": res["config"]}, indent=2))
    for name, c in res["conditions"].items():
        print(f"\n== {name}  {c['settings']}  avg counts {c['avg_counts']}")
        for k, v in c["metrics"].items():
            print(f"  {k:46} mean {v['mean']:<6} (min {v['min']}, max {v['max']})")


if __name__ == "__main__":
    main()
