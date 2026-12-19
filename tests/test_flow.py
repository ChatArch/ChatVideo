"""End to end through the web API with the free demo channels and a stand-in login."""

import time

import pytest
from fastapi import APIRouter, HTTPException, Request
from fastapi.testclient import TestClient

from chatvideo.config import Settings
from chatvideo.web.server import create_app


class Principal:
    def __init__(self, user_id, role):
        self.user_id, self.display_name, self.role = user_id, user_id, role


class FakeAuth:
    def __init__(self):
        self.router = APIRouter()

    async def current_user(self, request: Request):
        user = request.headers.get("x-test-user")
        if not user:
            raise HTTPException(401)
        return Principal(user, request.headers.get("x-test-role", "user"))

    csrf_user = current_user


@pytest.fixture()
def client(tmp_path):
    settings = Settings.from_env(home=tmp_path, demo_channels=True, ark_key=None, kling_access=None, dashscope_key=None, minimax_key=None, local_workers=None, chatvoice_key=None)
    app = create_app(settings, auth=FakeAuth())
    with TestClient(app) as c:
        c.headers.update({"x-test-user": "alice", "x-test-role": "owner"})
        yield c


def wait(client, job_id, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.3)
    raise AssertionError("job did not finish")


def test_requires_login(client):
    assert client.get("/api/me", headers={"x-test-user": ""}).status_code == 401


def test_image_then_video_then_storyboard_and_compose(client):
    job = client.post("/api/jobs", json={"capability": "t2i", "channel": "demo:demo-image", "params": {"prompt": "sunrise", "n": 2}}).json()["jobs"][0]
    job = wait(client, job["id"])
    assert job["status"] == "succeeded", job
    images = job["output_assets"]
    assert len(images) == 2 and images[0]["kind"] == "image"
    assert client.get(images[0]["url"]).status_code == 200

    clip = client.post("/api/jobs", json={"capability": "flf2v", "channels": ["auto"], "params": {"prompt": "dawn", "duration": 3}, "inputs": [{"asset_id": images[0]["id"], "role": "first_frame"}, {"asset_id": images[1]["id"], "role": "last_frame"}]}).json()["jobs"][0]
    clip = wait(client, clip["id"])
    assert clip["status"] == "succeeded", clip
    video = clip["output_assets"][0]
    assert video["kind"] == "video" and video["duration"] >= 2.5
    detail = client.get(f"/api/assets/{video['id']}").json()
    assert {a["id"] for a in detail["inputs_assets"]} == {images[0]["id"], images[1]["id"]}

    project = client.post("/api/projects", json={"name": "demo", "ratio": "16:9", "shots": ["one", "two", "three"]}).json()
    shots = client.get(f"/api/projects/{project['id']}").json()["shots"]
    client.patch(f"/api/shots/{shots[0]['id']}", json={"first_asset": images[0]["id"], "narration": "第一镜", "duration": 3})
    client.patch(f"/api/shots/{shots[1]['id']}", json={"first_asset": images[1]["id"], "duration": 3})
    client.patch(f"/api/shots/{shots[2]['id']}", json={"narration": "最后", "duration": 3})
    jobs = client.post(f"/api/projects/{project['id']}/generate", json={"channel": "demo:demo-video"}).json()["jobs"]
    assert [j["capability"] for j in jobs] == ["flf2v", "i2v", "t2v"]
    for j in jobs:
        assert wait(client, j["id"])["status"] == "succeeded"
    detail = client.get(f"/api/projects/{project['id']}").json()
    assert all(s["clip"] for s in detail["shots"])

    compose = client.post(f"/api/projects/{project['id']}/compose", json={"transition": "fade", "subtitles": True, "narration": True}).json()
    compose = wait(client, compose["id"])
    assert compose["status"] == "succeeded", compose
    final = compose["output_assets"][0]
    assert final["kind"] == "final" and final["duration"] > 7


def test_chain_mode_uses_last_frame(client):
    project = client.post("/api/projects", json={"name": "chain", "shots": ["a", "b"]}).json()
    jobs = client.post(f"/api/projects/{project['id']}/generate", json={"channel": "demo:demo-video", "mode": "chain"}).json()["jobs"]
    assert len(jobs) == 1
    wait(client, jobs[0]["id"])
    deadline = time.time() + 60
    while time.time() < deadline:
        shots = client.get(f"/api/projects/{project['id']}").json()["shots"]
        if all(s["clip"] for s in shots):
            break
        time.sleep(0.3)
    assert shots[1]["first"] is not None and shots[1]["first"]["label"] == "上一镜尾帧"
    assert shots[1]["clip"] is not None


def test_paid_channels_need_admin_and_keys(client):
    r = client.post("/api/jobs", json={"capability": "t2v", "channel": "kling:kling-4.0", "params": {"prompt": "x"}})
    assert r.status_code == 400 and "未配置" in r.json()["detail"]
    r = client.post("/api/jobs", json={"capability": "t2v", "channel": "gemini:gemini-omni-1.2-flash", "params": {"prompt": "x"}})
    assert r.status_code == 400 and "预留" in r.json()["detail"]


def test_users_only_see_their_own(client):
    client.post("/api/projects", json={"name": "alice project"})
    bob = client.get("/api/projects", headers={"x-test-user": "bob", "x-test-role": "user"}).json()
    assert bob["projects"] == []
