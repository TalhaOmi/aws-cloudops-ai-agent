"""Incident report storage. DynamoDB rejects Python floats, so convert to/from Decimal at the boundary."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..aws import client
from ..config import get_settings


def _to_ddb(v: Any) -> Any:
    if isinstance(v, float):
        return Decimal(str(v))
    if isinstance(v, dict):
        return {k: _to_ddb(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_to_ddb(x) for x in v]
    return v


def _from_ddb(v: Any) -> Any:
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, dict):
        return {k: _from_ddb(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_from_ddb(x) for x in v]
    return v


def _table():
    import boto3

    s = get_settings()
    return boto3.resource("dynamodb", region_name=s.region).Table(s.table_name)


def ensure_table() -> None:
    ddb = client("dynamodb")
    name = get_settings().table_name
    try:
        ddb.describe_table(TableName=name)
        return
    except ddb.exceptions.ResourceNotFoundException:
        pass
    ddb.create_table(
        TableName=name,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": "incident_id", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "incident_id", "KeyType": "HASH"}],
    )


def put_report(report: dict[str, Any]) -> None:
    _table().put_item(Item=_to_ddb(report))


def get_report(incident_id: str) -> dict[str, Any] | None:
    item = _table().get_item(Key={"incident_id": incident_id}).get("Item")
    return _from_ddb(item) if item else None


def list_reports(limit: int = 500) -> list[dict[str, Any]]:
    t = _table()
    items: list[dict[str, Any]] = []
    resp = t.scan(Limit=limit)
    items += resp.get("Items", [])
    while "LastEvaluatedKey" in resp and len(items) < limit:
        resp = t.scan(ExclusiveStartKey=resp["LastEvaluatedKey"], Limit=limit)
        items += resp.get("Items", [])
    out = [_from_ddb(i) for i in items]
    return sorted(out, key=lambda r: r.get("created_at", ""), reverse=True)
