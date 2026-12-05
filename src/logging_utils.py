"""Structured JSON logs: in Lambda, stdout goes to CloudWatch Logs where Logs Insights can query fields."""
from __future__ import annotations

import json
import logging
import sys
import time

_logger = logging.getLogger("cloudops")
if not _logger.handlers:
    _h = logging.StreamHandler(sys.stdout)
    _h.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_h)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False


def log(event: str, **fields) -> None:
    _logger.info(json.dumps({"ts": round(time.time(), 3), "event": event, **fields}, default=str))
