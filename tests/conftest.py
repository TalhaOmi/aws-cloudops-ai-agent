import os

import pytest
from moto import mock_aws

# Never touch real AWS from tests, regardless of the developer's shell.
os.environ.update(
    AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test", AWS_DEFAULT_REGION="us-east-1",
    CLOUDOPS_PROVIDER="mock",
)
os.environ.pop("AWS_ENDPOINT_URL", None)
os.environ.pop("AWS_PROFILE", None)


@pytest.fixture
def aws():
    """In-process emulated S3 + DynamoDB with buckets, table and runbooks ready."""
    with mock_aws():
        from src.storage.bootstrap import bootstrap

        bootstrap()
        yield


@pytest.fixture
def no_sleep():
    return lambda s: None
