"""Curated multi-model comparison demo showcase loader.

Reads an optional external directory (`CHATVIDEO_DEMO_DIR`, defaulting to
`<CHATVIDEO_HOME>/demos`) containing `manifest.json` and referenced media
files. Keeping large MP4s outside the Python wheel allows the web UI to ship a
lightweight comparison viewer while hosting real multi-model showcases locally
or on Recall.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SAFE_ID = re.compile(r"^[a-zA-Z0-9_-]{1,128}$")
SAFE_FILE = re.compile(r"^[a-zA-Z0-9._-]{1,200}$")


def _safe_rel(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    parts = Path(value).parts
    if not parts or any(p in ("", ".", "..") or not SAFE_FILE.fullmatch(p) for p in parts):
        return None
    return "/".join(parts)


def load_showcase(demo_dir: Path) -> dict[str, Any]:
    """Load `manifest.json` from `demo_dir`, returning an empty showcase if absent."""
    manifest = demo_dir / "manifest.json"
    if not manifest.is_file():
        return {"configured": False, "title": "模型对比案例", "summary": "", "hardware": "", "updated_at": "", "cases": []}
    try:
        raw = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"configured": False, "title": "模型对比案例", "summary": "manifest.json 解析失败", "hardware": "", "updated_at": "", "cases": []}

    cases_out: list[dict[str, Any]] = []
    for case in raw.get("cases") or []:
        cid = str(case.get("id") or "")
        if not SAFE_ID.fullmatch(cid):
            continue
        inp_rel = _safe_rel(case.get("input_image"))
        clips_out: list[dict[str, Any]] = []
        for clip in case.get("clips") or []:
            vid_rel = _safe_rel(clip.get("video"))
            if not vid_rel:
                continue
            poster_rel = _safe_rel(clip.get("poster"))
            clips_out.append({
                "id": str(clip.get("id") or ""),
                "model": str(clip.get("model") or ""),
                "label": str(clip.get("label") or clip.get("model") or ""),
                "badge": str(clip.get("badge") or ""),
                "tier": str(clip.get("tier") or ""),
                "license": str(clip.get("license") or ""),
                "has_audio": bool(clip.get("has_audio")),
                "audio_desc": str(clip.get("audio_desc") or ""),
                "resolution": str(clip.get("resolution") or ""),
                "fps": clip.get("fps"),
                "duration_s": clip.get("duration_s"),
                "elapsed_s": clip.get("elapsed_s"),
                "peak_vram_gib": clip.get("peak_vram_gib"),
                "score": clip.get("score"),
                "verdict": str(clip.get("verdict") or ""),
                "pros": [str(x) for x in (clip.get("pros") or [])],
                "cons": [str(x) for x in (clip.get("cons") or [])],
                "video_url": f"/api/demos/{cid}/media/{vid_rel}",
                "poster_url": f"/api/demos/{cid}/media/{poster_rel}" if poster_rel else None,
                "_video_rel": vid_rel,
                "_poster_rel": poster_rel,
            })
        cases_out.append({
            "id": cid,
            "title": str(case.get("title") or cid),
            "subtitle": str(case.get("subtitle") or ""),
            "episode": str(case.get("episode") or ""),
            "dialogue": str(case.get("dialogue") or ""),
            "prompt": str(case.get("prompt") or ""),
            "notes": str(case.get("notes") or ""),
            "input_image_url": f"/api/demos/{cid}/media/{inp_rel}" if inp_rel else None,
            "_input_rel": inp_rel,
            "clips": clips_out,
        })

    return {
        "configured": bool(cases_out),
        "title": str(raw.get("title") or "模型对比案例"),
        "summary": str(raw.get("summary") or ""),
        "hardware": str(raw.get("hardware") or ""),
        "updated_at": str(raw.get("updated_at") or ""),
        "cases": cases_out,
    }


def public_showcase(demo_dir: Path) -> dict[str, Any]:
    """Strip internal relative paths before returning JSON to browsers."""
    data = load_showcase(demo_dir)
    for case in data["cases"]:
        case.pop("_input_rel", None)
        for clip in case["clips"]:
            clip.pop("_video_rel", None)
            clip.pop("_poster_rel", None)
    return data


def resolve_demo_media(demo_dir: Path, case_id: str, rel_path: str) -> Path | None:
    """Resolve an explicitly declared demo media file safely within `demo_dir`."""
    if not SAFE_ID.fullmatch(case_id):
        return None
    clean = _safe_rel(rel_path)
    if not clean:
        return None
    data = load_showcase(demo_dir)
    case = next((c for c in data["cases"] if c["id"] == case_id), None)
    if case is None:
        return None
    allowed = set()
    if case.get("_input_rel"):
        allowed.add(case["_input_rel"])
    for clip in case["clips"]:
        if clip.get("_video_rel"):
            allowed.add(clip["_video_rel"])
        if clip.get("_poster_rel"):
            allowed.add(clip["_poster_rel"])
    if clean not in allowed:
        return None
    try:
        root = demo_dir.resolve(strict=True)
        target = (root / clean).resolve(strict=True)
        if not target.is_relative_to(root) or not target.is_file():
            return None
        return target
    except (OSError, RuntimeError):
        return None
