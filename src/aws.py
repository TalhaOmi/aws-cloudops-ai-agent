"""boto3 client factory. Local emulation: set AWS_ENDPOINT_URL (e.g. a Moto server); boto3 honours it."""
from __future__ import annotations

import boto3
from botocore.config import Config

from .config import get_settings


def client(service: str):
    return boto3.client(
        service,
        region_name=get_settings().region,
        config=Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=5, read_timeout=30),
    )


def bedrock_client():
    """Bedrock must never be redirected to the local Moto endpoint, so ignore AWS_ENDPOINT_URL here."""
    s = get_settings()
    return boto3.client(
        "bedrock-runtime",
        region_name=s.region,
        config=Config(
            retries={"max_attempts": 2, "mode": "standard"},
            connect_timeout=5,
            read_timeout=int(s.llm_timeout_s),
            ignore_configured_endpoint_urls=True,
        ),
    )
