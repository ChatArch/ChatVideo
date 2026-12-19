"""Volcengine Ark (火山方舟): Seedream images (sync) and Seedance videos (async tasks).

Docs (read 2026-12-18): images POST /images/generations; videos
POST /contents/generations/tasks, GET /contents/generations/tasks/{id}.
"""

from __future__ import annotations

from chatvideo.providers.base import JobContext, Output, Provider, ProviderError, Result, http_json

SEEDREAM_SIZES = {"16:9": "2560x1440", "9:16": "1440x2560", "1:1": "2048x2048", "4:3": "2304x1728", "3:4": "1728x2304", "21:9": "3024x1296", "3:2": "2496x1664", "2:3": "1664x2496"}
TERMINAL_FAIL = {"failed", "expired", "cancelled"}


class ArkProvider(Provider):
    id = "ark"
    label = "火山方舟（Seedream / Seedance）"

    def configured(self) -> bool:
        return bool(self.settings.ark_key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.settings.ark_key}"}

    def _url(self, path: str) -> str:
        return self.settings.ark_base.rstrip("/") + path

    def submit(self, ctx: JobContext) -> Result:
        if ctx.capability in ("t2i", "i2i"):
            return self._image(ctx)
        return self._video(ctx)

    # ---------------------------------------------------------------- images
    def _image(self, ctx: JobContext) -> Result:
        p = ctx.params
        body = {
            "model": ctx.model,
            "prompt": ctx.prompt,
            "size": SEEDREAM_SIZES.get(str(p.get("ratio") or "16:9"), "2048x2048"),
            "response_format": "url",
            "watermark": bool(p.get("watermark", False)),
        }
        images = [item.data_url() for item in ctx.inputs if item.role in ("image", "reference")]
        if images:
            body["image"] = images[0] if len(images) == 1 else images
        count = max(1, min(4, int(p.get("n") or 1)))
        outputs: list[Output] = []
        for _ in range(count):
            data = http_json("POST", self._url("/images/generations"), headers=self._headers(), body=body, timeout=300)
            if data.get("error"):
                raise ProviderError(str(data["error"]), kind="upstream")
            for item in data.get("data") or []:
                if item.get("url"):
                    outputs.append(Output(kind="image", url=item["url"], ext=".jpeg" if "jpeg" in item["url"] else None))
        if not outputs:
            return Result(status="failed", error="Seedream 没有返回图片")
        return Result(status="succeeded", outputs=outputs, usage={"images": len(outputs)})

    # ---------------------------------------------------------------- videos
    def _video(self, ctx: JobContext) -> Result:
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
            raise ProviderError(f"Seedance 没有返回任务号：{data}")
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
        if ctx.upstream_id and ctx.capability not in ("t2i", "i2i"):
            try:
                http_json("DELETE", self._url(f"/contents/generations/tasks/{ctx.upstream_id}"), headers=self._headers())
            except ProviderError:
                pass
