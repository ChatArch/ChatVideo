"""MiniMax Hailuo — V2 video API (MiniMax-H3 family).

Docs (read 2026-12-18): POST /v2/video_generation, GET /v2/query/video_generation/{task_id};
statuses queued / running / succeeded / failed / cancelled. Not exercised yet (no key).
"""

from __future__ import annotations

from chatvideo.providers.base import JobContext, Output, Provider, ProviderError, Result, http_json


class MiniMaxProvider(Provider):
    id = "minimax"
    label = "MiniMax 海螺"

    def configured(self) -> bool:
        return bool(self.settings.minimax_key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.minimax_key}"}

    def _url(self, path: str) -> str:
        return self.settings.minimax_base.rstrip("/") + path

    def submit(self, ctx: JobContext) -> Result:
        p = ctx.params
        content: list[dict] = []
        if ctx.prompt:
            content.append({"type": "text", "text": ctx.prompt})
        roles = {"first_frame": "first_frame", "last_frame": "last_frame", "reference": "reference_image"}
        for item in ctx.inputs:
            if item.role in roles:
                content.append({"type": "image_url", "image_url": {"url": item.data_url()}, "role": roles[item.role]})
        ratio = str(p.get("ratio") or "16:9") if ctx.capability == "t2v" else "adaptive"
        body = {"model": ctx.model, "content": content, "resolution": str(p.get("resolution") or "768P"), "duration": int(p.get("duration") or 6), "ratio": ratio, "generate_audio": bool(p.get("generate_audio", True))}
        data = http_json("POST", self._url("/v2/video_generation"), headers=self._headers(), body=body)
        task_id = data.get("task_id") or (data.get("data") or {}).get("task_id") or data.get("id")
        if not task_id:
            raise ProviderError(f"MiniMax 没有返回任务号：{data}")
        return Result(status="running", upstream_id=str(task_id), progress=0.05, poll_after=10)

    def poll(self, ctx: JobContext) -> Result:
        data = http_json("GET", self._url(f"/v2/query/video_generation/{ctx.upstream_id}"), headers=self._headers())
        task = data.get("task") or data
        status = task.get("status")
        if status == "succeeded":
            url = (task.get("content") or {}).get("url")
            return Result(status="succeeded", outputs=[Output(kind="video", url=url, ext=".mp4")]) if url else Result(status="failed", error="没有视频地址")
        if status in ("failed", "cancelled"):
            return Result(status="failed", error=str(task.get("error") or status))
        return Result(status="running", poll_after=10)
