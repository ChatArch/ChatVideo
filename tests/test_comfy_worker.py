"""Unit & API tests for the ComfyUI local GPU worker bridge and registered open-weight channels."""

from __future__ import annotations

import base64
import json
import time

from fastapi.testclient import TestClient
import pytest

from chatvideo.catalog import build_catalog
from chatvideo.config import Settings
from chatvideo.worker.app import create_worker_app
from chatvideo.worker.comfy import COMFY_MODELS, ComfyEngine, build_comfy_graph


def test_build_comfy_graphs_for_all_models():
    for key, spec in COMFY_MODELS.items():
        cap = "flf2v" if "flf2v" in spec.capabilities else ("i2v" if "i2v" in spec.capabilities else "t2v")
        first = "first.png" if cap in ("i2v", "flf2v") else None
        last = "last.png" if cap == "flf2v" else None
        graph = build_comfy_graph(key, cap, "anime hallway shout", {"duration": 4, "resolution": "480p", "ratio": "16:9", "seed": "42"}, first_image=first, last_image=last)
        save_nodes = [n for n in graph.values() if n["class_type"] == "SaveVideo"]
        assert len(save_nodes) == 1
        assert save_nodes[0]["inputs"]["format"] == "mp4"
        assert save_nodes[0]["inputs"]["format.codec"] == "h264"

    # MiniMax-H3 Turbo wires turbo LoRA, audio VAE, and optional last_frame
    h3_turbo = build_comfy_graph("minimax-h3-turbo", "flf2v", "hi", {"duration": 3, "seed": "7"}, first_image="a.png", last_image="b.png")
    assert h3_turbo["6"]["class_type"] == "LoraLoaderModelOnly"
    assert h3_turbo["7"]["inputs"]["length"] == 73
    assert "first_frame" in h3_turbo["7"]["inputs"] and "last_frame" in h3_turbo["7"]["inputs"]
    assert h3_turbo["14"]["class_type"] == "VAEDecodeAudio"

    # MiniMax-H3 Std (20-step) has no turbo LoRA and aligns 4s to 107 frames (17k+5)
    h3_std = build_comfy_graph("minimax-h3-fl2va", "i2v", "hi", {"duration": 4}, first_image="a.png")
    assert "6" not in h3_std
    assert h3_std["7"]["inputs"]["length"] == 107

    # Wan 2.2 A14B 4-step FLF2V uses WanFirstLastFrameToVideo and LightX2V LoRAs
    wan_flf = build_comfy_graph("wan2.2-i2v-a14b-4step", "flf2v", "run", {"duration": 3}, first_image="a.png", last_image="b.png")
    assert wan_flf["10"]["class_type"] == "WanFirstLastFrameToVideo"
    assert wan_flf["5"]["class_type"] == "LoraLoaderModelOnly"
    assert wan_flf["13"]["inputs"]["cfg"] == 1.0

    # LTX-2.3 uses flat dotted DynamicCombo keys for ResizeImageMaskNode and 8k+1 frame grid
    ltx = build_comfy_graph("ltx-2.3-22b", "i2v", "run", {"duration": 4}, first_image="a.png")
    assert ltx["7"]["inputs"]["resize_type"] == "scale dimensions"
    assert "resize_type.width" in ltx["7"]["inputs"]
    assert ltx["12"]["inputs"]["length"] == 97
    assert ltx["33"]["class_type"] == "LTXVAudioVAEDecode"


def test_comfy_worker_app_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATVIDEO_WORKER_DIR", str(tmp_path))
    monkeypatch.setenv("CHATVIDEO_WORKER_TOKEN", "secret-tok")

    calls: list[tuple[str, str]] = []
    fake_mp4 = b"\x00\x00\x00\x18ftypmp42FAKEVIDEO"

    def fake_request(self, method, path, *, json_body=None, raw_body=None, content_type=None, timeout=60.0):
        calls.append((method, path))
        if path == "/system_stats":
            return json.dumps({
                "system": {"comfyui_version": "0.50.0"},
                "devices": [{"name": "NVIDIA GeForce RTX 3090", "vram_total": 24 * 2**30, "vram_free": 22 * 2**30}],
            }).encode()
        if path == "/upload/image":
            return json.dumps({"name": "uploaded_first.png", "subfolder": "", "type": "input"}).encode()
        if path == "/prompt":
            assert json_body["prompt"]["7"]["class_type"] == "MiniMaxH3ImageToVideo"
            return json.dumps({"prompt_id": "pid-123"}).encode()
        if path == "/history/pid-123":
            return json.dumps({
                "pid-123": {
                    "status": {"completed": True, "status_str": "success"},
                    "outputs": {"16": {"videos": [{"filename": "out_00001_.mp4", "subfolder": "chatvideo", "type": "output"}]}},
                }
            }).encode()
        if path.startswith("/view?"):
            return fake_mp4
        if path in ("/free", "/interrupt"):
            return b"{}"
        raise AssertionError(f"unexpected request {method} {path}")

    monkeypatch.setattr(ComfyEngine, "_request", fake_request)
    app = create_worker_app(["minimax-h3-turbo", "wan2.2-i2v-a14b-4step"], backend="comfy", comfy_url="http://127.0.0.1:8188")
    app.state.engine.poll_interval = 0.01

    auth = {"Authorization": "Bearer secret-tok"}
    with TestClient(app) as client:
        # Auth enforcement
        assert client.get("/v1/info").status_code == 401
        info = client.get("/v1/info", headers=auth)
        assert info.status_code == 200
        body = info.json()
        assert body["backend"] == "comfy"
        assert body["models"]["minimax-h3-turbo"]["has_audio"] is True
        assert body["gpu"]["comfyui_version"] == "0.50.0"

        # Unsupported model or capability rejected cleanly
        assert client.post("/v1/jobs", headers=auth, json={"model": "ltx-2.3-22b", "capability": "i2v"}).status_code == 400
        assert client.post("/v1/jobs", headers=auth, json={"model": "wan2.2-i2v-a14b-4step", "capability": "t2v"}).status_code == 400

        # Submit real I2V job and wait for completion
        img_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nFAKE").decode()
        sub = client.post(
            "/v1/jobs",
            headers=auth,
            json={
                "model": "minimax-h3-turbo",
                "capability": "i2v",
                "prompt": "うるさーいっ！",
                "params": {"duration": 3, "resolution": "544p", "seed": "42"},
                "images": {"first_frame": img_b64},
            },
        )
        assert sub.status_code == 200
        job_id = sub.json()["id"]

        for _ in range(100):
            st = client.get(f"/v1/jobs/{job_id}", headers=auth).json()
            if st["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.02)
        assert st["status"] == "succeeded", st
        assert st["ext"] == ".mp4"
        assert "comfy_prompt_id" not in st

        dl = client.get(f"/v1/jobs/{job_id}/file", headers=auth)
        assert dl.status_code == 200 and dl.content == fake_mp4
        assert ("POST", "/upload/image") in calls
        assert ("POST", "/prompt") in calls


def test_new_open_weight_channels_registered_and_routable(tmp_path):
    workers = json.dumps([{
        "id": "hitk-comfy",
        "url": "http://127.0.0.1:18096",
        "models": ["minimax-h3-turbo", "minimax-h3-fl2va", "wan2.2-i2v-a14b-4step", "ltx-2.3-22b"],
    }])
    catalog = build_catalog(Settings.from_env(home=tmp_path, local_workers=workers))
    for channel_id in (
        "local:minimax-h3-turbo",
        "local:minimax-h3-fl2va",
        "local:wan2.2-i2v-a14b-4step",
        "local:ltx-2.3-22b",
    ):
        spec = catalog.get(channel_id)
        assert spec is not None and spec.integrated is True
        assert catalog.configured(spec) is True


def test_worker_app_rejects_unknown_backend_or_model(tmp_path, monkeypatch):
    monkeypatch.setenv("CHATVIDEO_WORKER_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="Unsupported worker backend"):
        create_worker_app(["minimax-h3-turbo"], backend="unknown")
    with pytest.raises(ValueError, match="supported ComfyUI"):
        create_worker_app(["not-a-model"], backend="comfy")
