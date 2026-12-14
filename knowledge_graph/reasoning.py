"""Turns graph query results into a root-cause decision with evidence, and merges it into an analysis.

The graph only ever ADDS information: it can raise confidence on an unclear incident, or label it as downstream of
a failing service, but a case it cannot settle stays low-confidence so the workflow's escalation rule hands it to a person.
"""
from __future__ import annotations

from typing import Any

from .backends import SLACK_S, WINDOW_S, CypherGraph

CONFIDENT = 0.5  # same threshold the workflow's CheckEscalation uses


def _fmt_lead(sec: int) -> str:
    sec = int(sec)
    if sec >= 0:
        return f"{sec // 60} min {sec % 60} s before this incident"
    return f"{-sec} s after this incident (clock skew)"


def investigate(graph: CypherGraph, incident_id: str, service: str, window_s: int = WINDOW_S,
                slack_s: int = SLACK_S) -> dict[str, Any]:
    """Run the graph queries for one incident. decision is 'self', 'upstream' or 'ambiguous'."""
    cands = graph.root_cause_candidates(incident_id, window_s, slack_s)
    services = sorted({c["service"] for c in cands})

    if not cands:
        return {"decision": "self", "root_service": service, "root_incident_id": incident_id, "root_category": None,
                "root_confidence": None, "confidence": None, "hops": 0,
                "evidence": ["No incident on any upstream service within the time window; treating this as the origin."],
                "candidates": []}

    if len(services) > 1:
        return {"decision": "ambiguous", "root_service": None, "root_incident_id": None, "root_category": None,
                "root_confidence": None, "confidence": None, "hops": None,
                "evidence": [f"Several upstream services have a possible origin incident: {', '.join(services)}. A person should decide."],
                "candidates": cands}

    # Exactly one failing top-most upstream service: pick its earliest incident in the window.
    best = sorted(cands, key=lambda c: (c["hops"], c["ts"]))[0]
    root_id, root_svc = best["incident_id"], best["service"]
    cat = best["category"] if best["category"] not in (None, "unknown") else None

    evidence: list[str] = []
    up = {u["service"]: u["hops"] for u in graph.upstream_services(service)}
    if root_svc in up:
        evidence.append(f"{service} depends on {root_svc} ({up[root_svc]} hop{'s' if up[root_svc] != 1 else ''} upstream).")
    evidence.append(f"Incident {root_id} on {root_svc} ({cat or 'cause unknown'}, confidence {best['confidence']:.2f}) "
                    f"started {_fmt_lead(best['lead_s'])}.")
    chain = [j for j in graph.upstream_incidents(incident_id, window_s, slack_s) if j["incident_id"] != root_id]
    if chain:
        evidence.append("Other incidents on upstream services in the window: "
                        + ", ".join(f"{j['incident_id']} ({j['service']})" for j in chain[:4]) + ".")
    repeat = next((r for r in graph.repeat_offenders(2) if r["service"] == root_svc and r["category"] == cat), None)
    if repeat:
        evidence.append(f"{root_svc} is a repeat offender: {repeat['n']} {repeat['category']} incidents on record.")
    shared = next((s for s in graph.shared_root_cause(1) if s["root_incident_id"] == root_id), None)
    if shared:
        evidence.append(f"{shared['symptoms']} other incident(s) already attributed to the same root incident.")

    conf = 0.55
    conf += 0.10 if best["hops"] == 1 else 0.0          # direct dependency
    conf += 0.10 if repeat else 0.0                      # history of the same failure
    conf += 0.10 if (best["confidence"] or 0) >= 0.8 else 0.0  # the root's own diagnosis was strong
    return {"decision": "upstream", "root_service": root_svc, "root_incident_id": root_id, "root_category": cat,
            "root_confidence": best["confidence"], "confidence": round(min(conf, 0.85), 2), "hops": best["hops"],
            "evidence": evidence, "candidates": cands}


def apply_graph_result(analysis: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Merge a graph decision into an analysis dict (returns a new dict)."""
    a = dict(analysis)
    flags = set(a.get("guardrail_flags", []))
    own_cat, own_conf = a.get("category"), float(a.get("confidence", 0))
    a["graph"] = {"decision": result["decision"], "root_service": result["root_service"],
                  "root_incident_id": result["root_incident_id"], "root_category": result["root_category"],
                  "confidence": result["confidence"], "hops": result["hops"],
                  "own_category": own_cat, "own_confidence": own_conf}
    own_confident = own_cat not in (None, "unknown") and own_conf >= CONFIDENT
    d = result["decision"]

    if d == "upstream":
        if own_confident:
            flags.add("graph_upstream_failure_present")  # its own diagnosis stands; the graph evidence is attached
        elif result["root_category"]:
            a["root_cause"] = f"Likely caused by an upstream failure at {result['root_service']}: " \
                              f"{result['root_category'].replace('_', ' ')} (incident {result['root_incident_id']})."
            a["category"] = result["root_category"]
            a["confidence"] = result["confidence"]
            flags.add("graph_root_cause")
        else:
            a["root_cause"] = f"Probably originates upstream at {result['root_service']}, but that incident's cause is not identified."
            a["confidence"] = round(min(own_conf, 0.45), 2)
            flags.add("graph_root_service_only")
        a["evidence"] = list(a.get("evidence", [])) + result["evidence"]
        a["recommended_actions"] = list(a.get("recommended_actions", []))
        if result["root_service"] and not own_confident:
            a["recommended_actions"].insert(0, f"Investigate {result['root_service']} first (incident {result['root_incident_id']}).")
    elif d == "ambiguous":
        flags.add("graph_ambiguous")
        a["evidence"] = list(a.get("evidence", [])) + result["evidence"]
        if not own_confident:
            a["confidence"] = round(min(own_conf, 0.4), 2)
    a["guardrail_flags"] = sorted(flags)
    return a
