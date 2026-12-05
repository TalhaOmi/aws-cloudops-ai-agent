"""Deterministic offline 'model'. Lets tests, CI and evals run with no LLM and no cost.

It only reads the <alarm> and <logs> sections of the prompt (never the runbook text), the same
evidence a real model should rely on.
"""
from __future__ import annotations

import json
import re
import time

from .base import ProviderResult

RULES: dict[str, dict] = {
    "db_connection_exhaustion": {
        "keywords": ["too many connections", "connection pool", "remaining connection slots", "max_connections", "pool exhausted"],
        "cause": "The database connection pool is exhausted, so new requests cannot get a connection.",
        "actions": ["Check active connections and long-running queries", "Raise max_connections or add a connection proxy", "Fix connection leaks in the application"],
    },
    "lambda_throttling": {
        "keywords": ["throttl", "concurrent executions", "reservedconcurrency", "rate exceeded", "toomanyrequestsexception"],
        "cause": "Lambda concurrency limit was reached and invocations are being throttled.",
        "actions": ["Review reserved and account concurrency", "Request a concurrency quota increase", "Add SQS buffering in front of the function"],
    },
    "disk_full": {
        "keywords": ["no space left", "disk usage", "enospc", "filesystem full", "disk full"],
        "cause": "The volume is full, so writes are failing.",
        "actions": ["Find the largest directories and rotate or delete old logs", "Expand the EBS volume", "Add disk usage alarms at 80 percent"],
    },
    "memory_leak_oom": {
        "keywords": ["outofmemory", "oom", "out of memory", "killed process", "heap", "memory utilization"],
        "cause": "The service is running out of memory (likely a leak) and is being OOM-killed.",
        "actions": ["Capture a heap dump before restart", "Raise the task memory limit as a stopgap", "Roll back the most recent release if the leak is new"],
    },
    "bad_deploy": {
        "keywords": ["deployment", "regression", "nullpointer", "unhandled exception", "version 2", "release", "http 500"],
        "cause": "A recent deployment introduced a regression that is causing a spike in 5xx errors.",
        "actions": ["Compare error rate before and after the deploy", "Roll back to the previous version", "Add a canary stage to the pipeline"],
    },
    "cert_expired": {
        "keywords": ["certificate has expired", "x509", "ssl handshake", "cert expired", "certificate verify failed", "notafter"],
        "cause": "A TLS certificate has expired, so TLS handshakes are failing.",
        "actions": ["Renew or re-issue the certificate in ACM", "Verify the renewal automation", "Add an expiry alarm 30 days ahead"],
    },
    "dynamodb_throttling": {
        "keywords": ["provisionedthroughputexceeded", "throttlingexception", "hot partition", "consumed capacity", "write capacity"],
        "cause": "DynamoDB requests exceed provisioned or partition throughput and are throttled.",
        "actions": ["Switch to on-demand or raise provisioned capacity", "Check for hot partition keys", "Add exponential backoff with jitter in clients"],
    },
    "iam_access_denied": {
        "keywords": ["accessdenied", "access denied", "not authorized to perform", "403 forbidden", "explicit deny", "assumerole"],
        "cause": "An IAM policy or role change is denying access the service depends on.",
        "actions": ["Check CloudTrail for the denied API call and principal", "Review recent IAM or bucket policy changes", "Restore the previous policy and re-test"],
    },
}

SEV_ORDER = ["low", "medium", "high", "critical"]


def _section(prompt: str, tag: str) -> str:
    m = re.search(rf"<{tag}>(.*?)</{tag}>", prompt, re.S)
    return m.group(1) if m else ""


class MockProvider:
    name = "mock"
    model = "rule-based-v1"

    def generate(self, prompt: str) -> ProviderResult:
        t0 = time.perf_counter()
        evidence_text = (_section(prompt, "alarm") + "\n" + _section(prompt, "logs")).lower()

        best, best_hits, best_matched = "unknown", 0, []
        for cat, rule in RULES.items():
            matched = [k for k in rule["keywords"] if k in evidence_text]
            if len(matched) > best_hits:
                best, best_hits, best_matched = cat, len(matched), matched

        hint = (re.search(r"severity_hint:\s*(\w+)", prompt) or [None, "medium"])[1]
        rb_ids = re.findall(r'<runbook id="([^"]+)"', prompt)

        if best == "unknown":
            out = {
                "root_cause": "Insufficient evidence to determine a root cause from the available logs.",
                "category": "unknown",
                "confidence": 0.3,
                "severity": hint,
                "evidence": [],
                "recommended_actions": ["Collect more telemetry and escalate to on-call"],
                "runbook_ids": rb_ids[:1],
            }
        else:
            rule = RULES[best]
            out = {
                "root_cause": rule["cause"],
                "category": best,
                "confidence": min(0.95, 0.55 + 0.1 * best_hits),
                "severity": hint,
                "evidence": [f"log/alarm mentions '{k}'" for k in best_matched][:4],
                "recommended_actions": rule["actions"],
                "runbook_ids": rb_ids[:1],
            }
        return ProviderResult(
            text=json.dumps(out),
            provider=self.name,
            model=self.model,
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )
