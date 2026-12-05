from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from src.pipeline import simulate

@pytest.fixture(autouse=True)
def fresh_cache():
    st.cache_data.clear()  # the dashboard caches reads for 5s; tests must not see each other
    yield


APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")


def test_dashboard_renders_reports(aws, no_sleep):
    simulate(10, seed=2, sleep=no_sleep)
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    labels = {m.label for m in at.metric}
    assert {"Incidents", "Avg confidence", "p50 total latency", "p95 total latency", "Needs human"} <= labels
    assert next(m for m in at.metric if m.label == "Incidents").value == "10"


def test_dashboard_empty_state(aws):
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception and any("No reports yet" in i.value for i in at.info)
