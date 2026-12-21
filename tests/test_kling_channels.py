"""Offline contracts for Kling's versioned API and Bailian video synthesis."""

import base64
import io
import json
import urllib.error
import urllib.request

import pytest

from chatvideo.catalog import VIDEO_CAPS, build_catalog
from chatvideo.config import Settings
from chatvideo.models import all_specs
from chatvideo.providers import dashscope, kling
from chatvideo.providers.base import InputFile, JobContext, ProviderError


@pytest.fixture
def settings(tmp_path):
    return Settings(
        home=tmp_path, login_instance="test", origin="http://localhost",
        kling_key="example-official-key", dashscope_key="example-bailian-key",
        dashscope_base="https://my-workspace.cn-beijing.maas.aliyuncs.com/api/v1",
    )


@pytest.fixture
def calls(monkeypatch):
    requests = []

    def fake(method, url, **kwargs):
        requests.append((method, url, kwargs))
        if "maas.aliyuncs.com" in url:
            if method == "POST":
                return {"output": {"task_status": "PENDING", "task_id": "ba1"}}
            return {"output": {"task_status": "SUCCEEDED", "video_url": "https://example.org/result.mp4"},
                    "usage": {"duration": 8}}
        if method == "POST":
            return {"code": 0, "data": {"id": "id/1", "status": "submitted"}}
        return {"code": 0, "data": [
            {"id": "different", "status": "failed"},
            {"id": "id/1", "status": "succeeded", "usage": {"output_duration": "7.00"}, "outputs": [
                {"type": "image", "url": "https://example.org/frame.png"},
                {"type": "video", "url": "https://example.org/result.mp4"},
            ]},
        ]}

    monkeypatch.setattr(kling, "http_json", fake)
    monkeypatch.setattr(dashscope, "http_json", fake)
    return requests


def frame(tmp_path, role, index=1):
    path = tmp_path / f"{role}-{index}.png"
    path.write_bytes(path.name.encode())
    return InputFile(path.stem, role, path, "image/png")


def test_video_catalog_and_bailian_manual_selection(settings):
    settings.demo_channels = True
    settings.kling_key = None
    catalog = build_catalog(settings)
    assert all(set(s.capabilities) <= VIDEO_CAPS for s in all_specs())
    assert catalog.get("demo:demo-video")
    assert catalog.pick("t2v", "auto").family == "万相"
    for spec in catalog.specs:
        if spec.model.startswith("kling/"):
            assert spec.manual_only and spec.capabilities == ("t2v",)
            assert spec not in catalog.usable("t2v")
            assert catalog.pick("t2v", spec.channel_id) is spec


def test_api_key_migration_and_public_config(tmp_path, monkeypatch, calls):
    monkeypatch.setenv("CHATVIDEO_KLING_ACCESS_KEY", "legacy-access")
    monkeypatch.setenv("CHATVIDEO_KLING_SECRET_KEY", "legacy-secret")
    monkeypatch.delenv("CHATVIDEO_KLING_API_KEY", raising=False)
    ctx = JobContext("j", "t2v", "kling-4.5-preview", {"prompt": "小鸟"})
    provider = kling.KlingProvider(Settings.from_env(home=tmp_path))
    assert not provider.configured()
    with pytest.raises(ProviderError, match="CHATVIDEO_KLING_API_KEY"):
        provider.submit(ctx)
    assert not calls

    monkeypatch.setenv("CHATVIDEO_KLING_API_KEY", "example-new-key")
    monkeypatch.setenv("CHATVIDEO_CHATIMG_URL", "https://img.example.org")
    monkeypatch.setenv("CHATVIDEO_CHATVOICE_WEB_URL", "https://voice.example.org")
    conf = Settings.from_env(home=tmp_path)
    assert conf.chatimg_url == "https://img.example.org"
    assert conf.chatvoice_web_url == "https://voice.example.org"
    provider = kling.KlingProvider(conf)
    assert provider.configured()
    provider.submit(ctx)
    assert calls[0][2]["headers"] == {"Authorization": "Bearer example-new-key"}
    public = repr(conf) + json.dumps(build_catalog(conf).view())
    assert all(value not in public for value in ("example-new-key", "legacy-access", "legacy-secret"))


def test_preview_defaults_poll_and_cost(settings, calls):
    catalog = build_catalog(settings)
    spec = catalog.get("kling:kling-4.5-preview")
    ctx = JobContext("job", "t2v", spec.model, {"prompt": "海边日出"})
    provider = catalog.provider(spec)
    ctx.upstream_id = provider.submit(ctx).upstream_id
    assert calls[0] == ("POST", "https://api-beijing.klingai.com/text-to-video/kling-4.5-preview", {
        "headers": {"Authorization": "Bearer example-official-key"},
        "body": {"prompt": "海边日出",
                 "settings": {"resolution": "480p", "duration": 5, "aspect_ratio": "16:9", "prompt_mode": "director"},
                 "options": {"external_task_id": "job", "watermark_info": {"enabled": False}}},
    })
    result = provider.poll(ctx)
    assert calls[1][0] == "GET" and calls[1][1].endswith("/tasks?task_ids=id%2F1")
    assert [out.url for out in result.outputs] == ["https://example.org/result.mp4"]
    params = spec.clean_params(ctx.params)
    assert spec.estimate("t2v", params) == 1.5
    assert spec.actual_cost("t2v", params, result.usage, 1.5) == 2.1
    assert spec.actual_cost("t2v", params, {"output_duration": "nan"}, 1.5) == 1.5
    assert spec.estimate("t2v", {"duration": 45, "resolution": "1080p"}) == 54


def test_preview_first_last_in_order_no_data_prefix(tmp_path, settings, calls):
    first, last = frame(tmp_path, "first_frame"), frame(tmp_path, "last_frame")
    ctx = JobContext("job", "flf2v", "kling-4.5-preview", {
        "prompt": "旋转", "resolution": "1080p", "duration": "45",
        "prompt_mode": "precision", "ratio": "9:16", "audio": False,
    }, [last, first])
    kling.KlingProvider(settings).submit(ctx)
    _, url, request = calls[0]
    assert url.endswith("/image-to-video/kling-4.5-preview")
    body = request["body"]
    assert body["settings"] == {"resolution": "1080p", "duration": 45, "prompt_mode": "precision"}
    assert [c["type"] for c in body["contents"]] == ["prompt", "first_frame", "last_frame"]
    assert base64.b64decode(body["contents"][1]["url"], validate=True) == first.path.read_bytes()


@pytest.mark.parametrize("model,path,count,cost", [
    ("kling-4.0", "kling-4.0", 10, 5),
    ("kling-4.0-flash", "kling-4.0-flash", 10, 3),
    ("kling-3.0", "kling-3.0-omni", 7, 4),
])
def test_reference_video_uses_omni(tmp_path, settings, calls, model, path, count, cost):
    spec = build_catalog(settings).get("kling:" + model)
    inputs = [frame(tmp_path, "reference", i) for i in range(count)]
    ctx = JobContext("job", "ref2v", model, {"prompt": "跟随 @image_1", "audio": True}, inputs)
    provider = kling.KlingProvider(settings)
    provider.submit(ctx)
    assert calls[0][1].endswith("/omni-video/" + path)
    body = calls[0][2]["body"]
    assert body["settings"].get("audio") == ("native" if model == "kling-3.0" else None)
    assert body["settings"]["aspect_ratio"] == "16:9"
    assert [(c["type"], c["id"]) for c in body["contents"][1:]] == [
        ("refer_image", f"image_{index}") for index in range(1, count + 1)
    ]
    assert spec.estimate("ref2v", spec.clean_params(ctx.params)) == cost
    ctx.inputs.append(frame(tmp_path, "reference", count))
    with pytest.raises(ProviderError):
        provider.submit(ctx)
    assert len(calls) == 1


@pytest.mark.parametrize("model,capability,roles,params", [
    ("kling-4.5-preview", "t2v", ["first_frame"], {}),
    ("kling-4.5-preview", "ref2v", ["reference"], {}),
    ("kling-4.0-flash", "flf2v", ["first_frame", "last_frame"], {}),
    ("kling-4.0", "i2v", ["last_frame"], {}),
    ("kling-2.6", "t2v", [], {"audio": True, "resolution": "720p"}),
    ("kling-2.6", "flf2v", ["first_frame", "last_frame"], {"audio": True, "resolution": "1080p"}),
])
def test_reject_invalid_combinations_before_submit(tmp_path, settings, calls, model, capability, roles, params):
    ctx = JobContext("job", capability, model, {"prompt": "小鸟", **params}, [frame(tmp_path, r) for r in roles])
    with pytest.raises(ProviderError) as exc:
        kling.KlingProvider(settings).submit(ctx)
    assert exc.value.kind == "invalid" and not calls


@pytest.mark.parametrize("version,resolution,params,cost", [
    ("v4", "4k", {"mode": "4k"}, 28),
    ("v3", "1080p", {"mode": "pro", "audio": True}, 9.6),
    ("v3-turbo", "720p", {"mode": "std"}, 6.4),
])
def test_bailian_kling_http_contract(tmp_path, settings, calls, version, resolution, params, cost):
    catalog = build_catalog(settings)
    spec = catalog.get(f"dashscope:kling/kling-{version}-video-generation")
    provider = catalog.provider(spec)
    p = spec.clean_params({"prompt": "小鸟", "audio": True, "resolution": resolution, "ratio": "9:16"})
    ctx = JobContext("j", "t2v", spec.model, p)
    ctx.upstream_id = provider.submit(ctx).upstream_id
    assert calls[0] == ("POST", settings.dashscope_base + "/services/aigc/video-generation/video-synthesis", {
        "headers": {"Authorization": "Bearer example-bailian-key", "X-DashScope-Async": "enable"},
        "body": {"model": spec.model, "input": {"prompt": "小鸟"},
                 "parameters": {**params, "duration": 5, "aspect_ratio": "9:16", "watermark": False}},
    })
    result = provider.poll(ctx)
    assert calls[1][1] == settings.dashscope_base + "/tasks/ba1"
    assert spec.actual_cost(ctx.capability, p, result.usage, 0) == cost
    ctx.inputs = [frame(tmp_path, "first_frame")]
    with pytest.raises(ProviderError):
        provider.submit(ctx)
    assert len(calls) == 2


def test_existing_wan_request_keeps_image_input(tmp_path, settings, calls):
    ctx = JobContext("j", "i2v", "wan2.7-i2v", {"prompt": "小鸟"}, [frame(tmp_path, "first_frame")])
    dashscope.DashScopeProvider(settings).submit(ctx)
    body = calls[0][2]["body"]
    assert body["input"]["media"][0]["url"].startswith("data:image/png;base64,")
    assert body["parameters"]["resolution"] == "720P"


def test_task_mismatch_never_returns_someone_elses_video(settings, calls):
    ctx = JobContext("j", "t2v", "kling-4.5-preview", {}, upstream_id="different-job")
    with pytest.raises(ProviderError, match="未返回指定任务"):
        kling.KlingProvider(settings).poll(ctx)


def test_http_error_body_is_not_logged(settings, monkeypatch):
    def unauthorized(request, **kwargs):
        body = io.BytesIO(request.get_header("Authorization").encode())
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, body)

    monkeypatch.setattr(urllib.request, "urlopen", unauthorized)
    ctx = JobContext("j", "t2v", "kling-4.5-preview", {"prompt": "小鸟"})
    with pytest.raises(ProviderError) as exc:
        kling.KlingProvider(settings).submit(ctx)
    assert exc.value.kind == "auth" and settings.kling_key not in str(exc.value)


@pytest.mark.parametrize("model,duration,extras", [
    ("kling-4.0", 30, {}),
    ("kling-4.0-flash", 20, {}),
    ("kling-3.0", 15, {"audio": "native"}),
    ("kling-3.0-turbo", 15, {}),
    ("kling-2.6", 10, {"audio": "off"}),
    ("kling-2.5-turbo", 10, {}),
])
def test_versioned_text_requests_send_only_supported_settings(settings, calls, model, duration, extras):
    ctx = JobContext("job", "t2v", model, {"prompt": "航拍", "duration": duration, "audio": model == "kling-3.0"})
    kling.KlingProvider(settings).submit(ctx)
    _, url, request = calls[0]
    assert url.endswith("/text-to-video/" + model)
    assert request["body"]["prompt"] == "航拍"
    assert request["body"]["settings"] == {"resolution": "720p", "aspect_ratio": "16:9", "duration": duration, **extras}


@pytest.mark.parametrize("code,kind", [(1001, "auth"), (1102, "quota"), (1103, "entitlement"), (1201, "invalid")])
def test_kling_error_reply_hides_private_fields(settings, monkeypatch, code, kind):
    monkeypatch.setattr(kling, "http_json", lambda *a, **kw: {"code": code, "message": settings.kling_key})
    ctx = JobContext("job", "t2v", "kling-4.5-preview", {"prompt": "航拍"})
    with pytest.raises(ProviderError) as exc:
        kling.KlingProvider(settings).submit(ctx)
    assert exc.value.kind == kind
    assert settings.kling_key not in str(exc.value)
