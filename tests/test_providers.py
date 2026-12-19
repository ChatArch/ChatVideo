import base64
import hashlib
import hmac
import json

import pytest

from chatvideo.config import Settings
from chatvideo.models import all_specs
from chatvideo.providers import ark as ark_mod
from chatvideo.providers import kling as kling_mod
from chatvideo.providers.base import InputFile, JobContext


def spec(channel):
    return next(item for item in all_specs() if item.channel_id == channel)


def test_seedance_price_matches_official_examples():
    # Official 5 s, 16:9 examples: 2.6 720p ¥7.56, 2.0 1080p ¥12.39
    assert spec("ark:doubao-seedance-2-6-261215").estimate("t2v", {"resolution": "720p", "duration": 5}) == pytest.approx(7.56, abs=0.01)
    assert spec("ark:doubao-seedance-2-0-260128").estimate("t2v", {"resolution": "1080p", "duration": 5}) == pytest.approx(12.39, abs=0.01)


def test_channel_ids_are_unique():
    ids = [item.channel_id for item in all_specs()]
    assert len(ids) == len(set(ids))


def test_kling_jwt_is_hs256_with_documented_claims():
    token = kling_mod.kling_jwt("ak", "sk", ttl=1800, now=1_000_000)
    header, payload, sig = token.split(".")
    pad = lambda s: s + "=" * (-len(s) % 4)
    assert json.loads(base64.urlsafe_b64decode(pad(header))) == {"alg": "HS256", "typ": "JWT"}
    assert json.loads(base64.urlsafe_b64decode(pad(payload))) == {"iss": "ak", "exp": 1_001_800, "nbf": 999_995}
    expected = base64.urlsafe_b64encode(hmac.new(b"sk", f"{header}.{payload}".encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    assert sig == expected


def _ctx(tmp_path, capability, roles=()):
    inputs = []
    for role in roles:
        path = tmp_path / f"{role}.png"
        path.write_bytes(b"\x89PNG fake")
        inputs.append(InputFile(asset_id=f"ast_{role}", role=role, path=path, mime="image/png"))
    return JobContext(job_id="job_1", capability=capability, model="doubao-seedance-2-6-261215", params={"prompt": "a cat", "resolution": "720p", "duration": 5, "ratio": "16:9"}, inputs=inputs)


def test_ark_first_last_frame_request(tmp_path, monkeypatch):
    calls = []

    def fake(method, url, **kw):
        calls.append((method, url, kw))
        return {"id": "cgt-1"} if method == "POST" else {"status": "succeeded", "content": {"video_url": "https://x/v.mp4"}}

    monkeypatch.setattr(ark_mod, "http_json", fake)
    provider = ark_mod.ArkProvider(Settings.from_env(home=tmp_path, ark_key="k"))
    ctx = _ctx(tmp_path, "flf2v", ("first_frame", "last_frame"))
    result = provider.submit(ctx)
    assert result.status == "running" and result.upstream_id == "cgt-1"
    body = calls[0][2]["body"]
    assert calls[0][1].endswith("/contents/generations/tasks")
    assert [c.get("role") for c in body["content"]] == [None, "first_frame", "last_frame"]
    assert body["ratio"] == "adaptive" and body["watermark"] is False
    assert body["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    ctx.upstream_id = "cgt-1"
    done = provider.poll(ctx)
    assert done.status == "succeeded" and done.outputs[0].url == "https://x/v.mp4"


def test_kling_request_shape(tmp_path, monkeypatch):
    calls = []

    def fake(method, url, **kw):
        calls.append((method, url, kw))
        if method == "POST":
            return {"code": 0, "data": {"id": "k1", "status": "submitted"}}
        return {"code": 0, "data": [{"id": "k1", "status": "succeeded", "outputs": [{"type": "video", "url": "https://k/v.mp4"}]}]}

    monkeypatch.setattr(kling_mod, "http_json", fake)
    provider = kling_mod.KlingProvider(Settings.from_env(home=tmp_path, kling_access="apikey", kling_secret=None))
    ctx = _ctx(tmp_path, "i2v", ("first_frame",))
    ctx.model = "kling-4.0"
    assert provider.submit(ctx).upstream_id == "k1"
    method, url, kw = calls[0]
    assert url.endswith("/image-to-video/kling-4.0")
    assert kw["headers"]["Authorization"] == "Bearer apikey"
    assert [c["type"] for c in kw["body"]["contents"]] == ["prompt", "first_frame"]
    ctx.upstream_id = "k1"
    assert provider.poll(ctx).outputs[0].url == "https://k/v.mp4"


def test_numeric_select_snaps_to_nearest_option():
    from chatvideo.catalog import Param

    param = Param("duration", "时长", options=[5, 10], default=5)
    assert param.clean(5.0) == 5
    assert param.clean("6") == 5
    assert param.clean(9) == 10
    assert param.clean("abc") == 5


def test_local_channel_configured_only_for_models_a_worker_lists(tmp_path):
    import json

    from chatvideo.catalog import build_catalog
    from chatvideo.config import Settings

    workers = json.dumps([{"id": "gpu0", "url": "http://127.0.0.1:1", "models": ["wan2.1-t2v-1.3b"]}])
    catalog = build_catalog(Settings.from_env(home=tmp_path, local_workers=workers))
    assert catalog.configured(catalog.get("local:wan2.1-t2v-1.3b"))
    assert not catalog.configured(catalog.get("local:wan2.2-ti2v-5b"))


def test_composed_media_is_browser_playable_420(tmp_path):
    import subprocess

    from chatvideo import media

    clip = media.demo_video(tmp_path / "a.mp4", 1.0, 832, 480)
    srt = media.write_srt([(0.1, 0.9, "字幕")], tmp_path / "a.srt")
    out, _ = media.add_subtitles(media.concat([clip, clip], tmp_path / "joined.mp4", ratio="16:9", transition="fade"), srt, tmp_path / "final.mp4")
    probe = subprocess.run([media.ffmpeg_bin(), "-i", str(out)], capture_output=True, text=True).stderr
    assert "yuv420p" in probe and "1280x720" in probe
