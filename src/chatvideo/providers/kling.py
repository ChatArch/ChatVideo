"""Kling (可灵) — new-standard API (model version in the path).

Docs (read 2026-12-18, https://klingai.com/document-api/): Bearer API key
(new standard) or AK/SK → HS256 JWT (old standard; still accepted);
POST /{text-to-video|image-to-video}/kling-{version}, POST /image-generation/kling-{version},
GET /tasks?task_ids=... ; statuses submitted / processing / succeeded / failed.
Not exercised against the real API yet (no key at the time of writing).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from chatvideo.providers.base import JobContext, Output, Provider, ProviderError, Result, http_json


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def kling_jwt(access_key: str, secret_key: str, ttl: int = 1800, now: float | None = None) -> str:
    """HS256 JWT exactly as the Kling auth page shows (iss / exp / nbf)."""
    now = int(now or time.time())
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url(json.dumps({"iss": access_key, "exp": now + ttl, "nbf": now - 5}, separators=(",", ":")).encode())
    signing = f"{header}.{payload}".encode()
    signature = _b64url(hmac.new(secret_key.encode(), signing, hashlib.sha256).digest())
    return f"{header}.{payload}.{signature}"


class KlingProvider(Provider):
    id = "kling"
    label = "可灵 Kling"

    def configured(self) -> bool:
        # New standard: one API key in CHATVIDEO_KLING_ACCESS_KEY, secret left empty.
        return bool(self.settings.kling_access)

    def _headers(self) -> dict[str, str]:
        if self.settings.kling_secret:
            token = kling_jwt(self.settings.kling_access, self.settings.kling_secret)
        else:
            token = self.settings.kling_access
        return {"Authorization": f"Bearer {token}"}

    def _url(self, path: str) -> str:
        return self.settings.kling_base.rstrip("/") + path

    @staticmethod
    def _check(data: dict) -> dict:
        if data.get("code") not in (0, None):
            code = data.get("code")
            kind = "quota" if code in (1102, 1303) else "auth" if str(code).startswith("100") else "upstream"
            raise ProviderError(f"Kling {code}: {data.get('message')}", kind=kind)
        return data.get("data") or {}

    def submit(self, ctx: JobContext) -> Result:
        p = ctx.params
        contents: list[dict] = []
        if ctx.prompt:
            contents.append({"type": "prompt", "text": ctx.prompt})
        if ctx.capability in ("t2i", "i2i"):
            for index, item in enumerate(ctx.inputs, start=1):
                contents.append({"type": "refer_image", "url": item.b64(), "id": f"image_{index}"})
            settings = {"n": max(1, min(4, int(p.get("n") or 1))), "aspect_ratio": str(p.get("ratio") or "16:9"), "resolution": str(p.get("resolution") or "2k")}
            path = f"/image-generation/{ctx.model.removesuffix('-image')}"
        else:
            roles = {"first_frame": "first_frame", "last_frame": "last_frame", "reference": "element"}
            for index, item in enumerate(ctx.inputs, start=1):
                if item.role in roles:
                    contents.append({"type": roles[item.role], "url": item.b64(), "id": f"image_{index}"})
            settings = {"resolution": str(p.get("resolution") or "720p"), "duration": int(p.get("duration") or 5)}
            if ctx.capability == "t2v":
                settings["aspect_ratio"] = str(p.get("ratio") or "16:9")
            if p.get("audio") is not None:
                settings["audio"] = "native" if p.get("audio") else "off"
            path = f"/{'text-to-video' if ctx.capability == 't2v' else 'image-to-video'}/{ctx.model}"
        body = {"contents": contents, "settings": settings, "options": {"external_task_id": ctx.job_id, "watermark_info": {"enabled": False}}}
        data = self._check(http_json("POST", self._url(path), headers=self._headers(), body=body))
        task_id = data.get("id")
        if not task_id:
            raise ProviderError(f"Kling 没有返回任务号：{data}")
        return Result(status="running", upstream_id=task_id, progress=0.05, poll_after=10)

    def poll(self, ctx: JobContext) -> Result:
        data = self._check(http_json("GET", self._url(f"/tasks?task_ids={ctx.upstream_id}"), headers=self._headers()))
        task = (data[0] if isinstance(data, list) and data else data) or {}
        status = task.get("status")
        if status == "succeeded":
            outputs = [Output(kind=item.get("type") if item.get("type") in ("image", "video", "audio") else "video", url=item.get("url")) for item in task.get("outputs") or [] if item.get("url")]
            if not outputs:
                return Result(status="failed", error="Kling 任务成功但没有结果")
            return Result(status="succeeded", outputs=outputs, usage=task.get("usage") or {})
        if status == "failed":
            return Result(status="failed", error=task.get("message") or "Kling 任务失败")
        return Result(status="running", poll_after=10, progress=0.15 if status == "submitted" else None)
