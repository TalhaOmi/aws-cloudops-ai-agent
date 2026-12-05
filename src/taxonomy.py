"""Shared vocabulary: root-cause categories and severities."""
CATEGORIES = [
    "db_connection_exhaustion",
    "lambda_throttling",
    "disk_full",
    "memory_leak_oom",
    "bad_deploy",
    "cert_expired",
    "dynamodb_throttling",
    "iam_access_denied",
    "unknown",
]
SEVERITIES = ["low", "medium", "high", "critical"]


def severity_rank(s: str) -> int:
    return SEVERITIES.index(s) if s in SEVERITIES else 0
