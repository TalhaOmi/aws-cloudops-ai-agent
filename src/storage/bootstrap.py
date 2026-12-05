"""Create buckets/table and upload runbooks. Idempotent, works against Moto server or real AWS."""
from __future__ import annotations

from pathlib import Path

from ..aws import client
from ..config import get_settings
from . import dynamo_store, s3_store

RUNBOOK_DIR = Path(__file__).resolve().parents[2] / "runbooks"


def ensure_bucket(name: str) -> None:
    s3 = client("s3")
    region = get_settings().region
    try:
        s3.head_bucket(Bucket=name)
        return
    except Exception:
        pass
    if region == "us-east-1":
        s3.create_bucket(Bucket=name)
    else:
        s3.create_bucket(Bucket=name, CreateBucketConfiguration={"LocationConstraint": region})


def upload_runbooks(directory: Path = RUNBOOK_DIR) -> int:
    s = get_settings()
    n = 0
    for p in sorted(directory.glob("*.md")):
        s3_store.put_text(s.runbook_bucket, f"runbooks/{p.name}", p.read_text(encoding="utf-8"))
        n += 1
    return n


def bootstrap(upload: bool = True) -> dict:
    s = get_settings()
    ensure_bucket(s.runbook_bucket)
    ensure_bucket(s.log_bucket)
    dynamo_store.ensure_table()
    return {"runbooks_uploaded": upload_runbooks() if upload else 0}


if __name__ == "__main__":
    print(bootstrap())
