"""Kling's versioned video API. See https://klingai.com/document-api/llms.txt.

The model name belongs in the POST path. Versioned endpoints require an API
key. Legacy AK/SK tokens only work with the older model_name endpoints.
"""

from __future__ import annotations

from urllib.parse import urlencode

from chatvideo.catalog import REQUIRED_INPUTS
from chatvideo.models import kling_specs
from chatvideo.providers.base import JobContext, Output, Provider, ProviderError, Result, http_json

_SPECS = {spec.model: spec for spec in kling_specs()}


class KlingProvider(Provider):
    id = "kling"
    label = "可灵官方 API"

    def _key(self) -> str | None:
        # Older ChatVideo profiles stored a single API key in ACCESS_KEY.
        return self.settings.kling_key or (None if self.settings.kling_secret else self.settings.kling_access)

    def configured(self) -> bool:
        return bool(self._key())

    def _headers(self) -> dict[str, str]:
        key = self._key()
        if not key:
            raise ProviderError("可灵新版接口须配置 CHATVIDEO_KLING_API_KEY，旧版 AK/SK 不适用", kind="auth")
        return {"Authorization": f"Bearer {key}"}

    def _url(self, path: str) -> str:
        return self.settings.kling_base.rstrip("/") + path

    @staticmethod
    def _check(reply: dict) -> dict | list:
        if not isinstance(reply, dict):
            raise ProviderError("可灵返回格式异常")
        code = str(reply.get("code"))
        if code != "0":
            if code.startswith("100"):
                raise ProviderError("可灵 API Key 鉴权失败", kind="auth")
            if code in ("1100", "1101", "1102", "1302", "1303"):
                raise ProviderError("请检查可灵开放平台额度和并发限制", kind="quota")
            if code in ("1304", "1305"):
                raise ProviderError("请检查可灵 API Key 的 IP 白名单", kind="entitlement")
            if code == "1103":
                raise ProviderError("请检查可灵账号的模型权限", kind="entitlement")
            detail = code if code.isdecimal() and len(code) <= 6 else "未知"
            raise ProviderError(f"可灵请求失败，错误码 {detail}", kind="invalid" if code.startswith("12") else "upstream")
        data = reply.get("data")
        if not isinstance(data, (dict, list)):
            raise ProviderError("可灵未返回任务数据")
        return data

    @staticmethod
    def _request(ctx: JobContext) -> tuple[str, dict]:
        spec = _SPECS.get(ctx.model)
        if not spec or ctx.capability not in spec.capabilities:
            raise ProviderError("该可灵模型不支持此类视频任务", kind="invalid")
        p = spec.clean_params(ctx.params)
        reason = spec.validation_error(ctx.capability, p)
        if reason:
            raise ProviderError(reason, kind="invalid")
        roles = REQUIRED_INPUTS[ctx.capability]
        if ctx.capability == "ref2v":
            valid = 1 <= len(ctx.inputs) <= spec.max_refs and all(item.role == "reference" for item in ctx.inputs)
        else:
            valid = len(ctx.inputs) == len(roles) and all(ctx.input(role) for role in roles)
        if not valid:
            raise ProviderError("输入素材与可灵视频模式不匹配", kind="invalid")

        settings = {"resolution": p["resolution"], "duration": p["duration"]}
        if ctx.capability in ("t2v", "ref2v"):
            settings["aspect_ratio"] = p["ratio"]
        if "audio" in p:
            settings["audio"] = "native" if p["audio"] else "off"
        if "prompt_mode" in p:
            settings["prompt_mode"] = p["prompt_mode"]
        options = {"external_task_id": ctx.job_id, "watermark_info": {"enabled": False}}
        body = {"settings": settings, "options": options}
        prompt = spec.prompt(p)
        if ctx.capability == "t2v":
            body["prompt"] = prompt
            return f"/text-to-video/{ctx.model}", body

        contents = [{"type": "prompt", "text": prompt}] if prompt else []
        # Keep references in caller order; send first frame before last frame.
        images = [item for role in roles for item in ctx.inputs_with(role)]
        limit_mb = 30 if ctx.model.startswith("kling-4.") else 50
        for index, item in enumerate(images, start=1):
            if item.mime not in ("image/jpeg", "image/png") or item.path.stat().st_size > limit_mb * 1024**2:
                raise ProviderError(f"可灵仅支持单张不超过 {limit_mb} MB 的 JPEG 或 PNG", kind="invalid")
            image = {"type": "refer_image" if item.role == "reference" else item.role, "url": item.b64()}
            if item.role == "reference" or ctx.model.startswith("kling-4."):
                image["id"] = f"image_{index}"
            contents.append(image)
        body["contents"] = contents
        if ctx.capability == "ref2v":
            model = "kling-3.0-omni" if ctx.model == "kling-3.0" else ctx.model
            return f"/omni-video/{model}", body
        return f"/image-to-video/{ctx.model}", body

    def submit(self, ctx: JobContext) -> Result:
        headers = self._headers()
        path, body = self._request(ctx)
        data = self._check(http_json("POST", self._url(path), headers=headers, body=body))
        if not isinstance(data, dict) or not data.get("id"):
            raise ProviderError("可灵没有返回任务号")
        return Result(status="running", upstream_id=str(data["id"]), progress=0.05, poll_after=10)

    def poll(self, ctx: JobContext) -> Result:
        query = urlencode({"task_ids": ctx.upstream_id})
        data = self._check(http_json("GET", self._url(f"/tasks?{query}"), headers=self._headers()))
        if not isinstance(data, list):
            raise ProviderError("可灵任务查询返回格式异常")
        task = next((t for t in data if isinstance(t, dict) and str(t.get("id")) == ctx.upstream_id), None)
        if not task:
            raise ProviderError("可灵未返回指定任务")
        status = task.get("status")
        if status == "succeeded":
            outputs = [
                Output(kind="video", url=item["url"], ext=".mp4")
                for item in task.get("outputs") or []
                if isinstance(item, dict) and item.get("type") == "video" and item.get("url")
            ]
            if not outputs:
                return Result(status="failed", error="可灵任务成功但没有视频地址")
            return Result(status="succeeded", outputs=outputs, usage=task.get("usage") or {})
        if status in ("submitted", "processing"):
            return Result(status="running", poll_after=10, progress=0.15 if status == "submitted" else None)
        return Result(status="failed", error="可灵任务失败，请在开放平台查看任务详情")
