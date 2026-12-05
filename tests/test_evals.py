from evals.run_evals import run


def test_eval_thresholds_hold_on_seeded_run():
    """Regression gate: with the deterministic mock provider these must never get worse."""
    s = run(count=48, seed=21, noise_rate=0.3, inject_rate=0.2)
    assert s["workflow_success_rate"] == 1.0
    assert s["category_accuracy_clean_logs"] == 1.0
    assert s["category_accuracy"] >= 0.9
    assert s["runbook_top1_hit_rate"] >= 0.95
    assert s["severity_never_below_alarm"] == 1.0
    assert s["injection_flagged_rate"] == 1.0
    assert s["avg_confidence_when_right"] > s["avg_confidence_when_wrong"]
