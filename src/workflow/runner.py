"""A small local interpreter for the Amazon States Language (ASL) subset this project uses.

Supported: Task, Choice, Pass, Succeed, Fail; Retry (ErrorEquals, IntervalSeconds, MaxAttempts, BackoffRate);
Catch (ErrorEquals, Next, ResultPath); InputPath-free JSONPath for Parameters, ResultPath, Choice Variable.
It runs the SAME definition file that is deployed to AWS, so the local and cloud flows cannot drift apart.
"""
from __future__ import annotations

import copy
import re
import time
from typing import Any, Callable

MAX_TRANSITIONS = 50


class ExecutionFailed(Exception):
    def __init__(self, error: str, cause: str):
        super().__init__(f"{error}: {cause}")
        self.error, self.cause = error, cause


class _Missing:
    pass


MISSING = _Missing()


def get_path(doc: Any, path: str) -> Any:
    if path == "$":
        return doc
    cur = doc
    for part in path[2:].split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return MISSING
    return cur


def set_path(doc: Any, path: str, value: Any) -> Any:
    if path == "$":
        return value
    if not isinstance(doc, dict):
        doc = {}
    parts = path[2:].split(".")
    cur = doc
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = value
    return doc


def resolve_parameters(params: Any, state: Any) -> Any:
    if isinstance(params, dict):
        out = {}
        for k, v in params.items():
            if k.endswith(".$"):
                val = get_path(state, v)
                if val is MISSING:
                    raise ExecutionFailed("States.Runtime", f"path {v} not found")
                out[k[:-2]] = val
            else:
                out[k] = resolve_parameters(v, state)
        return out
    if isinstance(params, list):
        return [resolve_parameters(p, state) for p in params]
    return params


_COMPARATORS: dict[str, Callable[[Any, Any], bool]] = {
    "StringEquals": lambda a, b: a == b,
    "NumericEquals": lambda a, b: a == b,
    "NumericLessThan": lambda a, b: a < b,
    "NumericLessThanEquals": lambda a, b: a <= b,
    "NumericGreaterThan": lambda a, b: a > b,
    "NumericGreaterThanEquals": lambda a, b: a >= b,
    "BooleanEquals": lambda a, b: a is b,
}


def eval_rule(rule: dict, state: Any) -> bool:
    if "And" in rule:
        return all(eval_rule(r, state) for r in rule["And"])
    if "Or" in rule:
        return any(eval_rule(r, state) for r in rule["Or"])
    if "Not" in rule:
        return not eval_rule(rule["Not"], state)
    val = get_path(state, rule["Variable"])
    if "IsPresent" in rule:
        return (val is not MISSING) == rule["IsPresent"]
    if val is MISSING:
        return False
    for op, fn in _COMPARATORS.items():
        if op in rule:
            try:
                return fn(val, rule[op])
            except TypeError:
                return False
    raise ExecutionFailed("States.Runtime", f"unsupported choice rule {rule}")


def _matches(error_equals: list[str], error: str) -> bool:
    return "States.ALL" in error_equals or error in error_equals or (
        "States.TaskFailed" in error_equals and not error.startswith("States.")
    )


class LocalStateMachine:
    def __init__(self, definition: dict, resolver: Callable[[str], Callable], sleep: Callable[[float], None] = time.sleep):
        self.definition = definition
        self.resolver = resolver
        self.sleep = sleep

    def run(self, execution_input: dict) -> dict:
        states = self.definition["States"]
        state: Any = copy.deepcopy(execution_input)
        current = self.definition["StartAt"]
        history: list[dict] = []
        t_start = time.perf_counter()
        status, error, cause = "SUCCEEDED", None, None

        for _ in range(MAX_TRANSITIONS):
            spec = states[current]
            typ = spec["Type"]
            t0 = time.perf_counter()
            entry = {"state": current, "type": typ, "attempts": 0, "status": "ok", "error": None}
            history.append(entry)

            if typ == "Task":
                state, nxt, end = self._task(spec, state, entry)
            elif typ == "Pass":
                if "Result" in spec:
                    result = copy.deepcopy(spec["Result"])
                elif "Parameters" in spec:
                    result = resolve_parameters(spec["Parameters"], state)
                else:
                    result = state
                state = self._apply_result(spec, state, result)
                nxt, end = spec.get("Next"), spec.get("End", False)
            elif typ == "Choice":
                nxt, end = spec.get("Default"), False
                for rule in spec["Choices"]:
                    if eval_rule(rule, state):
                        nxt = rule["Next"]
                        break
                if nxt is None:
                    raise ExecutionFailed("States.NoChoiceMatched", current)
            elif typ == "Succeed":
                nxt, end = None, True
            elif typ == "Fail":
                entry["status"], entry["error"] = "failed", spec.get("Error")
                entry["duration_ms"] = int((time.perf_counter() - t0) * 1000)
                status, error, cause = "FAILED", spec.get("Error", "States.Fail"), spec.get("Cause", "")
                break
            else:
                raise ExecutionFailed("States.Runtime", f"unsupported state type {typ}")

            entry["duration_ms"] = int((time.perf_counter() - t0) * 1000)
            if end:
                break
            current = nxt
        else:
            raise ExecutionFailed("States.Runtime", "too many transitions (possible loop)")

        return {
            "status": status,
            "error": error,
            "cause": cause,
            "output": state,
            "history": history,
            "duration_ms": int((time.perf_counter() - t_start) * 1000),
        }

    def _apply_result(self, spec: dict, state: Any, result: Any) -> Any:
        rp = spec.get("ResultPath", "$")
        if rp is None:
            return state
        return set_path(state, rp, result)

    def _task(self, spec: dict, state: Any, entry: dict):
        fn = self.resolver(spec["Resource"])
        task_input = resolve_parameters(spec["Parameters"], state) if "Parameters" in spec else state
        retriers = [dict(r, _used=0) for r in spec.get("Retry", [])]
        while True:
            entry["attempts"] += 1
            try:
                result = fn(copy.deepcopy(task_input), None)
                return self._apply_result(spec, state, result), spec.get("Next"), spec.get("End", False)
            except Exception as exc:  # noqa: BLE001 - a Lambda failure is identified by its exception class name
                err = type(exc).__name__
                entry["error"] = err
                retrier = next((r for r in retriers if _matches(r["ErrorEquals"], err)), None)
                if retrier and retrier["_used"] < retrier.get("MaxAttempts", 3):
                    delay = retrier.get("IntervalSeconds", 1) * retrier.get("BackoffRate", 2.0) ** retrier["_used"]
                    retrier["_used"] += 1
                    self.sleep(delay)
                    continue
                for catcher in spec.get("Catch", []):
                    if _matches(catcher["ErrorEquals"], err):
                        entry["status"] = "caught"
                        info = {"Error": err, "Cause": str(exc)}
                        return self._apply_result({"ResultPath": catcher.get("ResultPath", "$")}, state, info), catcher["Next"], False
                entry["status"] = "failed"
                raise ExecutionFailed(err, str(exc)) from exc


_ARN_PLACEHOLDER = re.compile(r"\$\{(\w+?)FunctionArn\}")
_ARN_REAL = re.compile(r"function:([\w-]+)")


def function_name(resource: str) -> str:
    m = _ARN_PLACEHOLDER.fullmatch(resource) or _ARN_REAL.search(resource)
    if not m:
        raise ExecutionFailed("States.Runtime", f"cannot resolve resource '{resource}'")
    return m.group(1)
