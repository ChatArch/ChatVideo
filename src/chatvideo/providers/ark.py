"""Volcengine Ark (火山方舟) Seedance video jobs."""

from __future__ import annotations

from chatvideo.providers.base import JobContext, Output, Provider, ProviderError, Result, http_json

TERMINAL_FAIL = {"failed", "expired", "cancelled"}


class ArkProvider(Provider):
    id = "ark"
    label = "火山方舟（Seedance）"

    def configured(self) -> bool:
        return bool(self.settings.ark_key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.ark_key}"}

    def _url(self, path: str) -> str:
        return self.settings.ark_base.rstrip("/") + path

    def submit(self, ctx: JobContext) -> Result:
        p = ctx.params
        content: list[dict] = []
        if ctx.prompt:
            content.append({"type": "text", "text": ctx.prompt})
        roles = {"first_frame": "first_frame", "last_frame": "last_frame", "reference": "reference_image"}
        for item in ctx.inputs:
            if item.role in roles:
                content.append({"type": "image_url", "image_url": {"url": item.data_url()}, "role": roles[item.role]})
        if not content:
            raise ProviderError("缺少提示词或图片", kind="invalid")
        ratio = str(p.get("ratio") or "16:9")
        if ctx.capability in ("i2v", "flf2v") and str(ctx.model).startswith(("doubao-seedance-2-6", "doubao-seedance-2-5")):
            ratio = "adaptive"  # 2.5/2.6 accept only adaptive with a first frame
        body = {
            "model": ctx.model,
            "content": content,
            "resolution": str(p.get("resolution") or "720p"),
            "ratio": ratio,
            "duration": int(p.get("duration") or 5),
            "watermark": False,
        }
        if "generate_audio" in p:
            body["generate_audio"] = bool(p["generate_audio"])
        if p.get("seed") not in (None, ""):
            body["seed"] = int(p["seed"])
        data = http_json("POST", self._url("/contents/generations/tasks"), headers=self._headers(), body=body)
        task_id = data.get("id")
        if not task_id:
            raise ProviderError("Seedance 没有返回任务号")
        return Result(status="running", upstream_id=task_id, progress=0.05, poll_after=8)

    def poll(self, ctx: JobContext) -> Result:
        data = http_json("GET", self._url(f"/contents/generations/tasks/{ctx.upstream_id}"), headers=self._headers())
        status = data.get("status")
        if status == "succeeded":
            url = (data.get("content") or {}).get("video_url")
            if not url:
                return Result(status="failed", error="任务成功但没有视频地址")
            return Result(status="succeeded", outputs=[Output(kind="video", url=url, ext=".mp4")], usage=data.get("usage") or {})
        if status in TERMINAL_FAIL:
            err = data.get("error") or {}
            return Result(status="failed", error=f"{status}: {err.get('code', '')} {err.get('message', '')}".strip(), error_kind="upstream")
        return Result(status="running", poll_after=8, progress=0.15 if status == "queued" else None)

    def cancel(self, ctx: JobContext) -> None:
        if ctx.upstream_id:
            try:
                http_json("DELETE", self._url(f"/contents/generations/tasks/{ctx.upstream_id}"), headers=self._headers())
            except ProviderError:
                pass
