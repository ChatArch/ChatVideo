"""Kling's versioned video API. See https://klingai.com/document-api/llms.txt.

The model name belongs in the POST path. Versioned endpoints require an API
key. Legacy AK/SK tokens only work with the older model_name endpoints.
"""

from __future__ import annotations

import math
import re
from http.client import HTTPException
from urllib.parse import urlencode

from chatvideo.catalog import REQUIRED_INPUTS
from chatvideo.models import kling_specs
from chatvideo.providers.base import JobContext, Output, Provider, ProviderError, Result, http_json

_SPECS = {spec.model: spec for spec in kling_specs()}


def _package(item: dict) -> dict:
    if not isinstance(item, dict):
        raise ValueError
    remaining = item.get("remaining_quantity")
    total = item.get("total_quantity")
    for value in ([remaining, total] if total is not None else [remaining]):
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError
    times = {k: item.get(k) for k in ("purchase_time", "effective_time", "invalid_time")}
    if any(v is not None and type(v) is not int for v in times.values()):
        raise ValueError

    # Free-form package names, IDs and provider messages do not belong in logs.
    def known(field, choices):
        value = item.get(field)
        return value if value in choices else None

    description = item.get("resource_pack_applicable_models")
    models = re.findall(r"\bKling[ -]?\d+(?:\.\d+)?(?:[ -](?:Flash|Omni|Preview))?\b",
                        description, flags=re.I | re.ASCII) if isinstance(description, str) else []
    return dict(
        remaining_quantity=remaining, total_quantity=total, **times,
        status=known("status", ("toBeOnline", "online", "expired", "runOut")),
        resource_pack_type=known("resource_pack_type", ("decreasing_total", "constant_period")),
        resource_pack_tier=known("resource_pack_tier", ("flagship", "general", "professional", "basic")),
        applicable_models=list(dict.fromkeys(models)),
    )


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

    def usage(self, start: int, end: int) -> dict:
        """Fetch only the public-schema fields of a developer package, never a CLI account."""
        report = dict(source="kling_developer_api", configured=self.configured(), start_time=start,
                      end_time=end, delay_hours=12, packages=None)
        if not report["configured"]:
            return dict(report, status="not_configured")
        base = self.settings.kling_base.rstrip("/")
        if base not in {"https://api-beijing.klingai.com", "https://api-singapore.klingai.com"}:
            return dict(report, status="invalid_endpoint")
        query = urlencode({"start_time": start, "end_time": end})
        try:
            reply = http_json("GET", f"{base}/account/costs?{query}", timeout=15,
                              headers={**self._headers(), "Content-Type": "application/json"})
            if not isinstance(reply, dict) or "code" not in reply:
                return dict(report, status="invalid_response")
            data = self._check(reply)
            if not isinstance(data, dict):
                return dict(report, status="invalid_response")
            if "code" in data and str(data["code"]) != "0":
                self._check(data)
            packages = data.get("resource_pack_subscribe_infos")
            if not isinstance(packages, list):
                return dict(report, status="invalid_response")
            return dict(report, status="ok", packages=[_package(item) for item in packages])
        except ProviderError as exc:
            return dict(report, status="auth_failed" if exc.kind == "auth" else "request_failed")
        except (OSError, HTTPException):
            return dict(report, status="request_failed")
        except (ValueError, OverflowError, RecursionError):
            return dict(report, status="invalid_response")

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
