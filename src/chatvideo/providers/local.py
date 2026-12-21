"""Local GPU workers (``chatvideo worker serve`` on a GPU host).

Worker API: GET /v1/info, POST /v1/jobs, GET /v1/jobs/{id}, GET /v1/jobs/{id}/file.
Several workers can be listed in CHATVIDEO_LOCAL_WORKERS; each model key is
served by the first worker that offers it.
"""

from __future__ import annotations

import time

from chatvideo.catalog import parse_workers
from chatvideo.providers.base import JobContext, Output, Provider, ProviderError, Result, http_json


class LocalProvider(Provider):
    id = "local"
    label = "本地 GPU（开源模型）"
    paid = False

    def __init__(self, settings) -> None:
        super().__init__(settings)
        self.workers = parse_workers(settings.local_workers)
        self._info: dict[str, tuple[float, dict]] = {}

    def configured(self) -> bool:
        return bool(self.workers)

    def serves(self, model: str) -> bool:
        """A worker listing ``models`` serves only those; one without a list may serve any."""
        return any(not worker.get("models") or model in worker["models"] for worker in self.workers)

    def _headers(self, worker: dict) -> dict[str, str]:
        return {"Authorization": f"Bearer {worker['token']}"} if worker.get("token") else {}

    def info(self, worker: dict) -> dict:
        cached = self._info.get(worker["id"])
        if cached and time.time() - cached[0] < 30:
            return cached[1]
        try:
            data = http_json("GET", worker["url"].rstrip("/") + "/v1/info", headers=self._headers(worker), timeout=5)
        except ProviderError:
            data = {}
        self._info[worker["id"]] = (time.time(), data)
        return data

    def worker_for(self, model: str) -> dict:
        for worker in self.workers:
            if model in (worker.get("models") or []) or model in (self.info(worker).get("models") or {}):
                return worker
        raise ProviderError(f"没有在线的本地 worker 提供 {model}（GPU 服务可能未启动）", kind="network")

    def submit(self, ctx: JobContext) -> Result:
        worker = self.worker_for(ctx.model)
        images = {item.role: item.b64() for item in ctx.inputs}
        body = {"model": ctx.model, "capability": ctx.capability, "prompt": ctx.prompt, "params": ctx.params, "images": images}
        data = http_json("POST", worker["url"].rstrip("/") + "/v1/jobs", headers=self._headers(worker), body=body, timeout=60)
        return Result(status="running", upstream_id=f"{worker['id']}|{data['id']}", progress=0.02, poll_after=5)

    def _split(self, ctx: JobContext) -> tuple[dict, str]:
        worker_id, job_id = str(ctx.upstream_id).split("|", 1)
        worker = next((w for w in self.workers if w["id"] == worker_id), None)
        if worker is None:
            raise ProviderError("worker 已从配置中移除", kind="invalid")
        return worker, job_id

    def poll(self, ctx: JobContext) -> Result:
        worker, job_id = self._split(ctx)
        base = worker["url"].rstrip("/")
        data = http_json("GET", f"{base}/v1/jobs/{job_id}", headers=self._headers(worker), timeout=10)
        status = data.get("status")
        if status == "succeeded":
            if data.get("kind", "video") != "video":
                return Result(status="failed", error="本地 worker 没有返回视频")
            # The file is fetched with the worker token by the download helper below.
            return Result(status="succeeded", outputs=[Output(kind="video", data=self._fetch(worker, job_id), ext=data.get("ext") or ".mp4")], usage={"seconds": data.get("seconds")})
        if status == "failed":
            return Result(status="failed", error=data.get("error") or "本地生成失败")
        return Result(status="running", progress=data.get("progress"), poll_after=5)

    def _fetch(self, worker: dict, job_id: str) -> bytes:
        import urllib.request

        request = urllib.request.Request(worker["url"].rstrip("/") + f"/v1/jobs/{job_id}/file", headers=self._headers(worker))
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=600) as resp:
            return resp.read()

    def cancel(self, ctx: JobContext) -> None:
        try:
            worker, job_id = self._split(ctx)
            http_json("DELETE", worker["url"].rstrip("/") + f"/v1/jobs/{job_id}", headers=self._headers(worker), timeout=10)
        except ProviderError:
            pass
