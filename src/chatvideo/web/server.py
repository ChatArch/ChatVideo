"""FastAPI app: ChatLogin accounts, jobs, assets, projects, storyboard, public /v1 API."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import re
import struct
import time
from datetime import datetime
from functools import lru_cache
from importlib import resources
from pathlib import Path
from urllib.parse import quote as urlquote, urlsplit
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from chatvideo import __version__, media
from chatvideo.catalog import CAP_LABEL, build_catalog
from chatvideo.config import Settings
from chatvideo.demos import public_showcase, resolve_demo_media
from chatvideo.jobs import JobError, JobRunner, month_start, register_file
from chatvideo.store import JOB_ACTIVE, MarkerLimit, Store, new_id
from chatvideo.storyboard import Storyboard

log = logging.getLogger("chatvideo.web")
MAX_UPLOAD = 200 * 1024 * 1024
MAX_MARKER_BODY = 256 * 1024
MAX_RECORDING_BODY = 8 * 1024 * 1024
MAX_WAV_BYTES = 44 + 60 * 48_000 * 2
PRIVATE = {"Cache-Control": "private, no-store", "Vary": "Cookie"}
STATIC = resources.files("chatvideo.web") / "static"


def _check_time(asset: dict[str, Any], value: int) -> None:
    duration = asset.get("duration")
    end = round(duration * 1000) if duration else 86_400_000
    if type(value) is not int or not 0 <= value <= end:
        raise HTTPException(400, "请使用视频时长内的整数毫秒。")


def _decode_recording(encoded: str) -> bytes:
    """Accept only the browser recorder's canonical 48 kHz mono PCM16 WAV."""
    try:
        wav = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise HTTPException(400, "录音必须是 Base64 编码的 WAV。") from None
    if len(wav) > MAX_WAV_BYTES:
        raise HTTPException(413, "每条录音最长 60 秒。")
    size = len(wav) - 44
    if size <= 0 or size % 2 or base64.b64encode(wav).decode("ascii") != encoded:
        raise HTTPException(400, "录音为空或编码无效。")
    header = struct.pack(
        "<4sI8sIHHIIHH4sI", b"RIFF", len(wav) - 8, b"WAVEfmt ", 16, 1, 1,
        48_000, 96_000, 2, 16, b"data", size,
    )
    if wav[:44] != header:
        raise HTTPException(400, "请使用 48 kHz 单声道 16 位 PCM WAV 录音。")
    return wav


def _recording_response(request: Request, marker_id: str, wav: bytes) -> Response:
    headers = {
        **PRIVATE, "X-Content-Type-Options": "nosniff", "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{urlquote(marker_id, safe="")}.wav"',
    }
    # Audio players can probe only the first bytes before loading a saved take.
    # Support a single range. No validators are issued for these private files.
    match = re.fullmatch(r"bytes=([0-9]{0,19})-([0-9]{0,19})", request.headers.get("range", ""), re.I)
    if not match or "if-range" in request.headers:
        return Response(wav, media_type="audio/wav", headers=headers)
    first, last = match.groups()
    size = len(wav)
    start = int(first) if first else max(0, size - int(last or 0))
    end = min(size, int(last) + 1) if first and last else size
    if start >= end:
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
    headers["Content-Range"] = f"bytes {start}-{end - 1}/{size}"
    return Response(wav[start:end], status_code=206, media_type="audio/wav", headers=headers)


async def _marker_body(request: Request, asset: dict[str, Any], *, creating: bool) -> dict[str, Any]:
    """Bound JSON and keep the larger upload allowance exclusive to the audio field."""
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "请使用 JSON。")
    uploading = request.query_params.get("recording") == "1"
    limit = MAX_RECORDING_BODY if uploading else MAX_MARKER_BODY
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > limit:
            if uploading:
                raise HTTPException(413, "带录音的标记不能超过 8 MiB。")
            raise HTTPException(413, "单条标记不能超过 256 KiB。")
        raw.extend(chunk)
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(400, "标记格式无效。") from None
    if (not isinstance(body, dict) or not body or body.keys() - {"time_ms", "note", "drawing", "resolved", "recording"}
            or (creating and "time_ms" not in body)):
        raise HTTPException(400, "标记缺少时间或包含未知字段。")
    encoded = body.get("recording")
    if encoded is not None and not isinstance(encoded, str):
        raise HTTPException(400, "录音格式无效。")
    if len(raw) - len(encoded or "") > MAX_MARKER_BODY:
        raise HTTPException(413, "录音以外的标记内容不能超过 256 KiB。")
    if "time_ms" in body:
        _check_time(asset, body["time_ms"])
    note = body.get("note", "")
    if not isinstance(note, str) or len(note) > 4000 or re.search(r"[\ud800-\udfff]", note):
        raise HTTPException(400, "备注必须是 4000 字符以内的有效文本。")
    if not isinstance(body.get("resolved", False), bool):
        raise HTTPException(400, "处理状态必须是布尔值。")
    drawing = body.get("drawing", [])
    if not isinstance(drawing, list) or len(drawing) > 64:
        raise HTTPException(400, "每个标记最多绘制 64 条线。")
    count = 0
    for stroke in drawing:
        if (not isinstance(stroke, dict) or set(stroke) != {"color", "points"}
                or not isinstance(stroke["color"], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", stroke["color"])):
            raise HTTPException(400, "画笔颜色须为 #RRGGBB。")
        points = stroke["points"]
        if not isinstance(points, list) or not points or count + len(points) > 4096:
            raise HTTPException(400, "每条线至少一个点，每个标记总计最多 4096 个点。")
        count += len(points)
        for point in points:
            if (not isinstance(point, list) or len(point) != 2
                    or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in point)):
                raise HTTPException(400, "坐标必须为 0 到 1 之间的两个数。")
    if encoded is not None:
        body["recording"] = await run_in_threadpool(_decode_recording, encoded)
    return body


def _web_link(value: str | None) -> str | None:
    if value:
        try:
            url = urlsplit(value)
            if (url.scheme in {"https", "http"} and url.hostname and url.username is None
                    and not url.query and not url.fragment and not any(c.isspace() for c in value)):
                return value
        except ValueError:
            pass
    return None


class Viewer:
    """The signed-in user as the app sees it."""

    def __init__(self, user_id: str, name: str, role: str) -> None:
        self.id, self.name, self.role = user_id, name, role

    @property
    def admin(self) -> bool:
        return self.role in ("owner", "admin")

    def scope(self) -> str | None:
        """Owner filter for listings: admins see everything."""
        return None if self.admin else self.id


def _role(principal) -> str:
    role = getattr(principal, "role", "user")
    return getattr(role, "value", str(role))


def create_app(settings: Settings | None = None, *, auth=None, start_runner: bool = True) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    store = Store(settings.db_path)
    catalog = build_catalog(settings)
    runner = JobRunner(settings, store, catalog)
    board = Storyboard(settings, store, runner)

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_app):
        if start_runner:
            runner.start()
        try:
            yield
        finally:
            runner.stop()

    app = FastAPI(title="ChatVideo", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.settings, app.state.store, app.state.catalog, app.state.runner, app.state.board = settings, store, catalog, runner, board

    if auth is None:
        from chatlogin.managed_web import create_managed_auth

        auth = create_managed_auth(
            instance=settings.login_instance, origin=settings.origin, home=settings.home / "accounts",
            pages=True, allow_insecure_loopback=settings.origin.startswith("http://127.0.0.1") or settings.origin.startswith("http://localhost"),
        )
    app.state.auth = auth
    app.include_router(auth.router)

    async def viewer(request: Request) -> Viewer:
        principal = await auth.current_user(request)
        return Viewer(principal.user_id, principal.display_name or principal.user_id, _role(principal))

    async def writer(request: Request) -> Viewer:
        principal = await auth.csrf_user(request)
        return Viewer(principal.user_id, principal.display_name or principal.user_id, _role(principal))

    def own(record: dict[str, Any] | None, who: Viewer, what: str = "记录") -> dict[str, Any]:
        if record is None:
            raise HTTPException(404, f"{what}不存在")
        if not who.admin and record.get("owner") != who.id:
            raise HTTPException(403, "没有权限")
        return record

    def project_of(project_id: str, who: Viewer) -> dict[str, Any]:
        return own(store.get_project(project_id), who, "项目")

    def review_video(asset_id: str, who: Viewer) -> dict[str, Any]:
        asset = own(store.get_asset(asset_id), who, "素材")
        if asset["kind"] not in {"video", "final"}:
            raise HTTPException(400, "审片仅支持视频素材。")
        return asset

    # A bounded, process-local cache. Authorization precedes every lookup, including hits.
    preview_slots = asyncio.Semaphore(2)

    def video_source(asset: dict[str, Any]) -> tuple[Path, int, int]:
        try:
            src = (settings.data_dir / asset["path"]).resolve(strict=True)
            if not src.is_relative_to(settings.data_dir.resolve()) or not src.is_file():
                raise HTTPException(404, "找不到视频文件。")
            stat = src.stat()
            return src, stat.st_size, stat.st_mtime_ns
        except (OSError, RuntimeError):
            raise HTTPException(404, "找不到视频文件。") from None

    @lru_cache(maxsize=128)
    def fps(source: tuple[Path, int, int]) -> float | None:
        return media.review_fps(source[0], settings.ffmpeg)

    @lru_cache(maxsize=32)
    def preview(source: tuple[Path, int, int], time_ms: int, width: int) -> bytes:
        return media.review_frame(source[0], time_ms, width, settings.ffmpeg)

    def asset_view(asset: dict[str, Any]) -> dict[str, Any]:
        item = dict(asset)
        item["url"] = f"/files/{asset['id']}"
        item["thumb_url"] = f"/files/{asset['id']}/thumb" if asset.get("thumb") else None
        item.pop("path", None)
        item.pop("thumb", None)
        return item

    def job_view(job: dict[str, Any]) -> dict[str, Any]:
        item = dict(job)
        item.pop("upstream_id", None)  # upstream task ids stay on the server
        spec = catalog.get(job["channel"])
        item["channel_label"] = spec.label if spec else ("ffmpeg 合成" if job["channel"] == "local:ffmpeg" else job["channel"])
        item["capability_label"] = CAP_LABEL.get(job["capability"], "合成" if job["capability"] == "compose" else job["capability"])
        item["output_assets"] = [asset_view(asset) for asset in (store.get_asset(a) for a in job.get("outputs") or []) if asset]
        return item

    def fail(exc: JobError):
        raise HTTPException(exc.status, str(exc))

    # ------------------------------------------------------------- pages
    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request) -> Response:
        try:
            await auth.current_user(request)
        except HTTPException:
            return RedirectResponse("/auth/?next=/", status_code=303)
        return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))

    @app.get("/review/{asset_id}", response_class=HTMLResponse)
    async def review_page(asset_id: str, request: Request) -> Response:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", asset_id):
            raise HTTPException(404)
        try:
            who = await viewer(request)
        except HTTPException as error:
            if error.status_code != 401:
                raise
            return RedirectResponse(f"/auth/?next=/review/{asset_id}", status_code=303, headers=PRIVATE)
        review_video(asset_id, who)
        return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"), headers=PRIVATE)

    @app.get("/demos", response_class=HTMLResponse)
    @app.get("/demos/{case_id}", response_class=HTMLResponse)
    async def demos_page(request: Request, case_id: str | None = None) -> Response:
        if case_id is not None and not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", case_id):
            raise HTTPException(404)
        next_path = f"/demos/{case_id}" if case_id else "/demos"
        try:
            await viewer(request)
        except HTTPException as error:
            if error.status_code != 401:
                raise
            return RedirectResponse(f"/auth/?next={next_path}", status_code=303, headers=PRIVATE)
        return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"), headers=PRIVATE)

    @app.get("/api/demos")
    async def demos_list(who: Viewer = Depends(viewer)) -> Response:
        return JSONResponse(public_showcase(settings.demos_dir), headers=PRIVATE)

    @app.get("/api/demos/{case_id}/media/{rel_path:path}")
    async def demos_media(case_id: str, rel_path: str, who: Viewer = Depends(viewer)) -> FileResponse:
        target = resolve_demo_media(settings.demos_dir, case_id, rel_path)
        if target is None:
            raise HTTPException(404, "找不到案例媒体文件。")
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        return FileResponse(target, media_type=mime, filename=target.name, content_disposition_type="inline", headers=PRIVATE)

    @app.get("/static/{name}")
    async def static(name: str) -> Response:
        target = STATIC / name
        if "/" in name or not target.is_file():
            raise HTTPException(404)
        return Response(target.read_bytes(), media_type=mimetypes.guess_type(name)[0] or "application/octet-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__}

    # -------------------------------------------------------------- me
    @app.get("/api/me")
    async def me(who: Viewer = Depends(viewer)) -> dict[str, Any]:
        since = month_start()
        return {
            "id": who.id, "name": who.name, "role": who.role, "can_pay": who.role in settings.paid_roles,
            "spent_month": store.spent(who.id, since), "budget_month": settings.user_monthly_budget,
            "spent_total_month": store.spent(None, since) if who.admin else None, "budget_total_month": settings.monthly_budget if who.admin else None,
            "version": __version__, "tts": board.tts.configured,
            "chatimg_url": _web_link(settings.chatimg_url),
            "chatvoice_url": _web_link(settings.chatvoice_web_url),
        }

    # --------------------------------------------------------- channels
    @app.get("/api/channels")
    async def channels(who: Viewer = Depends(viewer)) -> dict[str, Any]:
        view = catalog.view()
        for item in view["channels"]:
            item["usable"] = bool(item["integrated"] and item["configured"] and (not item["paid"] or who.role in settings.paid_roles))
        return view

    @app.get("/api/spending")
    async def spending(who: Viewer = Depends(viewer)) -> dict[str, Any]:
        if not who.admin:
            raise HTTPException(403, "没有权限")
        return {"month": store.spending_by(month_start()), "all": store.spending_by(None)}

    # ------------------------------------------------------------- jobs
    def quote(body: dict, who: Viewer) -> dict:
        if not isinstance(body, dict):
            raise JobError("需要 JSON 对象")
        count = body.get("repeat", 1)
        choices = body.get("channels") or [body.get("channel") or "auto"]
        if not isinstance(count, int) or not 1 <= count <= 4:
            raise JobError("生成数量需在 1 到 4 之间")
        if not isinstance(choices, list) or len(choices) > 4:
            raise JobError("最多同时选择四个通道")
        if body.get("project_id"):
            project_of(body["project_id"], who)
        if body.get("shot_id"):
            shot = store.get_shot(body["shot_id"])
            if not shot or shot["project_id"] != body.get("project_id"):
                raise JobError("镜头与项目不匹配")
        items = []
        for choice in choices:
            spec, _, cost = runner.plan(owner=who.id, role=who.role, capability=str(body.get("capability") or ""),
                                        params=body.get("params") or {}, inputs=body.get("inputs"), channel=choice)
            items.append({"id": spec.channel_id, "label": spec.label, "paid": catalog.provider(spec).paid, "cost": cost})
        total = round(sum(i["cost"] for i in items) * count, 4)
        runner.check_budget(who.id, total)
        return {"channels": items, "repeat": count, "total": total}

    @app.post("/api/jobs/estimate")
    async def estimate(request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        return quote(await request.json(), who)

    @app.post("/api/jobs")
    async def create_job(request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        body = await request.json()
        plan = quote(body, who)
        count = plan["repeat"]
        channels_wanted = [item["id"] for item in plan["channels"]]
        created = []
        try:
            for channel in channels_wanted[:4]:
                for _ in range(count):
                    job = runner.enqueue(
                        owner=who.id, role=who.role, capability=str(body.get("capability") or ""), params=dict(body.get("params") or {}),
                        inputs=list(body.get("inputs") or []), channel=channel, project_id=body.get("project_id"), shot_id=body.get("shot_id"),
                    )
                    created.append(job_view(job))
        except JobError as exc:
            if not created:
                fail(exc)
            return {"jobs": created, "warning": str(exc)}
        return {"jobs": created}

    @app.get("/api/jobs")
    async def list_jobs(active: int = 0, project_id: str | None = None, limit: int = 60, who: Viewer = Depends(viewer)) -> dict[str, Any]:
        jobs = store.list_jobs(who.scope(), status=JOB_ACTIVE if active else None, project_id=project_id, limit=min(limit, 300))
        return {"jobs": [job_view(job) for job in jobs], "version": runner.events.version}

    @app.get("/api/jobs/stream")
    async def stream(request: Request, who: Viewer = Depends(viewer)) -> StreamingResponse:
        async def events():
            version = -1
            last_sent = time.time() - 3600
            while not await request.is_disconnected():
                current = await run_in_threadpool(runner.events.wait, version, 15.0)
                if current != version:
                    changed = store.list_jobs(who.scope(), since=last_sent - 2, limit=100)
                    last_sent = time.time()
                    version = current
                    yield f"event: jobs\ndata: {json.dumps({'version': current, 'jobs': [job_view(job) for job in changed]}, ensure_ascii=False)}\n\n"
                else:
                    yield ": keepalive\n\n"
        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str, who: Viewer = Depends(viewer)) -> dict[str, Any]:
        return job_view(own(store.get_job(job_id), who, "任务"))

    @app.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str, who: Viewer = Depends(writer)) -> dict[str, Any]:
        own(store.get_job(job_id), who, "任务")
        return job_view(runner.cancel(job_id))

    @app.post("/api/jobs/{job_id}/retry")
    async def retry_job(job_id: str, who: Viewer = Depends(writer)) -> dict[str, Any]:
        own(store.get_job(job_id), who, "任务")
        try:
            return job_view(runner.retry(job_id, who.id, who.role))
        except JobError as exc:
            fail(exc)

    # ----------------------------------------------------------- assets
    @app.post("/api/assets")
    async def upload(file: UploadFile = File(...), project_id: str | None = Form(None), label: str = Form(""), who: Viewer = Depends(writer)) -> dict[str, Any]:
        name = Path(file.filename or "upload").name
        ext = Path(name).suffix.lower()
        if ext not in media.IMAGE_EXT and ext not in media.VIDEO_EXT and ext not in media.AUDIO_EXT:
            raise HTTPException(400, "只支持图片、视频和音频文件")
        if project_id:
            project_of(project_id, who)
        out_dir = settings.data_dir / who.id / datetime.now().strftime("%Y-%m") / "uploads"
        out_dir.mkdir(parents=True, exist_ok=True)
        dest = out_dir / (new_id("input") + ext)
        size = 0
        with open(dest, "wb") as fh:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > MAX_UPLOAD:
                    fh.close()
                    dest.unlink(missing_ok=True)
                    raise HTTPException(413, "文件超过 200 MB")
                fh.write(chunk)
        if ext == ".webp":  # several providers reject webp; keep a png copy
            png = dest.with_suffix(".png")
            await run_in_threadpool(media.to_png, dest, png, settings.ffmpeg)
            dest.unlink(missing_ok=True)
            dest = png
        asset = await run_in_threadpool(lambda: register_file(store, settings, dest, owner=who.id, project_id=project_id, label=label or name))
        return asset_view(asset)

    @app.get("/api/assets")
    async def assets(kind: str | None = None, project_id: str | None = None, starred: int = 0, limit: int = 120, who: Viewer = Depends(viewer)) -> dict[str, Any]:
        items = store.list_assets(who.scope(), kind=kind, project_id=project_id, starred=bool(starred), limit=min(limit, 500))
        return {"assets": [asset_view(item) for item in items]}

    @app.get("/api/assets/{asset_id}")
    async def asset_detail(asset_id: str, response: Response, who: Viewer = Depends(viewer)) -> dict[str, Any]:
        asset = own(store.get_asset(asset_id), who, "素材")
        response.headers.update(PRIVATE)
        item = asset_view(asset)
        if asset["kind"] in {"video", "final"}:
            try:
                source = video_source(asset)
            except HTTPException:
                item["fps"] = None
            else:
                async with preview_slots:
                    item["fps"] = await run_in_threadpool(fps, source)
        job = store.get_job(asset["job_id"]) if asset.get("job_id") else None
        item["job"] = job_view(job) if job else None
        item["inputs_assets"] = [asset_view(a) for a in (store.get_asset(i) for i in asset.get("inputs") or []) if a]
        item["used_by"] = [job_view(j) for j in store.asset_uses(asset_id)]
        return item

    @app.patch("/api/assets/{asset_id}")
    async def asset_update(asset_id: str, request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        own(store.get_asset(asset_id), who, "素材")
        body = await request.json()
        values = {key: body[key] for key in ("label", "starred", "project_id") if key in body}
        if "starred" in values:
            values["starred"] = 1 if values["starred"] else 0
        return asset_view(store.update_asset(asset_id, **values))

    @app.delete("/api/assets/{asset_id}")
    async def asset_delete(asset_id: str, who: Viewer = Depends(writer)) -> dict[str, Any]:
        asset = own(store.get_asset(asset_id), who, "素材")
        trash = settings.home / "trash" / asset["id"]
        trash.mkdir(parents=True, exist_ok=True)
        for rel in (asset.get("path"), asset.get("thumb")):
            if rel and (settings.data_dir / rel).exists():
                (settings.data_dir / rel).rename(trash / Path(rel).name)
        store.delete_asset(asset_id)
        preview.cache_clear()
        fps.cache_clear()
        return {"ok": True}

    @app.get("/api/assets/{asset_id}/markers")
    async def list_markers(asset_id: str, who: Viewer = Depends(viewer)) -> Response:
        review_video(asset_id, who)
        return JSONResponse({"markers": store.list_markers(asset_id, who.id)}, headers=PRIVATE)

    @app.get("/api/assets/{asset_id}/markers/{marker_id}/recording.wav")
    async def marker_recording(asset_id: str, marker_id: str, request: Request, who: Viewer = Depends(viewer)) -> Response:
        review_video(asset_id, who)
        wav = await run_in_threadpool(store.get_recording, asset_id, who.id, marker_id)
        if wav is None:
            raise HTTPException(404, "找不到标记录音。", headers=PRIVATE)
        return _recording_response(request, marker_id, wav)

    async def save_marker(asset_id: str, request: Request, who: Viewer, marker_id: str | None = None) -> Response:
        asset = review_video(asset_id, who)
        changes = await _marker_body(request, asset, creating=marker_id is None)
        try:
            marker = await run_in_threadpool(store.save_marker, asset_id, who.id, changes, marker_id)
        except MarkerLimit as exc:
            raise HTTPException(409, str(exc)) from None
        if marker is None:
            raise HTTPException(404, "找不到标记或视频。")
        return JSONResponse(marker, headers=PRIVATE)

    @app.post("/api/assets/{asset_id}/markers")
    async def create_marker(asset_id: str, request: Request, who: Viewer = Depends(writer)) -> Response:
        return await save_marker(asset_id, request, who)

    @app.patch("/api/assets/{asset_id}/markers/{marker_id}")
    async def edit_marker(asset_id: str, marker_id: str, request: Request, who: Viewer = Depends(writer)) -> Response:
        return await save_marker(asset_id, request, who, marker_id)

    @app.delete("/api/assets/{asset_id}/markers/{marker_id}")
    async def delete_marker(asset_id: str, marker_id: str, who: Viewer = Depends(writer)) -> dict[str, bool]:
        review_video(asset_id, who)
        if not store.delete_marker(asset_id, who.id, marker_id):
            raise HTTPException(404, "找不到标记。")
        return {"ok": True}

    @app.get("/api/assets/{asset_id}/frame.jpg")
    async def review_frame(asset_id: str, time_ms: int = Query(ge=0), width: int = Query(320, ge=64, le=640),
                           who: Viewer = Depends(viewer)) -> Response:
        asset = review_video(asset_id, who)
        _check_time(asset, time_ms)
        async with preview_slots:
            source = video_source(asset)
            duration = asset.get("duration")
            if duration and time_ms >= duration * 1000 - 1000:
                rate = await run_in_threadpool(fps, source)
                if rate:
                    time_ms = min(time_ms, max(0, int(duration * 1000 - 1000 / rate)))
            try:
                image = await run_in_threadpool(preview, source, time_ms, width)
            except media.MediaError:
                raise HTTPException(422, "无法读取视频帧。") from None
        return Response(image, media_type="image/jpeg", headers=PRIVATE)

    @app.post("/api/assets/{asset_id}/frame")
    async def asset_frame(asset_id: str, request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        """Grab the first or last frame of a clip as a new image asset."""
        asset = own(store.get_asset(asset_id), who, "素材")
        body = await request.json()
        which = "first" if body.get("which") == "first" else "last"
        src = settings.data_dir / asset["path"]
        out = src.with_name(f"{src.stem}-{which}-frame.png")
        grab = media.first_frame if which == "first" else media.last_frame
        await run_in_threadpool(grab, src, out, settings.ffmpeg)
        frame = await run_in_threadpool(lambda: register_file(store, settings, out, owner=asset["owner"], project_id=asset.get("project_id"), inputs=[asset_id], label=f"{'首' if which == 'first' else '尾'}帧 · {asset.get('label') or ''}"[:120]))
        return asset_view(frame)

    @app.get("/files/{asset_id}")
    async def file(asset_id: str, who: Viewer = Depends(viewer)) -> FileResponse:
        asset = own(store.get_asset(asset_id), who, "素材")
        path = settings.data_dir / asset["path"]
        if not path.exists():
            raise HTTPException(404, "文件已不存在")
        return FileResponse(path, media_type=asset["mime"], filename=path.name, content_disposition_type="inline",
                            headers=PRIVATE)

    @app.get("/files/{asset_id}/thumb")
    async def thumb(asset_id: str, who: Viewer = Depends(viewer)) -> FileResponse:
        asset = own(store.get_asset(asset_id), who, "素材")
        if not asset.get("thumb"):
            raise HTTPException(404)
        return FileResponse(settings.data_dir / asset["thumb"], media_type="image/jpeg", headers=PRIVATE)

    # --------------------------------------------------------- projects
    @app.get("/api/projects")
    async def projects(who: Viewer = Depends(viewer)) -> dict[str, Any]:
        items = store.list_projects(who.scope())
        for item in items:
            shots = store.list_shots(item["id"])
            item["shots"] = len(shots)
            item["clips"] = sum(1 for shot in shots if shot.get("clip_asset"))
            cover = next((shot.get("first_asset") or shot.get("clip_asset") for shot in shots if shot.get("first_asset") or shot.get("clip_asset")), None)
            item["cover_url"] = f"/files/{cover}/thumb" if cover else None
        return {"projects": items}

    @app.post("/api/projects")
    async def project_create(request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        body = await request.json()
        project = store.create_project(who.id, str(body.get("name") or "未命名项目")[:80], str(body.get("ratio") or "16:9"), str(body.get("style") or "")[:1000])
        for index, prompt in enumerate(body.get("shots") or []):
            store.add_shot(project["id"], prompt=str(prompt)[:2000])
        return project

    @app.get("/api/projects/{project_id}")
    async def project_detail(project_id: str, who: Viewer = Depends(viewer)) -> dict[str, Any]:
        project = project_of(project_id, who)
        shots = store.list_shots(project_id)
        for shot in shots:
            for slot in ("first_asset", "last_asset", "clip_asset"):
                asset = store.get_asset(shot[slot]) if shot.get(slot) else None
                shot[slot.replace("_asset", "")] = asset_view(asset) if asset else None
        jobs = store.list_jobs(None, project_id=project_id, limit=200)
        finals = store.list_assets(None, kind="final", project_id=project_id, limit=20)
        clips = store.list_assets(None, kind="video", project_id=project_id, limit=200)
        return {**project, "shots": shots, "jobs": [job_view(job) for job in jobs], "finals": [asset_view(a) for a in finals], "clips": [asset_view(a) for a in clips], "chain": board.chain_state(project_id)}

    @app.patch("/api/projects/{project_id}")
    async def project_update(project_id: str, request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        project_of(project_id, who)
        body = await request.json()
        return store.update_project(project_id, **{key: body[key] for key in ("name", "ratio", "style", "settings") if key in body})

    @app.delete("/api/projects/{project_id}")
    async def project_delete(project_id: str, who: Viewer = Depends(writer)) -> dict[str, Any]:
        project_of(project_id, who)
        store.delete_project(project_id)
        return {"ok": True}

    @app.post("/api/projects/{project_id}/shots")
    async def shot_add(project_id: str, request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        project_of(project_id, who)
        body = await request.json()
        return store.add_shot(project_id, prompt=str(body.get("prompt") or "")[:2000], duration=float(body.get("duration") or 5), narration=str(body.get("narration") or "")[:1000], position=body.get("position"))

    @app.patch("/api/shots/{shot_id}")
    async def shot_update(shot_id: str, request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        shot = store.get_shot(shot_id)
        if shot is None:
            raise HTTPException(404, "镜头不存在")
        project_of(shot["project_id"], who)
        body = await request.json()
        values = {key: body[key] for key in ("prompt", "narration", "duration", "first_asset", "last_asset", "clip_asset", "link_next") if key in body}
        for slot in ("first_asset", "last_asset", "clip_asset"):
            if values.get(slot):
                asset = own(store.get_asset(values[slot]), who, "素材")
                if asset["kind"] not in (("video", "final") if slot == "clip_asset" else ("image",)):
                    raise JobError("镜头素材类型不匹配")
        if "link_next" in values:
            values["link_next"] = 1 if values["link_next"] else 0
        return store.update_shot(shot_id, **values)

    @app.delete("/api/shots/{shot_id}")
    async def shot_delete(shot_id: str, who: Viewer = Depends(writer)) -> dict[str, Any]:
        shot = store.get_shot(shot_id)
        if shot is None:
            raise HTTPException(404, "镜头不存在")
        project_of(shot["project_id"], who)
        store.delete_shot(shot_id)
        return {"ok": True}

    @app.post("/api/projects/{project_id}/order")
    async def shot_order(project_id: str, request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        project_of(project_id, who)
        body = await request.json()
        store.reorder_shots(project_id, [str(item) for item in body.get("order") or []])
        return {"ok": True}

    @app.post("/api/projects/{project_id}/generate")
    async def project_generate(project_id: str, request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        project_of(project_id, who)
        body = await request.json()
        try:
            jobs = board.generate(project_id, owner=who.id, role=who.role, channel=body.get("channel"), mode=body.get("mode") or "keyframes", only=body.get("only"), params=body.get("params"), redo=bool(body.get("redo")))
        except JobError as exc:
            fail(exc)
        return {"jobs": [job_view(job) for job in jobs]}

    @app.post("/api/projects/{project_id}/compose")
    async def project_compose(project_id: str, request: Request, who: Viewer = Depends(writer)) -> dict[str, Any]:
        project_of(project_id, who)
        body = await request.json()
        if body.get("music_asset"):
            music = own(store.get_asset(body["music_asset"]), who, "配乐")
            if music["kind"] != "audio":
                raise JobError("配乐必须为音频素材")
        try:
            job = board.compose(project_id, owner=who.id, transition=body.get("transition") or "fade", narration=bool(body.get("narration", True)), subtitles=bool(body.get("subtitles", True)), voice=body.get("voice"), music_asset=body.get("music_asset"))
        except JobError as exc:
            fail(exc)
        return job_view(job)

    @app.get("/api/voices")
    async def voices(who: Viewer = Depends(viewer)) -> dict[str, Any]:
        if not board.tts.configured:
            return {"configured": False, "voices": []}
        try:
            return {"configured": True, "voices": await run_in_threadpool(board.tts.voices)}
        except Exception as exc:
            return {"configured": True, "voices": [], "error": str(exc)}

    @app.exception_handler(JobError)
    async def _job_error(request: Request, exc: JobError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    return app


def app_factory() -> FastAPI:  # uvicorn --factory entry
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return create_app()
