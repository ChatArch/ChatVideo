"""Private per-viewer timelines and bounded previews. No provider or network calls."""
import base64
from concurrent.futures import ThreadPoolExecutor
import io
import threading
import time
from types import SimpleNamespace
import wave

from fastapi import APIRouter, HTTPException
from fastapi.testclient import TestClient
import pytest

from chatvideo import media
from chatvideo.config import Settings
from chatvideo.store import Store
from chatvideo.web.server import MAX_MARKER_BODY, MAX_RECORDING_BODY, create_app


class Login:
    router = APIRouter()

    async def current_user(self, request):
        uid = request.headers.get("user")
        if not uid:
            raise HTTPException(401)
        return SimpleNamespace(user_id=uid, display_name=uid, role=request.headers.get("role", "user"))

    async def csrf_user(self, request):
        user = await self.current_user(request)
        if request.headers.get("X-CSRF-Token") != "test-token":
            raise HTTPException(403)
        return user


ALICE = {"user": "alice", "X-CSRF-Token": "test-token"}
BOB = {**ALICE, "user": "bob"}
ADMIN = {**BOB, "role": "admin"}
ASSET = "/api/assets/video"
MARKS = ASSET + "/markers"
JPEG = ASSET + "/frame.jpg"
DRAWING = [{"color": "#aa00FF", "points": [[0, 1], [0.123, 0.45]]}, {"color": "#00cc99", "points": [[1, 0]]}]


@pytest.fixture
def client(tmp_path):
    settings = Settings(tmp_path, "https://example.invalid", "offline-review")
    app = create_app(settings, auth=Login(), start_runner=False)
    store = app.state.store
    for kind in ("video", "final", "image"):
        store.add_asset(id=kind, owner="alice", kind=kind, path=kind + ".mp4", mime="video/mp4", duration=1.0)
    with TestClient(app) as c:
        yield c
    store.close()


def test_review_login_redirect_and_asset_boundary(client):
    response = client.get("/review/video", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/auth/?next=/review/video"
    assert client.get("/review/video", headers=ALICE).text == client.get("/", headers=ALICE).text
    assert client.get("/review/final", headers=ADMIN).status_code == 200
    assert client.get("/review/absent", headers=ALICE).status_code == 404
    assert client.get("/review/video", headers=BOB).status_code == 403
    assert client.get("/review/image", headers=ALICE).status_code == 400
    assert client.get("/api/assets/image/markers", headers=ALICE).status_code == 400
    for url in (MARKS, JPEG + "?time_ms=0", ASSET, "/files/video"):
        assert client.get(url).status_code == 401
        assert client.get(url, headers=BOB).status_code == 403
    for method, url in (("POST", MARKS), ("PATCH", MARKS + "/unknown"), ("DELETE", MARKS + "/unknown")):
        assert client.request(method, url).status_code == 401
        assert client.request(method, url, headers={"user": "alice"}).status_code == 403
        assert client.request(method, url, headers=BOB).status_code == 403


def test_private_marker_lifecycle_and_cascade(client):
    late = client.post(MARKS, headers=ALICE, json={"time_ms": 1000}).json()
    assert late == {"id": late["id"], "time_ms": 1000, "note": "", "drawing": [], "resolved": False}
    body = {"time_ms": 0, "note": "紙を開ける", "drawing": DRAWING, "resolved": True}
    early = client.post(MARKS, headers=ALICE, json=body).json()
    assert early == {"id": early["id"], **body}
    response = client.get(MARKS, headers=ALICE)
    assert "no-store" in response.headers["cache-control"] and response.json() == {"markers": [early, late]}
    assert client.get(MARKS, headers=ADMIN).json() == {"markers": []}
    admin_mark = client.post(MARKS, headers=ADMIN, json={"time_ms": 66}).json()
    assert client.get(MARKS, headers=ADMIN).json() == {"markers": [admin_mark]}
    path = MARKS + "/" + early["id"]
    other_path = path.replace("/video/", "/final/")
    for url, auth in [(path, ADMIN), (other_path, ALICE)]:
        assert client.patch(url, headers=auth, json={"note": "x"}).status_code == 404
        assert client.delete(url, headers=auth).status_code == 404
    changes = {"time_ms": 500, "resolved": False, "note": ""}
    updated = client.patch(path, headers=ALICE, json=changes).json()
    assert updated == {**early, **changes}
    assert client.patch(path, headers=ALICE, json={"drawing": []}).json()["drawing"] == []
    assert client.delete(path, headers=ALICE).json() == {"ok": True}
    assert client.get(MARKS, headers=ALICE).json() == {"markers": [late]}
    # Another connection can recover both reviewers' private timelines.
    reopened = Store(client.app.state.settings.db_path)
    try:
        assert reopened.list_markers("video", "alice") == [late]
        assert reopened.list_markers("video", "bob") == [admin_mark]
        assert client.delete(ASSET, headers=ALICE).status_code == 200
        assert reopened.list_markers("video", "alice") == reopened.list_markers("video", "bob") == []
    finally:
        reopened.close()


@pytest.mark.parametrize("invalid", [
    {"time_ms": True}, {"time_ms": -1}, {"time_ms": 1001}, {"time_ms": 0.25}, {"note": 1},
    {"note": "x" * 4001}, {"resolved": 1}, {"reviewer": "bob"}, {"asset_id": "final"},
    {"drawing": {}}, {"drawing": [None]}, {"drawing": DRAWING * 33},
    {"drawing": [{"color": "red", "points": [[0, 1]]}]},
    {"drawing": [{"color": "#ff0000", "points": []}]},
    {"drawing": [{"color": "#ff0000", "points": [[0, 1]] * 4097}]},
    {"drawing": [{"color": "#ff0000", "points": [[0, 1.1]]}]},
    {"drawing": [{"color": "#ff0000", "points": [[0, False]]}]},
    {"drawing": [{"color": "#ff0000", "points": [[0, 1, 0]]}]},
])
def test_bounded_marker_validation(client, invalid):
    assert client.post(MARKS, headers=ALICE, json={"time_ms": 100, **invalid}).status_code == 400
    assert client.get(MARKS, headers=ALICE).json()["markers"] == []


def test_bad_json_and_large_payload(client):
    headers = {**ALICE, "content-type": "application/json"}
    assert client.post(MARKS, headers=ALICE, content=b"no").status_code == 415
    for raw in (b"[]", b"{", b'{"note":"missing time"}', b'{"time_ms":0,"drawing":[{"color":"#001122","points":[[NaN,0]]}]}'):
        assert client.post(MARKS, headers=headers, content=raw).status_code == 400
    chunks = iter([b" " * MAX_MARKER_BODY, b" "])
    assert client.post(MARKS, headers=headers, content=chunks).status_code == 413


def test_timeline_quota_allows_edits_and_is_private(client):
    store = client.app.state.store
    with store.tx() as conn:
        conn.executemany("INSERT INTO review_markers (id, asset_id, reviewer, time_ms, created_at) "
                         "VALUES (?, 'video', 'alice', 1, 0)", [(f"marker-{i}",) for i in range(500)])
    assert client.post(MARKS, headers=ALICE, json={"time_ms": 0}).status_code == 409
    assert client.patch(MARKS + "/marker-1", headers=ALICE, json={"note": "changed"}).status_code == 200
    assert client.post(MARKS, headers=ADMIN, json={"time_ms": 0}).status_code == 200
    assert client.delete(MARKS + "/marker-1", headers=ALICE).status_code == 200
    assert client.post(MARKS, headers=ALICE, json={"time_ms": 0}).status_code == 200


def _wav(samples=4800, *, rate=48000, channels=1, width=2):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((channels, width, rate, 0, "NONE", ""))
        audio.writeframes(bytes(samples * channels * width))
    return buffer.getvalue()


def _encoded(wav):
    return base64.b64encode(wav).decode("ascii")


def test_marker_recording_lifecycle_and_isolation(client):
    wav = _wav()
    initial = {"time_ms": 135, "note": "改这里", "drawing": DRAWING, "resolved": True}
    response = client.post(MARKS + "?recording=1", headers=ALICE, json={**initial, "recording": _encoded(wav)})
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    mark = response.json()
    assert mark == {**initial, "id": mark["id"], "recording": {"duration_ms": 100, "bytes": len(wav)}}
    path = MARKS + "/" + mark["id"]
    url = path + "/recording.wav"
    assert client.get(MARKS, headers=ALICE).json() == {"markers": [mark]}
    assert client.get(MARKS, headers=ADMIN).json() == {"markers": []}
    assert client.get(url).status_code == 401
    assert client.get(url, headers=BOB).status_code == 403
    assert client.get(url, headers=ADMIN).status_code == 404
    assert client.get(url.replace("/video/", "/final/"), headers=ALICE).status_code == 404
    assert client.get(url.replace("/video/", "/image/"), headers=ALICE).status_code == 400
    assert client.patch(path, headers=ADMIN, json={"recording": None}).status_code == 404
    assert client.patch(path, headers={"user": "alice"}, json={"recording": None}).status_code == 403
    assert client.patch(path, headers=ALICE, json={"note": "保留"}).json() == {**mark, "note": "保留"}
    hear = client.get(url, headers=ALICE)
    assert hear.content == wav and hear.headers["content-type"] == "audio/wav"
    assert hear.headers["cache-control"] == "private, no-store" and hear.headers["vary"] == "Cookie"
    assert mark["id"] + ".wav" in hear.headers["content-disposition"]
    replacement = _wav(12000)
    changed = client.patch(path + "?recording=1", headers=ALICE, json={"recording": _encoded(replacement)}).json()
    assert changed == {**mark, "note": "保留", "recording": {"duration_ms": 250, "bytes": len(replacement)}}
    assert client.get(url, headers=ALICE).content == replacement
    cleared = client.patch(path, headers=ALICE, json={"recording": None}).json()
    assert cleared == {**initial, "id": mark["id"], "note": "保留"}
    assert client.get(url, headers=ALICE).status_code == 404


def test_add_recording_to_legacy_marker_and_cascade(client):
    store = client.app.state.store
    old = client.post(MARKS, headers=ALICE, json={"time_ms": 33, "note": "原意见"}).json()
    with store.tx() as conn:  # Simulate the existing schema on first startup after upgrade.
        conn.execute("DROP TABLE review_recordings")
    reopened = Store(store.path)
    try:
        assert reopened.list_markers("video", "alice") == [old]
        path = MARKS + "/" + old["id"]
        audio = {"recording": _encoded(_wav())}
        assert client.patch(path + "?recording=1", headers=ALICE, json=audio).status_code == 200
        assert reopened.get_recording("video", "alice", old["id"]) == _wav()
        assert reopened.list_markers("video", "alice")[0]["note"] == old["note"]
        assert client.delete(path, headers=ALICE).status_code == 200
        with reopened.tx() as conn:
            assert conn.execute("SELECT count(*) FROM review_recordings").fetchone()[0] == 0
        for headers in (ALICE, ADMIN):
            assert client.post(MARKS + "?recording=1", headers=headers, json={**audio, "time_ms": 2}).status_code == 200
        assert client.delete(ASSET, headers=ALICE).status_code == 200
        with reopened.tx() as conn:
            assert conn.execute("SELECT count(*) FROM review_recordings").fetchone()[0] == 0
    finally:
        reopened.close()


def test_recording_player_ranges_require_same_reviewer(client):
    wav = _wav()
    mark = client.post(MARKS + "?recording=1", headers=ALICE, json={"time_ms": 1, "recording": _encoded(wav)}).json()
    url = MARKS + "/" + mark["id"] + "/recording.wav"
    for request_range, start, end in [("0-1", 0, 2), ("38-", 38, len(wav)), ("-16", len(wav) - 16, len(wav))]:
        response = client.get(url, headers={**ALICE, "Range": "bytes=" + request_range})
        assert response.status_code == 206 and response.content == wav[start:end]
        assert response.headers["content-range"] == f"bytes {start}-{end-1}/{len(wav)}"
        assert "no-store" in response.headers["cache-control"]
    assert client.get(url, headers={**ALICE, "Range": f"bytes={len(wav)}-"}).status_code == 416
    assert client.get(url, headers={**ADMIN, "Range": "bytes=0-1"}).status_code == 404


def test_invalid_recording_never_overwrites_existing_marker(client):
    wav = _wav()
    old = client.post(MARKS + "?recording=1", headers=ALICE, json={"time_ms": 2, "recording": _encoded(wav)}).json()
    path = MARKS + "/" + old["id"]
    invalid = [True, {}, 2, "", "data:audio/wav;base64," + _encoded(wav), "中文", _encoded(wav) + "\n",
               _encoded(_wav(0)), _encoded(_wav(rate=44100)), _encoded(_wav(channels=2)), _encoded(_wav(width=1)),
               _encoded(wav[1:]), _encoded(wav[:-2]), _encoded(wav + b"00"), _encoded(wav[:36] + b"LIST" + wav[40:])]
    for recording in invalid:
        response = client.patch(path + "?recording=1", headers=ALICE, json={"note": "changed", "recording": recording})
        assert response.status_code == 400
    assert client.get(path + "/recording.wav", headers=ALICE).content == wav
    assert client.get(MARKS, headers=ALICE).json() == {"markers": [old]}


def test_recording_duration_and_separate_body_budgets(client):
    url = MARKS + "?recording=1"
    headers = {**ALICE, "content-type": "application/json"}
    padded = b" " * MAX_MARKER_BODY + b'{"time_ms":1,"recording":null}'
    assert client.post(url, headers=headers, content=padded).status_code == 413
    assert client.post(url, headers=headers, content=b" " * (MAX_RECORDING_BODY + 1)).status_code == 413
    over = {"time_ms": 0, "recording": _encoded(_wav(60 * 48000 + 1))}
    assert client.post(url, headers=ALICE, json=over).status_code == 413
    full = {"time_ms": 0, "recording": _encoded(_wav(60 * 48000))}
    assert client.post(MARKS, headers=ALICE, json=full).status_code == 413
    assert client.get(MARKS, headers=ALICE).json()["markers"] == []
    response = client.post(url, headers=ALICE, json=full)
    assert response.json()["recording"] == {"duration_ms": 60000, "bytes": 5760044}


def test_recording_quota_by_reviewer_and_asset_is_atomic(client, monkeypatch):
    wav = _wav()
    monkeypatch.setattr("chatvideo.store.MAX_TIMELINE_AUDIO", len(wav))
    url = MARKS + "?recording=1"
    body = {"time_ms": 500, "recording": _encoded(wav)}
    mark = client.post(url, headers=ALICE, json=body).json()
    path = MARKS + "/" + mark["id"] + "?recording=1"
    assert client.patch(path, headers=ALICE, json=body).json() == mark
    assert client.post(url, headers=ALICE, json=body).status_code == 409
    over = {"time_ms": 42, "note": "changed", "recording": _encoded(_wav(4801))}
    assert client.patch(path, headers=ALICE, json=over).status_code == 409
    assert client.get(MARKS, headers=ALICE).json()["markers"] == [mark]
    assert client.app.state.store.get_recording("video", "alice", mark["id"]) == wav
    assert client.post(url, headers=ADMIN, json=body).status_code == 200
    assert client.post(url.replace("/video/", "/final/"), headers=ALICE, json=body).status_code == 200
    assert client.patch(path, headers=ALICE, json={"recording": None}).status_code == 200
    assert client.post(url, headers=ALICE, json=body).status_code == 200


def test_preview_uses_real_video_with_cache_and_no_extra_assets(client, monkeypatch):
    path = client.app.state.settings.data_dir / "video.mp4"
    media.run(["-f", "lavfi", "-i", "testsrc2=size=160x90:rate=25:duration=1", "-threads", "1",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], timeout=8)
    assert client.get(ASSET, headers=ALICE).json()["fps"] == pytest.approx(25)
    response = client.get("/files/video", headers={**ALICE, "Range": "bytes=0-31"})
    assert response.status_code == 206 and response.content == path.read_bytes()[:32]
    assert "private" in response.headers["cache-control"]
    url = JPEG + "?time_ms=200&width=160"
    result = client.get(url, headers=ALICE)
    assert result.status_code == 200 and result.headers["content-type"] == "image/jpeg"
    assert result.content.startswith(b"\xff\xd8") and "private" in result.headers["cache-control"]
    last = client.get(JPEG + "?time_ms=1000&width=160", headers=ALICE)
    assert last.status_code == 200 and last.content != result.content
    assert last.content == client.get(JPEG + "?time_ms=960&width=160", headers=ALICE).content
    assert len(client.app.state.store.list_assets("alice")) == 3
    monkeypatch.setattr(media, "review_frame", lambda *args: pytest.fail("decoded a cached or forbidden frame"))
    assert client.get(url, headers=ALICE).content == result.content
    assert client.get(url, headers=BOB).status_code == 403
    for query in ("", "?time_ms=-1", "?time_ms=1001", "?time_ms=0&width=1", "?time_ms=0&width=641"):
        assert client.get(JPEG + query, headers=ALICE).status_code in {400, 422}


def test_preview_failures_are_private_and_concurrency_is_bounded(client, monkeypatch):
    path = client.app.state.settings.data_dir / "video.mp4"
    assert client.get(JPEG + "?time_ms=0", headers=ALICE).status_code == 404
    path.write_bytes(b"unreadable")
    failed = client.get(JPEG + "?time_ms=0", headers=ALICE)
    assert failed.status_code == 422 and str(path) not in failed.text
    active = peak = 0
    lock = threading.Lock()

    def slow_frame(*args):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(active, peak)
        time.sleep(.03)
        with lock:
            active -= 1
        return b"jpeg"

    monkeypatch.setattr(media, "review_frame", slow_frame)
    with ThreadPoolExecutor(max_workers=5) as pool:
        calls = [pool.submit(client.get, JPEG + f"?time_ms={i}", headers=ALICE) for i in range(5)]
        assert all(f.result().status_code == 200 for f in calls)
    assert 1 <= peak <= 2
