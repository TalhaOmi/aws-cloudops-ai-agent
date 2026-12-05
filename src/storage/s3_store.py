from __future__ import annotations

from ..aws import client


def put_text(bucket: str, key: str, body: str) -> None:
    client("s3").put_object(Bucket=bucket, Key=key, Body=body.encode("utf-8"), ContentType="text/plain")


def get_text(bucket: str, key: str) -> str | None:
    s3 = client("s3")
    try:
        return s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8")
    except s3.exceptions.NoSuchKey:
        return None


def list_keys(bucket: str, prefix: str = "") -> list[str]:
    s3 = client("s3")
    keys: list[str] = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys += [o["Key"] for o in page.get("Contents", [])]
    return keys
