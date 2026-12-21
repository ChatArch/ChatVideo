"""The package usage query is an explicit, read-only, redacted developer API operation."""

import json
import time
from http.client import IncompleteRead

import pytest
from click.testing import CliRunner

from chatvideo.cli import main
from chatvideo.config import Settings
from chatvideo.providers import kling
from chatvideo.providers.base import ProviderError


@pytest.fixture
def usage(monkeypatch, tmp_path):
    settings = Settings(home=tmp_path / "no-jobs", origin="http://localhost", login_instance="test",
                        kling_key="example-unprintable")
    monkeypatch.setattr(Settings, "from_env", lambda: settings)
    calls = []

    def reply(method, url, **kwargs):
        calls.append((method, url, kwargs))
        raise AssertionError("no request expected")

    monkeypatch.setattr(kling, "http_json", reply)
    return settings, calls


def invoke(*argv, status="ok"):
    res = CliRunner().invoke(main, ["kling", "usage", *argv])
    assert res.exit_code == (0 if status == "ok" else 1), (res.output, res.exception)
    data = json.loads(res.output)
    assert data["status"] == status
    assert data["source"] == "kling_developer_api"
    assert data["delay_hours"] == 12
    if status != "ok":
        assert data["packages"] is None
    assert "example-unprintable" not in res.output and "https://" not in res.output
    return data


def test_unconfigured(usage, monkeypatch):
    settings, calls = usage
    monkeypatch.setattr(settings, "kling_key", None)
    monkeypatch.setattr(time, "time_ns", lambda: 1790000000000000000)
    data = invoke(status="not_configured")
    assert data["configured"] is False and data["end_time"] == 1790000000000
    assert data["end_time"] - data["start_time"] == 30 * 86_400_000
    assert not calls and not settings.home.exists()


def test_query_window_and_fields(usage, monkeypatch):
    settings, calls = usage
    sample = dict(
        total_quantity=200, remaining_quantity=118.5, status="online",
        resource_pack_type="decreasing_total", resource_pack_tier="professional",
        purchase_time=400, effective_time=500, invalid_time=600,
    )
    package = {
        **sample, "resource_pack_name": "example-unprintable",
        "resource_pack_id": "example-unprintable",
        "resource_pack_applicable_models": "适用于Kling 4.0及Kling 4.0 Flash模型 https://example-unprintable",
    }

    def fake(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return {"code": 0, "request_id": "example-unprintable", "data": {
            "code": 0, "resource_pack_subscribe_infos": [
                package, {**sample, "remaining_quantity": 0, "status": "runOut"}
            ]}}

    monkeypatch.setattr(kling, "http_json", fake)
    data = invoke("--start-ms", "400", "--end-ms", "600")
    assert data["configured"] is True
    assert data["packages"] == [
        {**sample, "applicable_models": ["Kling 4.0", "Kling 4.0 Flash"]},
        {**sample, "remaining_quantity": 0, "status": "runOut", "applicable_models": []},
    ]
    assert calls == [("GET", "https://api-beijing.klingai.com/account/costs?start_time=400&end_time=600", {
        "headers": {"Authorization": "Bearer example-unprintable", "Content-Type": "application/json"},
        "timeout": 15,
    })]
    assert not settings.home.exists()


@pytest.mark.parametrize("endpoint", [
    "http://api-beijing.klingai.com", "https://api-beijing.klingai.com.example.org",
    "https://api-beijing.klingai.com@localhost", "https://api-beijing.klingai.com/custom",
])
def test_reject_other_hosts(usage, monkeypatch, endpoint):
    settings, calls = usage
    monkeypatch.setattr(settings, "kling_base", endpoint)
    invoke(status="invalid_endpoint")
    assert not calls


def test_empty_is_not_zero(usage, monkeypatch):
    settings, _ = usage
    monkeypatch.setattr(settings, "kling_base", "https://api-singapore.klingai.com/")
    monkeypatch.setattr(kling, "http_json", lambda *a, **kw: {
        "code": "0", "data": {"resource_pack_subscribe_infos": []}})
    assert invoke()["packages"] == []


@pytest.mark.parametrize("reply,status", [
    ({"code": 1001, "message": "example-unprintable"}, "auth_failed"),
    ({"code": 0, "data": {"code": "1002", "msg": "example-unprintable"}}, "auth_failed"),
    ({"code": 0, "data": {}}, "invalid_response"),
    ({"code": 0, "data": {"resource_pack_subscribe_infos": [{"remaining_quantity": None}]}},
     "invalid_response"),
    ({"code": 0, "data": {"resource_pack_subscribe_infos": [
        {"remaining_quantity": 0}, {"remaining_quantity": True}]}}, "invalid_response"),
    ({"code": 0, "data": {"resource_pack_subscribe_infos": [{"remaining_quantity": float("nan")}]}},
     "invalid_response"),
    (ProviderError("example-unprintable", kind="auth"), "auth_failed"),
    (ProviderError("example-unprintable", kind="network"), "request_failed"),
    (IncompleteRead(b"example-unprintable"), "request_failed"),
])
def test_failure_is_redacted_and_unknown(usage, monkeypatch, reply, status):
    def fake(*a, **kw):
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(kling, "http_json", fake)
    assert invoke(status=status)["configured"]


@pytest.mark.parametrize("args", [
    ["--start-ms", "50"], ["--end-ms", "50"], ["--start-ms", "-1", "--end-ms", "0"],
    ["--start-ms", "8", "--end-ms", "8"], ["--start-ms", "20", "--end-ms", "10"],
])
def test_invalid_window(usage, args):
    assert CliRunner().invoke(main, ["kling", "usage", *args]).exit_code == 2
    assert not usage[1]
