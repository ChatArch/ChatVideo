"""Alibaba Bailian / DashScope video generation (Wan and explicit Kling).

Requires a pay-as-you-go key. For Kling, authorize the model in Bailian and
use its Beijing endpoint. Local image files stay private on this route.
"""

from __future__ import annotations

from urllib.parse import quote

from chatvideo.models import bailian_kling_specs, dashscope_specs
from chatvideo.providers.base import JobContext, Output, Provider, ProviderError, Result, http_json

_KLING = {spec.model: spec for spec in bailian_kling_specs()}
_WAN = {spec.model: spec for spec in dashscope_specs() if spec.integrated}
_KLING_MODES = {"720p": "std", "1080p": "pro", "4k": "4k"}


class DashScopeProvider(Provider):
    id = "dashscope"
    label = "阿里云百炼（万相 / 可灵）"

    def configured(self) -> bool:
        return bool(self.settings.dashscope_key)

    def _headers(self, async_: bool = False) -> dict[str, str]:
        if not self.configured():
            raise ProviderError("请先配置百炼 API Key", kind="auth")
        headers = {"Authorization": f"Bearer {self.settings.dashscope_key}"}
        if async_:
            headers["X-DashScope-Async"] = "enable"
        return headers

    def _url(self, path: str) -> str:
        return self.settings.dashscope_base.rstrip("/") + path

    def submit(self, ctx: JobContext) -> Result:
        if ctx.model in _KLING:
            spec = _KLING[ctx.model]
            if ctx.capability not in spec.capabilities or ctx.inputs:
                raise ProviderError("百炼可灵通道仅支持文生视频", kind="invalid")
            p = spec.clean_params(ctx.params)
            reason = spec.validation_error(ctx.capability, p)
            if reason:
                raise ProviderError(reason, kind="invalid")
            parameters = {
                "mode": _KLING_MODES[p["resolution"]],
                "aspect_ratio": p["ratio"],
                "duration": p["duration"],
                "watermark": False,
            }
            if "audio" in p:
                parameters["audio"] = p["audio"]
            body = {"model": ctx.model, "input": {"prompt": spec.prompt(p)}, "parameters": parameters}
        elif ctx.model in _WAN and ctx.capability in _WAN[ctx.model].capabilities:
            body = self._wan_request(ctx)
        else:
            raise ProviderError("该百炼模型不支持此类视频任务", kind="invalid")
        data = http_json("POST", self._url("/services/aigc/video-generation/video-synthesis"), headers=self._headers(True), body=body)
        output = data.get("output") if isinstance(data, dict) else None
        task_id = output.get("task_id") if isinstance(output, dict) else None
        if not task_id:
            raise ProviderError("百炼没有返回任务号，请检查模型授权与北京地域的端点配置")
        return Result(status="running", upstream_id=str(task_id), progress=0.05, poll_after=15)

    @staticmethod
    def _wan_request(ctx: JobContext) -> dict:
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
        return {"model": model, "input": inp, "parameters": parameters}

    def poll(self, ctx: JobContext) -> Result:
        data = http_json("GET", self._url("/tasks/" + quote(str(ctx.upstream_id), safe="")), headers=self._headers())
        out = data.get("output") if isinstance(data, dict) else None
        if not isinstance(out, dict) or str(out.get("task_id", ctx.upstream_id)) != ctx.upstream_id:
            raise ProviderError("百炼未返回指定任务")
        status = out.get("task_status")
        if status == "SUCCEEDED":
            url = out.get("video_url")
            if not url:
                return Result(status="failed", error="没有视频地址")
            return Result(status="succeeded", outputs=[Output(kind="video", url=url, ext=".mp4")], usage=data.get("usage") or {})
        if status in ("FAILED", "CANCELED", "UNKNOWN"):
            return Result(status="failed", error=f"百炼任务状态 {status}，请在百炼控制台查看详情")
        if status not in ("PENDING", "RUNNING"):
            raise ProviderError("百炼返回的任务状态异常")
        return Result(status="running", poll_after=15, progress=0.15 if status == "PENDING" else None)
