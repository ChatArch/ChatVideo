"""Local GPU worker: open-weight image/video models behind a tiny HTTP API.

Runs on a GPU host (``chatvideo worker serve``). One job at a time per worker;
pipelines load lazily and stay resident until another model is needed.
Requires the ``worker`` extra (torch, diffusers, transformers, accelerate).

API: GET /v1/info · POST /v1/jobs · GET /v1/jobs/{id} · GET /v1/jobs/{id}/file · DELETE /v1/jobs/{id}
Auth: ``Authorization: Bearer $CHATVIDEO_WORKER_TOKEN`` when that variable is set.
"""

from __future__ import annotations

import base64
import io
import logging
import os
import queue
import tempfile
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

log = logging.getLogger("chatvideo.worker")


@dataclass
class ModelDef:
    repo: str
    kind: str  # wan-t2v | wan-i2v | wan-ti2v | qwen-image | qwen-edit
    capabilities: tuple[str, ...]
    fps: int = 16
    sizes: dict[str, tuple[int, int]] = field(default_factory=dict)  # resolution -> (w, h) for 16:9
    frames_per_second: int = 16
    max_frames: int = 81


MODELS: dict[str, ModelDef] = {
    "wan2.1-t2v-1.3b": ModelDef("Wan-AI/Wan2.1-T2V-1.3B-Diffusers", "wan-t2v", ("t2v",), fps=16, sizes={"480p": (832, 480)}, max_frames=81),
    "wan2.2-ti2v-5b": ModelDef("Wan-AI/Wan2.2-TI2V-5B-Diffusers", "wan-ti2v", ("t2v", "i2v"), fps=24, sizes={"480p": (832, 480), "720p": (1280, 704)}, max_frames=121),
    "wan2.1-flf2v-14b": ModelDef("Wan-AI/Wan2.1-FLF2V-14B-720P-diffusers", "wan-i2v", ("flf2v",), fps=16, sizes={"480p": (832, 480), "720p": (1280, 720)}, max_frames=81),
    "wan2.2-i2v-a14b": ModelDef("Wan-AI/Wan2.2-I2V-A14B-Diffusers", "wan-i2v", ("i2v", "flf2v"), fps=16, sizes={"480p": (832, 480), "720p": (1280, 720)}, max_frames=81),
    "qwen-image-2512": ModelDef("Qwen/Qwen-Image-2512", "qwen-image", ("t2i",)),
    "qwen-image-edit-2511": ModelDef("Qwen/Qwen-Image-Edit-2511", "qwen-edit", ("i2i",)),
}
NEGATIVE_DEFAULT = "低质量，模糊，变形，静止画面，字幕，水印，过曝，畸形的手指，杂乱背景"


def _size_for(model: ModelDef, resolution: str, ratio: str) -> tuple[int, int]:
    w, h = model.sizes.get(resolution) or next(iter(model.sizes.values()))
    if ratio == "9:16":
        w, h = h, w
    elif ratio == "1:1":
        side = (min(w, h) // 16) * 16
        w = h = side
    return w, h


class Engine:
    def __init__(self, allowed: list[str], device: str = "cuda:0", offload: bool = False, workdir: Path | None = None, low_vram: bool = False) -> None:
        self.allowed = [key for key in allowed if key in MODELS]
        self.device = device
        self.offload = offload
        self.low_vram = low_vram  # text encoder stays on the CPU (small cards, e.g. 11 GB)
        self.workdir = Path(workdir or tempfile.mkdtemp(prefix="chatvideo-worker-"))
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.jobs: dict[str, dict[str, Any]] = {}
        self.queue: "queue.Queue[str]" = queue.Queue()
        self.loaded_key: str | None = None
        self.pipe = None
        self.extra: dict[str, Any] = {}
        # Free GPU memory after this many idle seconds (0 keeps the model loaded); the card is shared.
        self.idle_unload = float(os.environ.get("CHATVIDEO_WORKER_IDLE_UNLOAD") or 600)
        self._thread = threading.Thread(target=self._loop, daemon=True, name="worker-loop")
        self._thread.start()

    # -------------------------------------------------------------- loading
    def unload(self) -> None:
        if self.pipe is None:
            return
        import gc

        import torch

        log.info("idle: unloading %s", self.loaded_key)
        self.pipe, self.extra, self.loaded_key = None, {}, None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    def _dtype(self):
        import torch

        return torch.bfloat16 if self._native_bf16() else torch.float16

    def _native_bf16(self) -> bool:
        # Turing (sm_75) and older report bf16 "supported" but only emulate it.
        import torch

        if not torch.cuda.is_available():
            return False
        return torch.cuda.get_device_capability(torch.device(self.device))[0] >= 8

    def _load(self, key: str):
        if self.loaded_key == key and self.pipe is not None:
            return self.pipe
        import gc

        import torch

        self.pipe, self.extra, self.loaded_key = None, {}, None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        spec = MODELS[key]
        dtype = self._dtype()
        from chatvideo.worker.pull import local_path

        source = str(local_path(spec.repo)) if (local_path(spec.repo) / "model_index.json").exists() else spec.repo
        log.info("loading %s (%s) as %s", key, source, dtype)
        if spec.kind.startswith("wan"):
            from diffusers import AutoencoderKLWan, WanImageToVideoPipeline, WanPipeline

            vae = AutoencoderKLWan.from_pretrained(source, subfolder="vae", torch_dtype=torch.float32)
            cls = WanImageToVideoPipeline if spec.kind == "wan-i2v" else WanPipeline
            pipe = cls.from_pretrained(source, vae=vae, torch_dtype=dtype)
            if spec.kind == "wan-ti2v":
                try:
                    self.extra["i2v"] = WanImageToVideoPipeline.from_pipe(pipe)
                except Exception as exc:  # pragma: no cover - depends on diffusers version
                    log.warning("TI2V image pipeline unavailable: %s", exc)
        elif spec.kind == "qwen-image":
            from diffusers import QwenImagePipeline

            pipe = QwenImagePipeline.from_pretrained(source, torch_dtype=dtype)
        elif spec.kind == "qwen-edit":
            from diffusers import QwenImageEditPlusPipeline

            pipe = QwenImageEditPlusPipeline.from_pretrained(source, torch_dtype=dtype)
        else:
            raise ValueError(f"unknown model kind {spec.kind}")
        if self.low_vram and spec.kind.startswith("wan"):
            # UMT5-XXL alone needs ~11 GB in half precision: encode prompts on the CPU instead.
            self.extra["text_encoder"] = pipe.text_encoder.to("cpu", torch.float32)
            pipe.text_encoder = None
            pipe.to(self.device)
        elif self.offload:
            pipe.enable_model_cpu_offload(device=self.device)
            for other in self.extra.values():
                other.enable_model_cpu_offload(device=self.device)
        else:
            pipe.to(self.device)
        if hasattr(pipe, "vae") and hasattr(pipe.vae, "enable_tiling"):
            try:
                pipe.vae.enable_tiling()
            except Exception:
                pass
        self.pipe, self.loaded_key = pipe, key
        return pipe

    # ----------------------------------------------------------------- jobs
    def submit(self, body: dict[str, Any]) -> dict[str, Any]:
        key = body.get("model")
        if key not in self.allowed:
            raise HTTPException(400, f"model not served here: {key}")
        if body.get("capability") not in MODELS[key].capabilities:
            raise HTTPException(400, f"{key} does not do {body.get('capability')}")
        job_id = uuid.uuid4().hex[:12]
        self.jobs[job_id] = {"id": job_id, "status": "queued", "progress": 0.0, "created": time.time(), "body": body}
        self.queue.put(job_id)
        return {"id": job_id, "status": "queued", "position": self.queue.qsize()}

    def view(self, job_id: str) -> dict[str, Any]:
        job = self.jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "no such job")
        return {key: value for key, value in job.items() if key not in ("body", "path")}

    def _loop(self) -> None:
        while True:
            try:
                job_id = self.queue.get(timeout=self.idle_unload or None)
            except queue.Empty:
                self.unload()
                continue
            job = self.jobs.get(job_id)
            if job is None or job["status"] == "cancelled":
                continue
            job.update(status="running", started=time.time())
            try:
                path, kind = self._run(job)
                job.update(status="succeeded", progress=1.0, path=str(path), kind=kind, ext=path.suffix, seconds=round(time.time() - job["started"], 1))
            except Exception as exc:
                log.error("job %s failed: %s", job_id, traceback.format_exc())
                job.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:800])
            job.pop("body", None)

    def _image(self, b64: str):
        from PIL import Image

        return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")

    def _run(self, job: dict[str, Any]) -> tuple[Path, str]:
        import torch

        body = job["body"]
        key, cap = body["model"], body["capability"]
        spec = MODELS[key]
        params = body.get("params") or {}
        images = body.get("images") or {}
        prompt = body.get("prompt") or ""
        steps = int(params.get("steps") or 30)
        seed = params.get("seed")
        generator = torch.Generator(device="cpu").manual_seed(int(seed)) if str(seed or "").strip().lstrip("-").isdigit() else None
        pipe = self._load(key)
        total = steps

        def on_step(pipeline, step, timestep, kwargs):
            job["progress"] = round(min(0.98, (step + 1) / total), 3)
            if job.get("status") == "cancelled":
                pipeline._interrupt = True
            return kwargs

        out = self.workdir / f"{job['id']}"
        if spec.kind in ("qwen-image", "qwen-edit"):
            kwargs: dict[str, Any] = {"prompt": prompt, "num_inference_steps": steps, "generator": generator, "callback_on_step_end": on_step}
            if spec.kind == "qwen-edit":
                kwargs["image"] = [self._image(b64) for role, b64 in images.items() if role in ("image", "reference")]
            else:
                w, h = {"16:9": (1664, 928), "9:16": (928, 1664), "1:1": (1328, 1328)}.get(str(params.get("ratio") or "16:9"), (1328, 1328))
                kwargs.update(width=w, height=h, negative_prompt=params.get("negative_prompt") or " ")
            result = pipe(**kwargs).images[0]
            path = out.with_suffix(".png")
            result.save(path)
            return path, "image"

        from diffusers.utils import export_to_video

        w, h = _size_for(spec, str(params.get("resolution") or "480p"), str(params.get("ratio") or "16:9"))
        seconds = float(params.get("duration") or 5)
        frames = min(spec.max_frames, int(seconds * spec.fps) // 4 * 4 + 1)
        kwargs = {
            "prompt": prompt, "negative_prompt": params.get("negative_prompt") or NEGATIVE_DEFAULT,
            "height": h, "width": w, "num_frames": frames, "num_inference_steps": steps,
            "guidance_scale": float(params.get("guidance_scale") or 5.0), "generator": generator, "callback_on_step_end": on_step,
        }
        if "text_encoder" in self.extra:
            import torch as _torch

            pipe.text_encoder = self.extra["text_encoder"]
            try:
                pos, neg = pipe.encode_prompt(prompt=kwargs.pop("prompt"), negative_prompt=kwargs.pop("negative_prompt"), do_classifier_free_guidance=True, device=_torch.device("cpu"), dtype=_torch.float32)
            finally:
                pipe.text_encoder = None
            dtype = pipe.transformer.dtype
            kwargs["prompt_embeds"] = pos.to(self.device, dtype)
            kwargs["negative_prompt_embeds"] = neg.to(self.device, dtype)
        runner = pipe
        if cap in ("i2v", "flf2v"):
            first = self._image(images["first_frame"]).resize((w, h))
            kwargs["image"] = first
            if cap == "flf2v":
                kwargs["last_image"] = self._image(images["last_frame"]).resize((w, h))
            if spec.kind == "wan-ti2v":
                runner = self.extra.get("i2v")
                if runner is None:
                    raise RuntimeError("this diffusers build cannot run TI2V image-to-video")
        frames_out = runner(**kwargs).frames[0]
        path = out.with_suffix(".mp4")
        export_to_video(frames_out, str(path), fps=spec.fps)
        return path, "video"

    def info(self) -> dict[str, Any]:
        gpu = {}
        try:
            import torch

            if torch.cuda.is_available():
                props = torch.cuda.get_device_properties(torch.device(self.device))
                free, total = torch.cuda.mem_get_info(torch.device(self.device))
                gpu = {"name": props.name, "total_gb": round(total / 2**30, 1), "free_gb": round(free / 2**30, 1), "bf16": self._native_bf16()}
        except Exception as exc:
            gpu = {"error": str(exc)}
        busy = sum(1 for job in self.jobs.values() if job["status"] in ("queued", "running"))
        return {"models": {key: {"capabilities": list(MODELS[key].capabilities), "repo": MODELS[key].repo} for key in self.allowed}, "loaded": self.loaded_key, "queue": busy, "gpu": gpu, "offload": self.offload, "low_vram": self.low_vram}


def create_worker_app(models: list[str], device: str = "cuda:0", offload: bool = False, low_vram: bool = False) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    engine = Engine(models, device=device, offload=offload, low_vram=low_vram, workdir=Path(os.environ.get("CHATVIDEO_WORKER_DIR") or tempfile.gettempdir()) / "chatvideo-worker")
    token = os.environ.get("CHATVIDEO_WORKER_TOKEN")
    app = FastAPI(title="ChatVideo worker", docs_url=None, redoc_url=None)

    def check(request: Request) -> None:
        if token and request.headers.get("authorization") != f"Bearer {token}":
            raise HTTPException(401, "bad token")

    @app.get("/v1/info")
    async def info(request: Request):
        check(request)
        return engine.info()

    @app.post("/v1/jobs")
    async def submit(request: Request):
        check(request)
        return engine.submit(await request.json())

    @app.get("/v1/jobs/{job_id}")
    async def status(job_id: str, request: Request):
        check(request)
        return engine.view(job_id)

    @app.get("/v1/jobs/{job_id}/file")
    async def file(job_id: str, request: Request):
        check(request)
        job = engine.jobs.get(job_id)
        if job is None or job.get("status") != "succeeded":
            raise HTTPException(404, "not ready")
        return FileResponse(job["path"])

    @app.delete("/v1/jobs/{job_id}")
    async def cancel(job_id: str, request: Request):
        check(request)
        job = engine.jobs.get(job_id)
        if job and job["status"] in ("queued", "running"):
            job["status"] = "cancelled"
        return {"ok": True}

    return app
