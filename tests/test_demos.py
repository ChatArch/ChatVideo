"""Tests for the side-by-side model comparison demo showcase (#/demos and /api/demos)."""

from __future__ import annotations

import json
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException
from fastapi.testclient import TestClient

from chatvideo.config import Settings
from chatvideo.demos import resolve_demo_media
from chatvideo.web.server import create_app


class Login:
    router = APIRouter()

    async def current_user(self, request):
        uid = request.headers.get("user")
        if not uid:
            raise HTTPException(401)
        return SimpleNamespace(user_id=uid, display_name=uid, role=request.headers.get("role", "user"))

    async def csrf_user(self, request):
        return await self.current_user(request)


USER = {"user": "alice"}


def _client(tmp_path, demo_dir=None):
    settings = Settings(tmp_path, "https://example.invalid", "offline-demos", demo_dir=demo_dir)
    app = create_app(settings, auth=Login(), start_runner=False)
    return app


def test_demos_empty_when_manifest_missing(tmp_path):
    app = _client(tmp_path)
    with TestClient(app) as client:
        # Deep link redirects when signed out
        redir = client.get("/demos/fight-s12", follow_redirects=False)
        assert redir.status_code == 303 and redir.headers["location"] == "/auth/?next=/demos/fight-s12"

        # Signed in gets SPA shell and empty showcase JSON
        assert client.get("/demos", headers=USER).status_code == 200
        res = client.get("/api/demos", headers=USER)
        assert res.status_code == 200
        assert res.headers["cache-control"] == "private, no-store"
        assert res.json()["configured"] is False
        assert res.json()["cases"] == []
    app.state.store.close()


def test_demos_manifest_and_safe_media_serving(tmp_path):
    demo_dir = tmp_path / "showcase"
    (demo_dir / "media").mkdir(parents=True)
    (demo_dir / "media" / "input.png").write_bytes(b"\x89PNG_INPUT")
    (demo_dir / "media" / "h3.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42H3")
    (demo_dir / "secret.txt").write_text("do-not-expose", encoding="utf-8")

    manifest = {
        "title": "Railgun 多模型对比",
        "summary": "同分镜对比",
        "hardware": "RTX 3090 24GB",
        "updated_at": "2026-12-24",
        "cases": [
            {
                "id": "fight-s12",
                "title": "吵死啦",
                "episode": "v19-fight",
                "dialogue": "うるさーいっ！ / わっ！？",
                "prompt": "test prompt",
                "input_image": "media/input.png",
                "clips": [
                    {
                        "id": "minimax_h3_turbo",
                        "model": "local:minimax-h3-turbo",
                        "label": "MiniMax-H3 Turbo",
                        "badge": "开源首选",
                        "tier": "recommended",
                        "license": "MiniMax H3 Community",
                        "has_audio": True,
                        "audio_desc": "32kHz 立体声",
                        "resolution": "960×640",
                        "fps": 24,
                        "duration_s": 3.04,
                        "elapsed_s": 86.1,
                        "peak_vram_gib": 23.46,
                        "score": 8.4,
                        "verdict": "音画俱佳",
                        "pros": ["发夹锁定"],
                        "cons": ["动作略克制"],
                        "video": "media/h3.mp4",
                    }
                ],
            }
        ],
    }
    (demo_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    app = _client(tmp_path, demo_dir=demo_dir)
    with TestClient(app) as client:
        assert client.get("/api/demos").status_code == 401
        res = client.get("/api/demos", headers=USER)
        assert res.status_code == 200
        data = res.json()
        assert data["configured"] is True
        assert data["title"] == "Railgun 多模型对比"
        case = data["cases"][0]
        assert case["input_image_url"] == "/api/demos/fight-s12/media/media/input.png"
        assert "_input_rel" not in case
        clip = case["clips"][0]
        assert clip["video_url"] == "/api/demos/fight-s12/media/media/h3.mp4"
        assert "_video_rel" not in clip

        # Authorized media reads succeed
        img = client.get(case["input_image_url"], headers=USER)
        assert img.status_code == 200 and img.content == b"\x89PNG_INPUT"
        vid = client.get(clip["video_url"], headers=USER)
        assert vid.status_code == 200 and vid.content == b"\x00\x00\x00\x18ftypmp42H3"
        assert vid.headers["content-type"].startswith("video/mp4")

        # Unauthenticated, unlisted, or traversal paths are strictly blocked
        assert client.get(clip["video_url"]).status_code == 401
        assert client.get("/api/demos/fight-s12/media/secret.txt", headers=USER).status_code == 404
        assert client.get("/api/demos/fight-s12/media/..%2Fsecret.txt", headers=USER).status_code == 404
        assert resolve_demo_media(demo_dir, "fight-s12", "../secret.txt") is None
        assert resolve_demo_media(demo_dir, "fight-s12", "/etc/passwd") is None
    app.state.store.close()
