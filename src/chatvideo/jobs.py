"""Job runner: queue, submit, poll, download, store assets, record cost and health."""

from __future__ import annotations

import logging
import shutil
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from chatvideo import media
from chatvideo.catalog import Catalog, ModelSpec, VIDEO_CAPS, REQUIRED_INPUTS
from chatvideo.providers.base import InputFile, JobContext, Output, ProviderError, Result, download, guess_ext
from chatvideo.store import JOB_ACTIVE, Store

log = logging.getLogger("chatvideo.jobs")



class JobError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def month_start(now: float | None = None) -> float:
    current = datetime.fromtimestamp(now or time.time())
    return datetime(current.year, current.month, 1).timestamp()


class Events:
    """Monotonic version counter so web clients can wait for job changes."""

    def __init__(self) -> None:
        self.version = 0
        self._cond = threading.Condition()

    def bump(self) -> None:
        with self._cond:
            self.version += 1
            self._cond.notify_all()

    def wait(self, since: int, timeout: float) -> int:
        with self._cond:
            if self.version <= since:
                self._cond.wait(timeout)
            return self.version


class JobRunner:
    def __init__(self, settings, store: Store, catalog: Catalog, *, per_provider: int = 3, tick: float = 1.0) -> None:
        self.settings = settings
        self.store = store
        self.catalog = catalog
        self.per_provider = per_provider
        self.tick = tick
        self.events = Events()
        self._pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="chatvideo-job")
        self._inflight: dict[str, str] = {}  # job id -> provider id
        self._next_poll: dict[str, float] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ api
    def start(self) -> None:
        for job in self.store.list_jobs(None, status=JOB_ACTIVE, limit=500):
            if job["channel"] == "local:ffmpeg":
                self.store.update_job(job["id"], status="failed", error="[restart] 服务重启，合成中断，请重新合成", finished_at=time.time())
        resumed = self.store.requeue_interrupted()
        if resumed:
            log.info("resuming %s running jobs", resumed)
        self._thread = threading.Thread(target=self._loop, name="chatvideo-runner", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._pool.shutdown(wait=False, cancel_futures=True)

    def resolve(self, role: str, capability: str, params: dict, channel: str | None) -> tuple[ModelSpec, dict]:
        """Validate a route even before the preceding shot has produced a frame."""
        if channel in (None, "", "auto") and role not in self.settings.paid_roles:
            channel = next((m.channel_id for m in self.catalog.usable(capability)
                            if not self.catalog.provider(m).paid), None)
            if not channel:
                raise JobError("没有可用的免费通道", 403)
        spec = self.catalog.pick(capability, channel)
        if spec is None:
            raise JobError(f"没有可用的通道：{capability}" + (f" / {channel}" if channel else ""))
        if not spec.integrated:
            raise JobError(f"{spec.label} 只是预留，尚未接入")
        if not self.catalog.configured(spec):
            raise JobError(f"{spec.label} 未配置密钥")
        if capability not in spec.capabilities:
            raise JobError(f"{spec.label} 不支持 {capability}")
        try:
            clean = spec.clean_params({k: v for k, v in params.items() if not k.startswith("_")})
        except (ValueError, TypeError, OverflowError) as exc:
            raise JobError("模型参数无效") from exc
        if capability == "t2v" and not str(clean.get("prompt") or "").strip():
            raise JobError("请输入视频描述")
        if error := spec.validation_error(capability, clean):
            raise JobError(error)
        if self.catalog.provider(spec).paid and role not in self.settings.paid_roles:
            raise JobError("没有此通道的付费权限", 403)
        return spec, clean

    def plan(self, *, owner: str, role: str, capability: str, params: dict, inputs: list | None = None, channel: str | None = None) -> tuple[ModelSpec, dict, float]:
        """Resolve the same channel, inputs and cost for preview and submission."""
        if capability not in VIDEO_CAPS:
            raise JobError("请选择视频生成任务；独立图片生成和编辑请使用 ChatImg")
        inputs = inputs or []
        if not isinstance(inputs, list) or not all(isinstance(item, dict) for item in inputs):
            raise JobError("素材格式错误")
        if not isinstance(params, dict) or not isinstance(channel, (str, type(None))):
            raise JobError("无效的通道或参数")
        spec, clean = self.resolve(role, capability, params, channel)
        if len(inputs) > (spec.max_refs if capability == "ref2v" else len(REQUIRED_INPUTS[capability])):
            raise JobError("输入素材数量超出通道限制")
        for item in inputs:
            if not isinstance(item.get("asset_id"), str):
                raise JobError("素材编号无效")
            asset = self.store.get_asset(item["asset_id"])
            if asset is None:
                raise JobError(f"素材不存在：{item.get('asset_id')}")
            if role not in ("owner", "admin") and asset["owner"] != owner:
                raise JobError("不能使用别人的素材", 403)
            if asset["kind"] != "image":
                raise JobError("首帧、尾帧和参考图必须是图片")
            if item.get("role") not in REQUIRED_INPUTS[capability]:
                raise JobError(f"未知的输入角色：{item.get('role')}")
        missing = spec.missing_inputs(capability, inputs)
        if missing:
            raise JobError(f"{spec.label} 还需要：{missing}")
        cost = spec.estimate(capability, clean)
        return spec, clean, cost

    def check_budget(self, owner: str, cost: float) -> None:
        if cost <= 0:
            return
        since = month_start()
        if self.store.committed(owner, since) + cost > self.settings.user_monthly_budget:
            raise JobError(f"超出本月个人预算（{self.settings.user_monthly_budget:g} 元）", 402)
        if self.store.committed(None, since) + cost > self.settings.monthly_budget:
            raise JobError(f"超出本月总预算（{self.settings.monthly_budget:g} 元）", 402)

    def enqueue(self, *, owner: str, role: str, capability: str, params: dict[str, Any], inputs: list[dict[str, str]] | None = None, channel: str | None = None, project_id: str | None = None, shot_id: str | None = None, group_id: str | None = None) -> dict[str, Any]:
        inputs = inputs or []
        spec, clean, cost = self.plan(owner=owner, role=role, capability=capability, params=params,
                                      inputs=inputs, channel=channel)
        job = self.store.create_job(
            check=lambda: self.check_budget(owner, cost),
            owner=owner, capability=capability, channel=spec.channel_id, params=clean,
            inputs=[{"asset_id": item["asset_id"], "role": item["role"]} for item in inputs],
            project_id=project_id, shot_id=shot_id, cost=cost, group_id=group_id,
        )
        self.events.bump()
        return job

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        job = self.store.get_job(job_id)
        if job is None or job["status"] not in JOB_ACTIVE:
            return job
        spec = self.catalog.get(job["channel"])
        if spec and job.get("upstream_id"):
            try:
                self.catalog.provider(spec).cancel(self._context(job, spec))
            except Exception:  # upstream cancel is best effort
                pass
        job = self.store.update_job(job_id, status="cancelled", finished_at=time.time(), cost=0)
        self.events.bump()
        return job

    def retry(self, job_id: str, owner: str, role: str) -> dict[str, Any]:
        job = self.store.get_job(job_id)
        if job is None:
            raise JobError("任务不存在", 404)
        inputs = [{"asset_id": item["asset_id"], "role": item["role"]} for item in job["inputs"]]
        return self.enqueue(owner=owner, role=role, capability=job["capability"], params=job["params"], inputs=inputs, channel=job["channel"], project_id=job["project_id"], shot_id=job["shot_id"])

    # ----------------------------------------------------------------- loop
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._dispatch()
            except Exception:
                log.exception("runner tick failed")
            self._stop.wait(self.tick)

    def _busy_providers(self) -> set[str]:
        counts: dict[str, int] = {}
        with self._lock:
            for provider_id in self._inflight.values():
                counts[provider_id] = counts.get(provider_id, 0) + 1
        return {provider_id for provider_id, count in counts.items() if count >= self.per_provider}

    def _dispatch(self) -> None:
        now = time.time()
        # Poll running upstream tasks that are due.
        for job in self.store.list_jobs(None, status=("running",), limit=500):
            if job["channel"] == "local:ffmpeg":
                continue
            if job["id"] in self._inflight or self._next_poll.get(job["id"], 0) > now:
                continue
            spec = self.catalog.get(job["channel"])
            if spec is None:
                self._fail(job, "通道已不存在", "invalid")
                continue
            self._spawn(job, spec, self._poll_job)
        # Start queued jobs while providers have room.
        while True:
            busy = self._busy_providers()
            busy_channels = {spec.channel_id for spec in self.catalog.specs if spec.provider in busy}
            job = self.store.claim_next_job(busy_channels)
            if job is None:
                break
            spec = self.catalog.get(job["channel"])
            if spec is None:
                self._fail(job, "通道已不存在", "invalid")
                continue
            self.events.bump()
            self._spawn(job, spec, self._submit_job)

    def _spawn(self, job: dict[str, Any], spec: ModelSpec, fn) -> None:
        with self._lock:
            self._inflight[job["id"]] = spec.provider

        def wrapped() -> None:
            try:
                fn(job, spec)
            except Exception as exc:  # never let a job thread die silently
                log.error("job %s crashed: %s", job["id"], traceback.format_exc())
                self._fail(job, f"内部错误：{exc}", "upstream")
            finally:
                with self._lock:
                    self._inflight.pop(job["id"], None)

        self._pool.submit(wrapped)

    def run_inline(self, job_id: str, timeout: float = 1800) -> dict[str, Any]:
        """Run one job in the calling thread (CLI without a server)."""
        deadline = time.time() + timeout
        job = self.store.get_job(job_id)
        spec = self.catalog.get(job["channel"]) if job else None
        if job is None or spec is None:
            raise JobError("任务不存在", 404)
        claimed = self.store.transition_job(job_id, ("queued",), status="submitting", started_at=time.time())
        if claimed:
            self._submit_job(self.store.get_job(job_id), spec)
        while True:
            job = self.store.get_job(job_id)
            if job["status"] not in JOB_ACTIVE:
                return job
            if time.time() > deadline:
                raise JobError("等待超时", 504)
            if claimed and job["status"] == "running" and self._next_poll.get(job_id, 0) <= time.time():
                self._poll_job(job, spec)
            else:
                time.sleep(1.0)

    # ---------------------------------------------------------- transitions
    def _context(self, job: dict[str, Any], spec: ModelSpec) -> JobContext:
        inputs = []
        for item in job.get("inputs") or []:
            asset = self.store.get_asset(item["asset_id"])
            if asset is None:
                raise ProviderError(f"输入素材已删除：{item['asset_id']}", kind="invalid")
            inputs.append(InputFile(asset_id=asset["id"], role=item["role"], path=self.settings.data_dir / asset["path"], mime=asset["mime"]))
        return JobContext(
            job_id=job["id"], capability=job["capability"], model=spec.model, params=job["params"] or {},
            inputs=inputs, upstream_id=job.get("upstream_id"), workdir=self.settings.data_dir / "tmp" / job["id"],
        )

    def _submit_job(self, job: dict[str, Any], spec: ModelSpec) -> None:
        provider = self.catalog.provider(spec)
        try:
            ctx = self._context(job, spec)
            result = provider.submit(ctx)
        except ProviderError as exc:
            self.catalog.health.record_failure(spec.channel_id, exc.kind)
            self._fail(job, str(exc), exc.kind)
            return
        self._apply(job, spec, result)

    def _poll_job(self, job: dict[str, Any], spec: ModelSpec) -> None:
        provider = self.catalog.provider(spec)
        try:
            result = provider.poll(self._context(job, spec))
        except ProviderError as exc:
            if exc.kind == "network":
                self._next_poll[job["id"]] = time.time() + 15
                return
            self.catalog.health.record_failure(spec.channel_id, exc.kind)
            self._fail(job, str(exc), exc.kind)
            return
        self._apply(job, spec, result)

    def _apply(self, job: dict[str, Any], spec: ModelSpec, result: Result) -> None:
        current = self.store.get_job(job["id"])
        if current is None or current["status"] not in ("submitting", "running"):
            return
        if result.status == "running":
            values: dict[str, Any] = {"status": "running"}
            if result.upstream_id:
                values["upstream_id"] = result.upstream_id
            if result.progress is not None:
                values["progress"] = max(0.0, min(0.99, result.progress))
            else:
                values["progress"] = min(0.95, (current.get("progress") or 0) + 0.04)
            if not self.store.transition_job(job["id"], ("submitting", "running"), **values):
                return
            self._next_poll[job["id"]] = time.time() + max(2.0, result.poll_after)
            self.events.bump()
            return
        if result.status == "failed":
            self.catalog.health.record_failure(spec.channel_id, result.error_kind or "upstream")
            self._fail(current, result.error or "上游失败", result.error_kind or "upstream")
            return
        if not self.store.transition_job(job["id"], ("submitting", "running"), status="downloading",
                                         progress=0.97, upstream_id=result.upstream_id or current.get("upstream_id")):
            return
        current["status"] = "downloading"
        self.events.bump()
        try:
            assets = [self._store_output(current, spec, index, output) for index, output in enumerate(result.outputs)]
        except Exception as exc:
            self._fail(current, f"保存结果失败：{exc}", "upstream")
            return
        if not assets:
            self._fail(current, "上游没有返回结果", "upstream")
            return
        cost = spec.actual_cost(current["capability"], current["params"], result.usage, current["cost"])
        if not self.store.transition_job(job["id"], ("downloading",), status="succeeded", progress=1.0,
                                         outputs=[asset["id"] for asset in assets], finished_at=time.time(), cost=cost, error=None):
            return
        self.catalog.health.record_ok(spec.channel_id)
        self._next_poll.pop(job["id"], None)
        shutil.rmtree(self.settings.data_dir / "tmp" / job["id"], ignore_errors=True)
        self._after_success(current, assets)
        self.events.bump()

    def _after_success(self, job: dict[str, Any], assets: list[dict[str, Any]]) -> None:
        """Attach a finished clip to its storyboard shot."""
        shot_id = job.get("shot_id")
        if not shot_id:
            return
        shot = self.store.get_shot(shot_id)
        if shot is None:
            return
        first = assets[0]
        if first["kind"] == "video" and not shot.get("clip_asset"):
            self.store.update_shot(shot_id, clip_asset=first["id"])

    def _fail(self, job: dict[str, Any], message: str, kind: str) -> None:
        self.store.transition_job(job["id"], (job["status"],), status="failed", error=f"[{kind}] {message}"[:1000], finished_at=time.time(), cost=0)
        self._next_poll.pop(job["id"], None)
        self.events.bump()

    def _store_output(self, job: dict[str, Any], spec: ModelSpec, index: int, output: Output) -> dict[str, Any]:
        stamp = datetime.now().strftime("%Y-%m")
        rel_dir = Path(job["owner"]) / stamp / job["id"]
        out_dir = self.settings.data_dir / rel_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        default_ext = {"image": ".png", "video": ".mp4", "audio": ".mp3"}.get(output.kind, ".bin")
        ext = output.ext or guess_ext(output.url, default_ext)
        name = f"{output.kind}-{index}{ext}"
        dest = out_dir / name
        if output.path is not None:
            shutil.move(str(output.path), dest)
        elif output.data is not None:
            dest.write_bytes(output.data)
        elif output.url:
            download(output.url, dest)
        else:
            raise ProviderError("empty output")
        return register_file(self.store, self.settings, dest, owner=job["owner"], project_id=job.get("project_id"), job_id=job["id"], inputs=[item["asset_id"] for item in job.get("inputs") or []], label=(job.get("params") or {}).get("prompt", "")[:120])


def register_file(store: Store, settings, path: Path, *, owner: str, project_id: str | None = None, job_id: str | None = None, inputs: list[str] | None = None, label: str = "", kind: str | None = None) -> dict[str, Any]:
    """Probe a file under the data dir, make its thumbnail and record it as an asset."""
    path = Path(path)
    rel = path.relative_to(settings.data_dir)
    kind = kind or media.kind_for(path)
    info: dict[str, Any] = {"width": None, "height": None, "duration": None, "bytes": path.stat().st_size}
    thumb_rel = None
    try:
        info.update(media.probe(path, settings.ffmpeg))
        if kind in ("image", "video", "final"):
            thumb = media.thumbnail(path, path.with_name(path.stem + ".thumb.jpg"), ffmpeg=settings.ffmpeg)
            thumb_rel = str(thumb.relative_to(settings.data_dir))
    except media.MediaError as exc:
        log.warning("probe/thumbnail failed for %s: %s", path, exc)
    return store.add_asset(
        owner=owner, project_id=project_id, kind=kind, path=str(rel), mime=media.mime_for(path),
        width=info.get("width"), height=info.get("height"), duration=info.get("duration"), bytes=info.get("bytes"),
        thumb=thumb_rel, job_id=job_id, inputs=inputs or [], label=label,
    )
