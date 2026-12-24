"""ComfyUI bridge engine for the ChatVideo local GPU worker.

Adapts a local or LAN ComfyUI (>= 0.50.0) instance to ChatVideo's standard
worker HTTP contract without pulling PyTorch or ComfyUI into ChatVideo itself.
Supports native audio-video models (MiniMax-H3 FL2VA / Turbo, LTX-2.3 22B) as
well as Wan 2.2 TI2V-5B and I2V-A14B (20-step standard & 4-step LightX2V).
"""

from __future__ import annotations

import base64
import json
import logging
import os
import queue
import random
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import HTTPException

log = logging.getLogger("chatvideo.worker.comfy")

NEGATIVE_ANIME_SAFE = (
    "subtitles, text, watermark, blurry, 3d render, deformed hands, "
    "extra fingers, extra characters, morphing face, camera shake"
)


@dataclass(frozen=True)
class ComfyModelDef:
    kind: str  # minimax-h3 | wan22-5b | wan22-a14b | ltx23
    capabilities: tuple[str, ...]
    fps: float
    default_steps: int
    sizes: dict[str, tuple[int, int]] = field(default_factory=dict)
    turbo: bool = False
    has_audio: bool = False
    license_note: str = ""


COMFY_MODELS: dict[str, ComfyModelDef] = {
    "minimax-h3-turbo": ComfyModelDef(
        kind="minimax-h3",
        capabilities=("t2v", "i2v", "flf2v"),
        fps=24.0,
        default_steps=8,
        sizes={"480p": (864, 480), "544p": (960, 544), "720p": (1280, 720)},
        turbo=True,
        has_audio=True,
        license_note="MiniMax H3 Community License",
    ),
    "minimax-h3-fl2va": ComfyModelDef(
        kind="minimax-h3",
        capabilities=("t2v", "i2v", "flf2v"),
        fps=24.0,
        default_steps=20,
        sizes={"480p": (864, 480), "544p": (960, 544), "720p": (1280, 720)},
        turbo=False,
        has_audio=True,
        license_note="MiniMax H3 Community License",
    ),
    "wan2.2-i2v-a14b-4step": ComfyModelDef(
        kind="wan22-a14b",
        capabilities=("i2v", "flf2v"),
        fps=16.0,
        default_steps=4,
        sizes={"480p": (832, 480), "720p": (1280, 720)},
        turbo=True,
        has_audio=False,
        license_note="Apache-2.0",
    ),
    "wan2.2-i2v-a14b": ComfyModelDef(
        kind="wan22-a14b",
        capabilities=("i2v", "flf2v"),
        fps=16.0,
        default_steps=20,
        sizes={"480p": (832, 480), "720p": (1280, 720)},
        turbo=False,
        has_audio=False,
        license_note="Apache-2.0",
    ),
    "wan2.2-ti2v-5b": ComfyModelDef(
        kind="wan22-5b",
        capabilities=("t2v", "i2v"),
        fps=24.0,
        default_steps=20,
        sizes={"480p": (832, 480), "720p": (1280, 704)},
        turbo=False,
        has_audio=False,
        license_note="Apache-2.0",
    ),
    "ltx-2.3-22b": ComfyModelDef(
        kind="ltx23",
        capabilities=("t2v", "i2v"),
        fps=24.0,
        default_steps=8,
        sizes={"480p": (832, 448), "720p": (1280, 704)},
        turbo=True,
        has_audio=True,
        license_note="LTX Community License",
    ),
}


def _align(value: int, mult: int) -> int:
    return max(mult, (int(value) // mult) * mult)


def _dims_for(spec: ComfyModelDef, resolution: str, ratio: str) -> tuple[int, int]:
    key = str(resolution or "").lower()
    w, h = spec.sizes.get(key) or next(iter(spec.sizes.values()))
    if ratio == "9:16":
        w, h = h, w
    elif ratio == "1:1":
        side = min(w, h)
        w = h = side
    elif ratio == "4:3":
        w = round(h * 4 / 3)
    elif ratio == "3:4":
        h = round(w * 4 / 3)
    mult = 32 if spec.kind == "ltx23" else 16
    return _align(w, mult), _align(h, mult)


def _frame_count(spec: ComfyModelDef, seconds: float) -> int:
    raw = max(5, round(max(1.0, min(seconds, 10.0)) * spec.fps))
    if spec.kind == "minimax-h3":
        # MiniMax-H3 latent grid: 17k + 5 at 24fps (3s -> 73, 4s -> 107).
        return raw + (5 - (raw % 17)) % 17
    if spec.kind == "ltx23":
        # LTX-2.3 latent grid: 8k + 1 at 24fps (3s -> 73, 4s -> 97).
        return max(9, ((raw - 1 + 4) // 8) * 8 + 1)
    # Wan 2.2 latent grid: 4k + 1.
    return max(9, ((raw - 1 + 2) // 4) * 4 + 1)


def _save_video_node(video_ref: list[Any], prefix: str) -> dict[str, Any]:
    # ComfyUI >= 0.50.0 COMFY_DYNAMICCOMBO_V3 uses flat dotted keys.
    return {
        "class_type": "SaveVideo",
        "inputs": {
            "video": video_ref,
            "filename_prefix": prefix,
            "format": "mp4",
            "format.codec": "h264",
        },
    }


def build_comfy_graph(
    model_key: str,
    capability: str,
    prompt: str,
    params: dict[str, Any],
    *,
    first_image: str | None = None,
    last_image: str | None = None,
    prefix: str = "chatvideo/job",
) -> dict[str, Any]:
    """Build a ComfyUI v0.50.0 API prompt graph for one verified open-weight model."""
    spec = COMFY_MODELS[model_key]
    w, h = _dims_for(spec, str(params.get("resolution") or "480p"), str(params.get("ratio") or "16:9"))
    seconds = float(params.get("duration") or (4 if spec.kind == "minimax-h3" else 3))
    length = _frame_count(spec, seconds)
    seed_raw = str(params.get("seed") or "").strip()
    seed = int(seed_raw) if seed_raw.lstrip("-").isdigit() else random.randint(1, 2**31 - 1)
    steps = int(params.get("steps") or spec.default_steps)
    neg = str(params.get("negative_prompt") or NEGATIVE_ANIME_SAFE)

    if spec.kind == "minimax-h3":
        g: dict[str, Any] = {
            "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "minimax_h3_fl2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
            "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "type": "minimax", "device": "default"}},
            "3": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_fp16.safetensors"}},
            "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
        }
        model_ref: list[Any] = ["1", 0]
        if spec.turbo:
            g["6"] = {
                "class_type": "LoraLoaderModelOnly",
                "inputs": {
                    "model": ["1", 0],
                    "lora_name": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
                    "strength_model": 1.0,
                },
            }
            model_ref = ["6", 0]
        h3_inputs: dict[str, Any] = {
            "clip": ["2", 0],
            "vae": ["3", 0],
            "prompt": prompt,
            "width": w,
            "height": h,
            "length": length,
        }
        if first_image:
            g["5"] = {"class_type": "LoadImage", "inputs": {"image": first_image}}
            h3_inputs["first_frame"] = ["5", 0]
        if last_image:
            g["17"] = {"class_type": "LoadImage", "inputs": {"image": last_image}}
            h3_inputs["last_frame"] = ["17", 0]
        g["7"] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": h3_inputs}
        g["8"] = {"class_type": "BasicGuider", "inputs": {"model": model_ref, "conditioning": ["7", 0]}}
        g["9"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}}
        g["10"] = {"class_type": "BasicScheduler", "inputs": {"model": model_ref, "scheduler": "simple", "steps": steps, "denoise": 1.0}}
        g["11"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}}
        g["12"] = {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {"noise": ["11", 0], "guider": ["8", 0], "sampler": ["9", 0], "sigmas": ["10", 0], "latent_image": ["7", 1]},
        }
        g["13"] = {"class_type": "VAEDecode", "inputs": {"samples": ["12", 0], "vae": ["3", 0]}}
        g["14"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["12", 0], "vae": ["4", 0]}}
        g["15"] = {"class_type": "CreateVideo", "inputs": {"images": ["13", 0], "audio": ["14", 0], "fps": 24.0}}
        g["16"] = _save_video_node(["15", 0], prefix)
        return g

    if spec.kind == "wan22-5b":
        cfg = float(params.get("guidance_scale") or 5.0)
        g = {
            "1": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
            "2": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
            "3": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": "default"}},
            "4": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["3", 0], "shift": 8.0}},
            "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": prompt}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": neg}},
        }
        lat_inputs: dict[str, Any] = {"vae": ["2", 0], "width": w, "height": h, "length": length, "batch_size": 1}
        if first_image:
            g["7"] = {"class_type": "LoadImage", "inputs": {"image": first_image}}
            lat_inputs["start_image"] = ["7", 0]
        g["8"] = {"class_type": "Wan22ImageToVideoLatent", "inputs": lat_inputs}
        g["9"] = {
            "class_type": "KSampler",
            "inputs": {
                "model": ["4", 0], "seed": seed, "steps": steps, "cfg": cfg,
                "sampler_name": "uni_pc", "scheduler": "simple",
                "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["8", 0], "denoise": 1.0,
            },
        }
        g["10"] = {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["2", 0]}}
        g["11"] = {"class_type": "CreateVideo", "inputs": {"images": ["10", 0], "fps": 24.0}}
        g["12"] = _save_video_node(["11", 0], prefix)
        return g

    if spec.kind == "wan22-a14b":
        lightning = spec.turbo
        split = max(1, steps // 2)
        cfg = 1.0 if lightning else float(params.get("guidance_scale") or 3.5)
        g = {
            "1": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
            "2": {"class_type": "VAELoader", "inputs": {"vae_name": "wan_2.1_vae.safetensors"}},
            "3": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors", "weight_dtype": "default"}},
            "4": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors", "weight_dtype": "default"}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": prompt}},
            "8": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 0], "text": neg}},
        }
        if first_image:
            g["9"] = {"class_type": "LoadImage", "inputs": {"image": first_image}}
        if capability == "flf2v" and last_image:
            g["18"] = {"class_type": "LoadImage", "inputs": {"image": last_image}}
            g["10"] = {
                "class_type": "WanFirstLastFrameToVideo",
                "inputs": {
                    "positive": ["7", 0], "negative": ["8", 0], "vae": ["2", 0],
                    "width": w, "height": h, "length": length, "batch_size": 1,
                    **({"start_image": ["9", 0]} if first_image else {}),
                    "end_image": ["18", 0],
                },
            }
        else:
            g["10"] = {
                "class_type": "WanImageToVideo",
                "inputs": {
                    "positive": ["7", 0], "negative": ["8", 0], "vae": ["2", 0],
                    "width": w, "height": h, "length": length, "batch_size": 1,
                    **({"start_image": ["9", 0]} if first_image else {}),
                },
            }
        if lightning:
            g["5"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["3", 0], "lora_name": "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", "strength_model": 1.0}}
            g["6"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["4", 0], "lora_name": "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", "strength_model": 1.0}}
            hi_src, lo_src = ["5", 0], ["6", 0]
        else:
            hi_src, lo_src = ["3", 0], ["4", 0]
        g["11"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": hi_src, "shift": 5.0}}
        g["12"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": lo_src, "shift": 5.0}}
        g["13"] = {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "model": ["11", 0], "add_noise": "enable", "noise_seed": seed,
                "steps": steps, "cfg": cfg, "sampler_name": "euler", "scheduler": "simple",
                "positive": ["10", 0], "negative": ["10", 1], "latent_image": ["10", 2],
                "start_at_step": 0, "end_at_step": split, "return_with_leftover_noise": "enable",
            },
        }
        g["14"] = {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "model": ["12", 0], "add_noise": "disable", "noise_seed": 0,
                "steps": steps, "cfg": cfg, "sampler_name": "euler", "scheduler": "simple",
                "positive": ["10", 0], "negative": ["10", 1], "latent_image": ["13", 0],
                "start_at_step": split, "end_at_step": steps, "return_with_leftover_noise": "disable",
            },
        }
        g["15"] = {"class_type": "VAEDecode", "inputs": {"samples": ["14", 0], "vae": ["2", 0]}}
        g["16"] = {"class_type": "CreateVideo", "inputs": {"images": ["15", 0], "fps": 16.0}}
        g["17"] = _save_video_node(["16", 0], prefix)
        return g

    if spec.kind == "ltx23":
        fps = 24
        g = {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "ltx-2.3-22b-dev-fp8.safetensors"}},
            "2": {"class_type": "LTXAVTextEncoderLoader", "inputs": {"text_encoder": "gemma_3_12B_it_fp4_mixed.safetensors", "ckpt_name": "ltx-2.3-22b-dev-fp8.safetensors", "device": "default"}},
            "3": {"class_type": "LTXVAudioVAELoader", "inputs": {"ckpt_name": "ltx-2.3-22b-dev-fp8.safetensors"}},
            "4": {"class_type": "LatentUpscaleModelLoader", "inputs": {"model_name": "ltx-2.3-spatial-upscaler-x2-1.1.safetensors"}},
            "5": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": "ltx-2.3-22b-distilled-lora-384.safetensors", "strength_model": 0.5}},
            "9": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
            "10": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": neg}},
            "11": {"class_type": "LTXVConditioning", "inputs": {"positive": ["9", 0], "negative": ["10", 0], "frame_rate": float(fps)}},
            "12": {"class_type": "EmptyLTXVLatentVideo", "inputs": {"width": _align(w // 2, 32), "height": _align(h // 2, 32), "length": length, "batch_size": 1}},
            "14": {"class_type": "LTXVEmptyLatentAudio", "inputs": {"audio_vae": ["3", 0], "frames_number": length, "frame_rate": fps, "batch_size": 1}},
            "16": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
            "17": {"class_type": "CFGGuider", "inputs": {"model": ["5", 0], "positive": ["11", 0], "negative": ["11", 1], "cfg": 1.0}},
            "18": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler_ancestral_cfg_pp"}},
            "19": {"class_type": "ManualSigmas", "inputs": {"sigmas": "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"}},
            "20": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["16", 0], "guider": ["17", 0], "sampler": ["18", 0], "sigmas": ["19", 0], "latent_image": ["15", 0]}},
            "21": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["20", 0]}},
            "22": {"class_type": "LTXVLatentUpsampler", "inputs": {"samples": ["21", 0], "upscale_model": ["4", 0], "vae": ["1", 2]}},
            "25": {"class_type": "LTXVCropGuides", "inputs": {"positive": ["11", 0], "negative": ["11", 1], "latent": ["21", 0]}},
            "26": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
            "27": {"class_type": "CFGGuider", "inputs": {"model": ["5", 0], "positive": ["25", 0], "negative": ["25", 1], "cfg": 1.0}},
            "28": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler_cfg_pp"}},
            "29": {"class_type": "ManualSigmas", "inputs": {"sigmas": "0.85, 0.7250, 0.4219, 0.0"}},
            "30": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["26", 0], "guider": ["27", 0], "sampler": ["28", 0], "sigmas": ["29", 0], "latent_image": ["24", 0]}},
            "31": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["30", 0]}},
            "32": {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["31", 0], "vae": ["1", 2], "tile_size": 768, "overlap": 64, "temporal_size": 4096, "temporal_overlap": 4}},
            "33": {"class_type": "LTXVAudioVAEDecode", "inputs": {"samples": ["31", 1], "audio_vae": ["3", 0]}},
            "34": {"class_type": "CreateVideo", "inputs": {"images": ["32", 0], "audio": ["33", 0], "fps": float(fps)}},
            "35": _save_video_node(["34", 0], prefix),
        }
        if first_image:
            g["6"] = {"class_type": "LoadImage", "inputs": {"image": first_image}}
            g["7"] = {
                "class_type": "ResizeImageMaskNode",
                "inputs": {
                    "input": ["6", 0],
                    "resize_type": "scale dimensions",
                    "resize_type.width": w,
                    "resize_type.height": h,
                    "resize_type.crop": "center",
                    "scale_method": "lanczos",
                },
            }
            g["8"] = {"class_type": "LTXVPreprocess", "inputs": {"image": ["7", 0], "img_compression": 18}}
            g["13"] = {"class_type": "LTXVImgToVideoInplace", "inputs": {"vae": ["1", 2], "image": ["8", 0], "latent": ["12", 0], "strength": 0.7, "bypass": False}}
            g["15"] = {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": ["13", 0], "audio_latent": ["14", 0]}}
            g["23"] = {"class_type": "LTXVImgToVideoInplace", "inputs": {"vae": ["1", 2], "image": ["8", 0], "latent": ["22", 0], "strength": 1.0, "bypass": False}}
            g["24"] = {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": ["23", 0], "audio_latent": ["21", 1]}}
        else:
            g["15"] = {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": ["12", 0], "audio_latent": ["14", 0]}}
            g["24"] = {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": ["22", 0], "audio_latent": ["21", 1]}}
        return g

    raise ValueError(f"unsupported comfy model kind: {spec.kind}")


class ComfyEngine:
    """Queue-based worker engine forwarding jobs to a ComfyUI HTTP API."""

    def __init__(self, allowed: list[str], comfy_url: str = "http://127.0.0.1:8188", workdir: Path | None = None, *, poll_interval: float = 1.5) -> None:
        self.allowed = [key for key in allowed if key in COMFY_MODELS]
        self.comfy_url = comfy_url.rstrip("/")
        self.workdir = Path(workdir or Path(os.environ.get("CHATARCH_HOME") or Path.home() / ".chatarch") / "chatvideo" / "worker")
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.poll_interval = poll_interval
        self.jobs: dict[str, dict[str, Any]] = {}
        self.queue: "queue.Queue[str]" = queue.Queue()
        self.loaded_key: str | None = None
        self.idle_unload = float(os.environ.get("CHATVIDEO_WORKER_IDLE_UNLOAD") or 600)
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._thread = threading.Thread(target=self._loop, daemon=True, name="comfy-worker-loop")
        self._thread.start()

    # -------------------------------------------------------- ComfyUI HTTP
    def _request(self, method: str, path: str, *, json_body: dict | None = None, raw_body: bytes | None = None, content_type: str | None = None, timeout: float = 60.0) -> bytes:
        headers: dict[str, str] = {}
        data = raw_body
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif content_type:
            headers["Content-Type"] = content_type
        req = urllib.request.Request(f"{self.comfy_url}{path}", data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"ComfyUI {method} {path} HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"ComfyUI unreachable at {self.comfy_url}: {exc.reason}") from exc

    def _upload_image(self, filename: str, raw: bytes) -> str:
        boundary = f"----chatvideo-{uuid.uuid4().hex}"
        parts = [
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'.encode(),
            b"Content-Type: image/png\r\n\r\n",
            raw,
            b"\r\n",
            f"--{boundary}\r\n".encode(),
            b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n',
            f"--{boundary}--\r\n".encode(),
        ]
        payload = b"".join(parts)
        res = json.loads(
            self._request("POST", "/upload/image", raw_body=payload, content_type=f"multipart/form-data; boundary={boundary}", timeout=60.0)
        )
        return str(res.get("name") or filename)

    def unload(self) -> None:
        if not self.loaded_key:
            return
        try:
            self._request("POST", "/free", json_body={"unload_models": True, "free_memory": True}, timeout=15.0)
        except Exception as exc:
            log.debug("comfy /free skipped: %s", exc)
        self.loaded_key = None

    # --------------------------------------------------------- worker API
    def submit(self, body: dict[str, Any]) -> dict[str, Any]:
        key = body.get("model")
        if key not in self.allowed:
            raise HTTPException(400, f"model not served here: {key}")
        cap = body.get("capability")
        if cap not in COMFY_MODELS[key].capabilities:
            raise HTTPException(400, f"{key} does not do {cap}")
        job_id = uuid.uuid4().hex[:12]
        self.jobs[job_id] = {"id": job_id, "status": "queued", "progress": 0.0, "created": time.time(), "body": body}
        self.queue.put(job_id)
        return {"id": job_id, "status": "queued", "position": self.queue.qsize()}

    def view(self, job_id: str) -> dict[str, Any]:
        job = self.jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "no such job")
        return {k: v for k, v in job.items() if k not in ("body", "path", "comfy_prompt_id")}

    def cancel(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if not job or job["status"] not in ("queued", "running"):
            return
        was_running = job["status"] == "running"
        job["status"] = "cancelled"
        if was_running:
            try:
                self._request("POST", "/interrupt", json_body={}, timeout=5.0)
            except Exception:
                pass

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
            job.update(status="running", started=time.time(), progress=0.05)
            try:
                path = self._run(job)
                if job["status"] != "cancelled":
                    job.update(
                        status="succeeded",
                        progress=1.0,
                        path=str(path),
                        kind="video",
                        ext=path.suffix or ".mp4",
                        seconds=round(time.time() - job["started"], 1),
                    )
            except Exception as exc:
                if job["status"] != "cancelled":
                    log.error("comfy job %s failed: %s", job_id, traceback.format_exc())
                    job.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:800])
            job.pop("body", None)

    def _run(self, job: dict[str, Any]) -> Path:
        body = job["body"]
        key = body["model"]
        cap = body["capability"]
        params = body.get("params") or {}
        images = body.get("images") or {}
        prompt = str(body.get("prompt") or "")

        if self.loaded_key and self.loaded_key != key:
            self.unload()

        first_name = None
        last_name = None
        if cap in ("i2v", "flf2v") and images.get("first_frame"):
            first_name = self._upload_image(f"cv_{job['id']}_first.png", base64.b64decode(images["first_frame"]))
        if cap == "flf2v" and images.get("last_frame"):
            last_name = self._upload_image(f"cv_{job['id']}_last.png", base64.b64decode(images["last_frame"]))

        graph = build_comfy_graph(
            key,
            cap,
            prompt,
            params,
            first_image=first_name,
            last_image=last_name,
            prefix=f"chatvideo/{job['id']}",
        )
        res = json.loads(self._request("POST", "/prompt", json_body={"prompt": graph}, timeout=60.0))
        prompt_id = str(res["prompt_id"])
        job["comfy_prompt_id"] = prompt_id
        self.loaded_key = key

        entry = None
        while True:
            if job.get("status") == "cancelled":
                raise RuntimeError("cancelled")
            hist = json.loads(self._request("GET", f"/history/{prompt_id}", timeout=30.0))
            if prompt_id in hist:
                cand = hist[prompt_id]
                st = cand.get("status") or {}
                if st.get("completed") or st.get("status_str") in ("success", "error"):
                    entry = cand
                    break
            job["progress"] = min(0.95, round(float(job.get("progress") or 0.05) + 0.02, 3))
            time.sleep(self.poll_interval)

        st_info = entry.get("status") or {}
        if st_info.get("status_str") == "error":
            raise RuntimeError(f"ComfyUI execution error: {json.dumps(st_info.get('messages') or [], ensure_ascii=False)[:600]}")

        item = None
        for node_out in (entry.get("outputs") or {}).values():
            for bucket in ("videos", "images", "gifs"):
                for found in node_out.get(bucket) or []:
                    if found.get("filename"):
                        item = found
                        break
                if item:
                    break
            if item:
                break
        if not item:
            raise RuntimeError("ComfyUI finished without video output")

        qs = urllib.parse.urlencode({
            "filename": item["filename"],
            "subfolder": item.get("subfolder") or "",
            "type": item.get("type") or "output",
        })
        video_bytes = self._request("GET", f"/view?{qs}", timeout=300.0)
        ext = Path(item["filename"]).suffix or ".mp4"
        out_path = self.workdir / f"{job['id']}{ext}"
        out_path.write_bytes(video_bytes)
        return out_path

    def info(self) -> dict[str, Any]:
        gpu: dict[str, Any] = {}
        try:
            stats = json.loads(self._request("GET", "/system_stats", timeout=5.0))
            devs = stats.get("devices") or []
            if devs:
                d0 = devs[0]
                gpu = {
                    "name": d0.get("name"),
                    "total_gb": round(float(d0.get("vram_total") or 0) / 2**30, 1),
                    "free_gb": round(float(d0.get("vram_free") or 0) / 2**30, 1),
                    "comfyui_version": (stats.get("system") or {}).get("comfyui_version"),
                }
        except Exception as exc:
            gpu = {"error": str(exc)}
        busy = sum(1 for j in self.jobs.values() if j["status"] in ("queued", "running"))
        return {
            "backend": "comfy",
            "comfy_url": self.comfy_url,
            "models": {
                k: {
                    "capabilities": list(COMFY_MODELS[k].capabilities),
                    "fps": COMFY_MODELS[k].fps,
                    "has_audio": COMFY_MODELS[k].has_audio,
                    "license": COMFY_MODELS[k].license_note,
                }
                for k in self.allowed
            },
            "loaded": self.loaded_key,
            "queue": busy,
            "gpu": gpu,
        }
