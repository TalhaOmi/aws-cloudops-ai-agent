"""Step 3: retrieve the most relevant runbooks from S3 using TF-IDF cosine similarity.

Deliberately dependency-free and deterministic. Swap `rank()` for embeddings later without touching the workflow.
"""
from __future__ import annotations

import math
import re
from collections import Counter

from ..config import get_settings
from ..logging_utils import log
from ..storage import s3_store

STOP = set("the and for with that this from are was were has have not but you your all any can will into out over its our their".split())
TOP_K = 2
MIN_SCORE = 0.05


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_]+", text.lower()) if len(t) > 2 and t not in STOP]


def parse_runbook(key: str, text: str) -> dict:
    meta, body = {}, text
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        body = m.group(2)
    rid = meta.get("id") or key.rsplit("/", 1)[-1].removesuffix(".md")
    tags = [t.strip() for t in meta.get("tags", "").strip("[]").split(",") if t.strip()]
    return {"id": rid, "title": meta.get("title", rid), "tags": tags, "body": body, "key": key}


def rank(query: str, docs: list[dict], top_k: int = TOP_K) -> list[dict]:
    if not docs:
        return []
    doc_tf = []
    for d in docs:
        # Title and tags are strong signals, so weight them by repetition.
        toks = tokenize(d["title"]) * 3 + tokenize(" ".join(d["tags"])) * 3 + tokenize(d["body"])
        doc_tf.append(Counter(toks))
    n = len(docs)
    df = Counter(t for tf in doc_tf for t in tf)
    idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}

    def vec(tf: Counter) -> dict[str, float]:
        return {t: (1 + math.log(c)) * idf[t] for t, c in tf.items() if t in idf}

    def norm(v):
        return math.sqrt(sum(x * x for x in v.values())) or 1.0

    q = vec(Counter(tokenize(query)))
    qn = norm(q)
    scored = []
    for d, tf in zip(docs, doc_tf):
        dv = vec(tf)
        score = sum(w * dv.get(t, 0.0) for t, w in q.items()) / (qn * norm(dv))
        scored.append((score, d))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {"id": d["id"], "title": d["title"], "score": round(s, 4), "text": d["body"][:2500]}
        for s, d in scored[:top_k]
        if s >= MIN_SCORE
    ]


def handler(state: dict, context=None) -> dict:
    s = get_settings()
    inc, logs = state["incident"], state.get("logs", {})
    docs = []
    for key in s3_store.list_keys(s.runbook_bucket, "runbooks/"):
        if key.endswith(".md"):
            docs.append(parse_runbook(key, s3_store.get_text(s.runbook_bucket, key) or ""))

    # Query: alarm + reason + warnings/errors only (INFO lines are noise).
    severe = [l["message"] for l in logs.get("lines", []) if l["level"] in {"ERROR", "FATAL", "WARN", "CRITICAL"}]
    query = " ".join([inc["alarm_name"], inc["service"], inc["reason"], *severe])
    found = rank(query, docs)
    log("runbooks_retrieved", incident_id=inc["incident_id"], corpus=len(docs), top=[(r["id"], r["score"]) for r in found])
    return {"matches": found, "found": bool(found), "corpus_size": len(docs)}
