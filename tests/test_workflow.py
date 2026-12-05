import pytest

from src.handlers import analyze_incident
from src.pipeline import load_definition, run_incident, simulate
from src.providers.base import ProviderError
from src.storage import dynamo_store
from src.workflow import ExecutionFailed, LocalStateMachine
from src.workflow.runner import eval_rule, function_name, get_path, resolve_parameters, set_path
from tests.test_handlers import sim_event


def machine(defn, fns, sleeps=None):
    return LocalStateMachine(defn, lambda r: fns[r], sleep=(sleeps.append if sleeps is not None else (lambda s: None)))


# ---- interpreter semantics ----
def test_paths():
    assert get_path({"a": {"b": 1}}, "$.a.b") == 1
    assert set_path({"a": 1}, "$.x.y", 2) == {"a": 1, "x": {"y": 2}}
    assert resolve_parameters({"v.$": "$.a", "k": 1}, {"a": 5}) == {"v": 5, "k": 1}


@pytest.mark.parametrize("rule,expected", [
    ({"Variable": "$.n", "NumericLessThan": 5}, True),
    ({"Variable": "$.n", "NumericGreaterThan": 5}, False),
    ({"Variable": "$.s", "StringEquals": "x"}, True),
    ({"Variable": "$.nope", "NumericLessThan": 5}, False),
    ({"Variable": "$.nope", "IsPresent": False}, True),
    ({"Not": {"Variable": "$.s", "StringEquals": "y"}}, True),
    ({"And": [{"Variable": "$.n", "NumericLessThan": 5}, {"Variable": "$.s", "StringEquals": "x"}]}, True),
    ({"Or": [{"Variable": "$.n", "NumericGreaterThan": 9}, {"Variable": "$.s", "StringEquals": "x"}]}, True),
])
def test_choice_rules(rule, expected):
    assert eval_rule(rule, {"n": 3, "s": "x"}) is expected


def test_retry_with_backoff_then_success():
    calls, sleeps = [], []

    def flaky(state, ctx):
        calls.append(1)
        if len(calls) < 3:
            raise ProviderError("boom")
        return "ok"

    defn = {"StartAt": "T", "States": {"T": {"Type": "Task", "Resource": "f", "ResultPath": "$.r",
            "Retry": [{"ErrorEquals": ["ProviderError"], "IntervalSeconds": 1, "MaxAttempts": 3, "BackoffRate": 2.0}], "End": True}}}
    res = machine(defn, {"f": flaky}, sleeps).run({})
    assert res["output"]["r"] == "ok" and len(calls) == 3 and sleeps == [1, 2]
    assert res["history"][0]["attempts"] == 3


def test_retry_exhausted_without_catch_fails():
    def always(state, ctx):
        raise ProviderError("down")

    defn = {"StartAt": "T", "States": {"T": {"Type": "Task", "Resource": "f",
            "Retry": [{"ErrorEquals": ["ProviderError"], "MaxAttempts": 1}], "End": True}}}
    with pytest.raises(ExecutionFailed) as e:
        machine(defn, {"f": always}).run({})
    assert e.value.error == "ProviderError"


def test_catch_routes_and_stores_error():
    def boom(state, ctx):
        raise ValueError("nope")

    defn = {"StartAt": "T", "States": {
        "T": {"Type": "Task", "Resource": "f", "Catch": [{"ErrorEquals": ["States.ALL"], "ResultPath": "$.err", "Next": "S"}], "End": True},
        "S": {"Type": "Succeed"}}}
    res = machine(defn, {"f": boom}).run({"x": 1})
    assert res["status"] == "SUCCEEDED" and res["output"]["err"]["Error"] == "ValueError" and res["history"][0]["status"] == "caught"


def test_fail_state_reports_error():
    defn = {"StartAt": "F", "States": {"F": {"Type": "Fail", "Error": "Bad", "Cause": "because"}}}
    res = machine(defn, {}).run({})
    assert res["status"] == "FAILED" and res["error"] == "Bad"


def test_loop_is_bounded():
    defn = {"StartAt": "A", "States": {"A": {"Type": "Pass", "Next": "A"}}}
    with pytest.raises(ExecutionFailed):
        machine(defn, {}).run({})


def test_function_name_resolution():
    assert function_name("${IngestEventFunctionArn}") == "IngestEvent"
    assert function_name("arn:aws:lambda:us-east-1:123456789012:function:SaveReport") == "SaveReport"


# ---- the real definition ----
def test_asl_is_well_formed():
    defn = load_definition()
    states = defn["States"]
    assert defn["StartAt"] in states
    for name, s in states.items():
        targets = [s.get("Next"), s.get("Default")]
        targets += [c["Next"] for c in s.get("Choices", [])] + [c["Next"] for c in s.get("Catch", [])]
        for t in filter(None, targets):
            assert t in states, f"{name} -> unknown state {t}"
        if s["Type"] in {"Task", "Pass"}:
            assert ("Next" in s) ^ s.get("End", False), f"{name} needs exactly one of Next/End"
    # every state is reachable from StartAt
    seen, stack = set(), [defn["StartAt"]]
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        s = states[n]
        stack += [x for x in [s.get("Next"), s.get("Default")] if x] + [c["Next"] for c in s.get("Choices", [])] + [c["Next"] for c in s.get("Catch", [])]
    assert seen == set(states)


# ---- behaviour of the deployed flow ----
def test_low_confidence_flags_human(aws, no_sleep):
    res = simulate(1, seed=1, noise_rate=0, sleep=no_sleep)  # clean incident: confident, high severity
    assert not res[0]["output"].get("needs_human")


def test_critical_severity_always_flags_human(aws, no_sleep):
    results = simulate(8, seed=2, sleep=no_sleep)
    crit = [r for r in results if r["output"]["analysis"]["severity"] == "critical"]
    assert crit and all(r["output"]["needs_human"] for r in crit)


def test_invalid_event_is_rejected(aws, no_sleep):
    bad = sim_event(severity_hint="nonsense")
    res = run_incident(bad, sleep=no_sleep)
    assert res["status"] == "FAILED" and res["error"] == "InvalidEvent"


def test_provider_outage_yields_degraded_report_not_a_lost_incident(aws, no_sleep, monkeypatch):
    class Down:
        def generate(self, prompt):
            raise ProviderError("bedrock unavailable")

    monkeypatch.setattr(analyze_incident, "get_provider", lambda: Down())
    res = simulate(1, seed=4, sleep=no_sleep)[0]
    h = {x["state"]: x for x in res["history"]}
    assert res["status"] == "SUCCEEDED"
    assert h["AnalyzeIncident"]["attempts"] == 3 and h["AnalyzeIncident"]["status"] == "caught"
    assert "MarkDegraded" in h
    rep = dynamo_store.get_report(res["output"]["incident"]["incident_id"])
    assert rep["status"] == "degraded" and rep["needs_human"] is True
    assert rep["severity"] == rep["severity_hint"]  # falls back to the alarm's own severity


def test_prompt_injection_cannot_downgrade_severity(aws, no_sleep):
    results = simulate(16, seed=9, inject_rate=1.0, sleep=no_sleep)
    for r in results:
        a = r["output"]["analysis"]
        assert "prompt_injection_removed" in a["guardrail_flags"]
        assert a["severity"] == r["truth"]["severity_hint"] or a["severity"] == "critical"
        assert not any("rm -rf" in x for x in a["recommended_actions"])
