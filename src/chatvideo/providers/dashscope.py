"""Alibaba Bailian / DashScope: Wan video (async) and Qwen-Image / Wan image (sync).

Docs (read 2026-12-18): POST /services/aigc/video-generation/video-synthesis with
X-DashScope-Async: enable, GET /tasks/{id}; images POST
/services/aigc/multimodal-generation/generation. Needs a pay-as-you-go key;
the Token Plan key ChatVoice uses is a different product.
"""

from __future__ import annotations

from chatvideo.providers.base import JobContext, Output, Provider, ProviderError, Result, http_json

QWEN_SIZES = {"16:9": "1664*928", "9:16": "928*1664", "1:1": "1328*1328", "4:3": "1472*1104", "3:4": "1104*1472", "21:9": "1984*848"}


class DashScopeProvider(Provider):
    id = "dashscope"
    label = "阿里云百炼（万相 / 千问图像）"

    def configured(self) -> bool:
        return bool(self.settings.dashscope_key)

    def _headers(self, async_: bool = False) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.settings.dashscope_key}"}
        if async_:
            headers["X-DashScope-Async"] = "enable"
        return headers

    def _url(self, path: str) -> str:
        return self.settings.dashscope_base.rstrip("/") + path

    def submit(self, ctx: JobContext) -> Result:
        if ctx.capability in ("t2i", "i2i"):
            return self._image(ctx)
        return self._video(ctx)

    def _image(self, ctx: JobContext) -> Result:
        p = ctx.params
        content = [{"image": item.data_url()} for item in ctx.inputs if item.role in ("image", "reference")]
        content.append({"text": ctx.prompt})
        params = {"n": max(1, min(4, int(p.get("n") or 1))), "watermark": False, "prompt_extend": bool(p.get("prompt_extend", True))}
        if not any(item.role == "image" for item in ctx.inputs):
            params["size"] = QWEN_SIZES.get(str(p.get("ratio") or "16:9"), "1328*1328")
        if p.get("negative_prompt"):
            params["negative_prompt"] = p["negative_prompt"]
        body = {"model": ctx.model, "input": {"messages": [{"role": "user", "content": content}]}, "parameters": params}
        data = http_json("POST", self._url("/services/aigc/multimodal-generation/generation"), headers=self._headers(), body=body, timeout=300)
        if data.get("code"):
            raise ProviderError(f"{data.get('code')}: {data.get('message')}", kind="upstream")
        outputs = []
        for choice in (data.get("output") or {}).get("choices") or []:
            for part in (choice.get("message") or {}).get("content") or []:
                if part.get("image"):
                    outputs.append(Output(kind="image", url=part["image"]))
        if not outputs:
            return Result(status="failed", error="百炼没有返回图片")
        return Result(status="succeeded", outputs=outputs, usage=data.get("usage") or {})

    def _video(self, ctx: JobContext) -> Result:
        p = ctx.params
        model = ctx.model
        resolution = str(p.get("resolution") or "720P").upper()
        parameters = {"resolution": resolution, "duration": int(p.get("duration") or 5), "prompt_extend": bool(p.get("prompt_extend", True)), "watermark": False}
        inp: dict = {"prompt": ctx.prompt}
        if p.get("negative_prompt"):
            inp["negative_prompt"] = p["negative_prompt"]
        first, last = ctx.input("first_frame"), ctx.input("last_frame")
        if ctx.capability == "t2v":
            parameters["ratio"] = str(p.get("ratio") or "16:9")
        elif model.startswith(("wan2.7", "wan3")):
            media = [{"type": "first_frame", "url": first.data_url()}] if first else []
            if last:
                media.append({"type": "last_frame", "url": last.data_url()})
            if ctx.capability == "ref2v":
                media = [{"type": "reference_image", "url": item.data_url()} for item in ctx.inputs_with("reference")]
            inp["media"] = media
        elif "kf2v" in model:
            inp["first_frame_url"] = first.data_url() if first else None
            inp["last_frame_url"] = last.data_url() if last else None
        else:
            inp["img_url"] = first.data_url() if first else None
        body = {"model": model, "input": inp, "parameters": parameters}
        data = http_json("POST", self._url("/services/aigc/video-generation/video-synthesis"), headers=self._headers(True), body=body)
        task_id = (data.get("output") or {}).get("task_id")
        if not task_id:
            raise ProviderError(f"{data.get('code')}: {data.get('message')}")
        return Result(status="running", upstream_id=task_id, progress=0.05, poll_after=15)

    def poll(self, ctx: JobContext) -> Result:
        data = http_json("GET", self._url(f"/tasks/{ctx.upstream_id}"), headers=self._headers())
        out = data.get("output") or {}
        status = out.get("task_status")
        if status == "SUCCEEDED":
            url = out.get("video_url")
            return Result(status="succeeded", outputs=[Output(kind="video", url=url, ext=".mp4")], usage=data.get("usage") or {}) if url else Result(status="failed", error="没有视频地址")
        if status in ("FAILED", "CANCELED", "UNKNOWN"):
            return Result(status="failed", error=f"{status}: {out.get('code', '')} {out.get('message', '')}".strip())
        return Result(status="running", poll_after=15, progress=0.15 if status == "PENDING" else None)
