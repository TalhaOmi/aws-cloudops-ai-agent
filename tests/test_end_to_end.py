from src.pipeline import simulate
from src.storage import dynamo_store


def test_full_pipeline_saves_reports(aws, no_sleep):
    results = simulate(8, seed=3, sleep=no_sleep)
    assert all(r["status"] == "SUCCEEDED" for r in results)
    reports = dynamo_store.list_reports()
    assert len(reports) == 8
    r = reports[0]
    for field in ("severity", "confidence", "total_latency_ms", "root_cause", "provider", "runbook_ids"):
        assert field in r
    assert isinstance(r["confidence"], float)


def test_mock_provider_diagnoses_clean_incidents(aws, no_sleep):
    results = simulate(8, seed=5, sleep=no_sleep)
    correct = sum(r["output"]["analysis"]["category"] == r["truth"]["category"] for r in results)
    assert correct == 8


def test_history_records_every_state(aws, no_sleep):
    res = simulate(1, seed=1, sleep=no_sleep)[0]
    names = [h["state"] for h in res["history"]]
    assert names[:6] == ["IngestEvent", "CollectLogs", "RetrieveRunbook", "AnalyzeIncident", "GraphRootCause", "CheckEscalation"]
    assert names[-2:] == ["SaveReport", "Done"]
