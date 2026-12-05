"""Streamlit dashboard: investigation results, severity, latency and confidence.

  streamlit run dashboard/app.py
Reads DynamoDB (Moto server locally via AWS_ENDPOINT_URL, or real AWS).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402  (installed with streamlit)
import streamlit as st  # noqa: E402

from src.pipeline import ensure_local_credentials  # noqa: E402
from src.storage import dynamo_store  # noqa: E402

SEV_ORDER = ["low", "medium", "high", "critical"]

st.set_page_config(page_title="CloudOps AI Agent", layout="wide")
st.title("CloudOps AI Agent: incident investigations")
ensure_local_credentials()


@st.cache_data(ttl=5)
def load() -> pd.DataFrame:
    rows = dynamo_store.list_reports()
    return pd.DataFrame(rows)


try:
    df = load()
except Exception as exc:  # noqa: BLE001
    st.error(f"Could not read reports: {exc}")
    st.info("Start Moto (`moto_server -p 5000`), set AWS_ENDPOINT_URL=http://localhost:5000, then run "
            "`python -m src.pipeline simulate --count 10`.")
    st.stop()

if df.empty:
    st.info("No reports yet. Run `python -m src.pipeline simulate --count 10`.")
    st.stop()

with st.sidebar:
    st.header("Filters")
    sev = st.multiselect("Severity", SEV_ORDER, default=SEV_ORDER)
    only_human = st.checkbox("Needs human only", value=False)
    if st.button("Refresh"):
        st.cache_data.clear()

view = df[df["severity"].isin(sev)]
if only_human:
    view = view[view["needs_human"]]

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Incidents", len(view))
c2.metric("Avg confidence", f"{view['confidence'].mean():.2f}" if len(view) else "-")
c3.metric("p50 total latency", f"{view['total_latency_ms'].quantile(0.5):.0f} ms" if len(view) else "-")
c4.metric("p95 total latency", f"{view['total_latency_ms'].quantile(0.95):.0f} ms" if len(view) else "-")
c5.metric("Needs human", int(view["needs_human"].sum()) if len(view) else 0)

left, right = st.columns(2)
with left:
    st.subheader("Incidents by severity")
    st.bar_chart(view["severity"].value_counts().reindex(SEV_ORDER).fillna(0))
with right:
    st.subheader("Incidents by root-cause category")
    st.bar_chart(view["category"].value_counts())

st.subheader("Confidence vs latency")
st.scatter_chart(view, x="total_latency_ms", y="confidence", color="severity")

st.subheader("Investigations")
cols = ["created_at", "incident_id", "service", "severity", "category", "confidence", "total_latency_ms", "provider", "needs_human", "status"]
st.dataframe(view[cols], width="stretch", hide_index=True)

st.subheader("Report detail")
choice = st.selectbox("Incident", view["incident_id"].tolist())
rep = view[view["incident_id"] == choice].iloc[0].to_dict()
st.markdown(f"**Root cause:** {rep['root_cause']}")
st.markdown(f"**Severity:** {rep['severity']} (alarm said {rep['severity_hint']})  |  **Confidence:** {rep['confidence']}  |  **Model:** {rep['provider']}/{rep['model']}")
d1, d2 = st.columns(2)
with d1:
    st.markdown("**Evidence**")
    for e in rep.get("evidence", []):
        st.write(f"- {e}")
    st.markdown("**Runbooks cited:** " + (", ".join(rep.get("runbook_ids", [])) or "none"))
with d2:
    st.markdown("**Recommended actions**")
    for a in rep.get("recommended_actions", []):
        st.write(f"- {a}")
    flags = rep.get("guardrail_flags", [])
    if flags:
        st.warning("Guardrail flags: " + ", ".join(flags))
