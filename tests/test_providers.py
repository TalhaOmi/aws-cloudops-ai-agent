import json

import pytest
import requests
from botocore.exceptions import ClientError

from src.providers import ProviderError, get_provider
from src.providers.bedrock import BedrockProvider
from src.providers.mock import MockProvider
from src.providers.ollama import OllamaProvider


def test_factory():
    assert get_provider("mock").name == "mock"
    assert get_provider("ollama").name == "ollama"
    assert get_provider("bedrock").name == "bedrock"
    with pytest.raises(ValueError):
        get_provider("gpt-nope")


class FakeBedrock:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def converse(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return self.response


def test_bedrock_converse_request_and_parse():
    resp = {"output": {"message": {"content": [{"text": '{"root_cause":"x"}'}]}}, "usage": {"inputTokens": 12, "outputTokens": 5}}
    fake = FakeBedrock(response=resp)
    res = BedrockProvider(model_id="m1", client=fake).generate("hello")
    call = fake.calls[0]
    assert call["modelId"] == "m1" and call["messages"][0]["content"][0]["text"] == "hello"
    assert call["inferenceConfig"]["temperature"] == 0.0
    assert res.text == '{"root_cause":"x"}' and res.input_tokens == 12 and res.output_tokens == 5


def test_bedrock_throttle_becomes_provider_error():
    err = ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "Converse")
    with pytest.raises(ProviderError):
        BedrockProvider(model_id="m1", client=FakeBedrock(error=err)).generate("x")


def test_bedrock_malformed_response_becomes_provider_error():
    with pytest.raises(ProviderError):
        BedrockProvider(model_id="m1", client=FakeBedrock(response={})).generate("x")


class FakeResp:
    def __init__(self, body, status=200):
        self.body, self.status = body, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status}")

    def json(self):
        return self.body


def test_ollama_request_and_parse(monkeypatch):
    seen = {}

    def fake_post(url, json=None, timeout=None):
        seen.update(url=url, json=json, timeout=timeout)
        return FakeResp({"response": '{"a":1}', "prompt_eval_count": 30, "eval_count": 9})

    monkeypatch.setattr(requests, "post", fake_post)
    res = OllamaProvider(url="http://h:1/", model="llama3.2", timeout_s=7).generate("p")
    assert seen["url"] == "http://h:1/api/generate" and seen["json"]["stream"] is False
    assert seen["json"]["options"]["temperature"] == 0 and seen["timeout"] == 7
    assert res.text == '{"a":1}' and res.input_tokens == 30


@pytest.mark.parametrize("exc", [requests.ConnectionError("down"), requests.Timeout("slow")])
def test_ollama_network_errors(monkeypatch, exc):
    def boom(*a, **k):
        raise exc

    monkeypatch.setattr(requests, "post", boom)
    with pytest.raises(ProviderError):
        OllamaProvider().generate("p")


def test_ollama_http_error(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResp({}, status=500))
    with pytest.raises(ProviderError):
        OllamaProvider().generate("p")


def test_mock_only_reads_alarm_and_logs_not_runbooks():
    prompt = ("severity_hint: high\n<alarm>\nalarm: x\n</alarm>\n<logs>\nERROR: No space left on device\n</logs>\n"
              '<runbook id="rb-z">too many connections, certificate has expired</runbook>')
    out = json.loads(MockProvider().generate(prompt).text)
    assert out["category"] == "disk_full" and out["runbook_ids"] == ["rb-z"]


def test_mock_unknown_when_no_evidence():
    out = json.loads(MockProvider().generate("<alarm>a</alarm><logs>INFO all fine</logs>").text)
    assert out["category"] == "unknown" and out["confidence"] <= 0.5
