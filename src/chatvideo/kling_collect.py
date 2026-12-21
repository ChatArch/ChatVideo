"""Collect existing personal Kling video tasks without touching the server job queue."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from chatvideo.media import ffmpeg_bin


class CollectionError(Exception):
    """Only local, fixed messages may be exposed to callers."""


def parse_tasks(values: tuple[str, ...], manifest: Path | None) -> dict[str, str]:
    """Validate every task before the first external call. Keep duplicate JSON keys visible."""
    if bool(values) == bool(manifest):
        raise ValueError("Supply generation IDs or --manifest, not both.")
    if manifest:
        class Pairs(list):
            pass

        try:
            pairs = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=Pairs)
        except (ValueError, OSError, RecursionError):
            raise ValueError("Cannot read the UTF-8 JSON manifest.") from None
        if not isinstance(pairs, Pairs) or not pairs:
            raise ValueError("Use a nonempty JSON object mapping shot names to generation IDs.")
    else:
        pairs = []
        for value in values:
            name, sep, gid = value.partition("=")
            if not sep:
                gid = name
                name = "task-" + hashlib.sha256(gid.encode()).hexdigest()[:16]
            pairs.append((name, gid))

    tasks = {}
    names = set()
    for name, gid in pairs:
        if not re.fullmatch(r"[\w][\w-]{0,63}", name) or name.casefold() in names:
            raise ValueError("Use unique shot names of 1–64 letters, digits, underscores or hyphens.")
        if not isinstance(gid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,255}", gid):
            raise ValueError("Expected a generation ID, not a URL, option or path.")
        names.add(name.casefold())
        tasks[name] = gid
    return tasks


def _query(binary: str, gid: str, poll: int, output: Path | None, strict: bool) -> tuple[list, list]:
    # The official CLI may expose URLs and credentials in either stream. Never forward them.
    cmd = [binary, "query_tasks", gid, "--quiet"]
    if poll:
        cmd.append(f"--poll={poll}")
    if output:
        cmd.extend(["--output", str(output)])
        if strict:
            cmd.append("--no-watermark")
    proc = subprocess.run(cmd, env={**os.environ, "KLING_NONINTERACTIVE": "1"},
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=poll + (150 if output else 30), check=False)
    response = json.loads(proc.stdout)
    body = response.get("body")
    if not isinstance(body, dict):
        raise CollectionError("query_failed")
    if body.get("timedOut") is True:
        raise CollectionError("timeout")
    if proc.returncode or response.get("ok") is not True:
        raise CollectionError("download_failed" if "downloadError" in body else "query_failed")
    result = body
    if "generations" in body:
        generation, = body["generations"]
        if generation["generationId"] != gid:
            raise CollectionError("wrong_generation")
        result = generation["result"]
    if result.get("generationId", result.get("generation_id", gid)) != gid:
        raise CollectionError("wrong_generation")
    status = result["status"].lower()
    if status in {"submitted", "pending", "queuing", "queueing", "processing", "running"}:
        raise CollectionError("pending")
    if status not in {"succeed", "succeeded", "success", "completed"}:
        raise CollectionError("incomplete_task")
    works = result["works"]
    if not isinstance(works, list) or not works or "download" in result:
        raise CollectionError("invalid_works")
    # --no-watermark by itself silently falls back to the ordinary video URL.
    if strict and not all(isinstance(w.get("urlWithoutWatermark"), str)
                          and w["urlWithoutWatermark"].lower().startswith("https://") for w in works):
        raise CollectionError("no_watermark_unavailable")
    return works, body.get("downloaded", [])


def _digest(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise CollectionError("invalid_file")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return {"bytes": path.stat().st_size, "sha256": h.hexdigest()}


def _video(path: Path) -> None:
    # A successful download might be an expired-link HTML page or an audio attachment.
    cmd = [ffmpeg_bin(), "-nostdin", "-v", "error", "-xerror", "-threads", "1",
           "-protocol_whitelist", "file", "-f", "mov", "-i", str(path), "-map", "0:v:0",
           "-frames:v", "1", "-abort_on", "empty_output", "-f", "null", "-"]
    if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode:
        raise CollectionError("invalid_video")


def _cached(dest: Path, token: str, strict: bool) -> list:
    receipt = dest / "receipt.json"
    if dest.is_symlink() or receipt.is_symlink() or not receipt.is_file():
        raise CollectionError("output_conflict")
    data = json.loads(receipt.read_text(encoding="utf-8"))
    if data["generation_sha256"] != token or (strict and data["no_watermark"] is not True):
        raise CollectionError("output_conflict")
    files = data["files"]
    if not isinstance(files, list) or not files:
        raise CollectionError("invalid_receipt")
    for i, expected in enumerate(files, 1):
        if _digest(dest / f"{i:02}.mp4") != expected:
            raise CollectionError("checksum_mismatch")
    return files


def _collect_one(binary: str, gid: str, dest: Path, poll: int, strict: bool) -> tuple[str, list]:
    token = hashlib.sha256(gid.encode()).hexdigest()
    if dest.exists() or dest.is_symlink():
        return "cached", _cached(dest, token, strict)
    if strict:
        # Check eligibility before requesting any files, then check again on the actual response.
        _query(binary, gid, poll, None, True)
        poll = 0
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".kling-") as tmp:
        stage = Path(tmp)
        ready = stage / "ready"
        ready.mkdir(mode=0o700)
        works, records = _query(binary, gid, poll, stage, strict)
        if not isinstance(records, list) or len(records) != len(works):
            raise CollectionError("incomplete_download")
        files = []
        for i, record in enumerate(records):
            path = Path(record["path"])
            if (record["generationId"] != gid or record["index"] != i or path.parent != stage
                    or not path.is_absolute()):
                raise CollectionError("unexpected_download")
            detail = _digest(path)
            if not detail["bytes"] or record["bytes"] != detail["bytes"]:
                raise CollectionError("invalid_size")
            _video(path)
            path.rename(ready / f"{i+1:02}.mp4")
            files.append(detail)
        receipt = {"generation_sha256": token, "no_watermark": strict, "files": files}
        (ready / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        if dest.exists() or dest.is_symlink():
            raise CollectionError("output_conflict")
        ready.rename(dest)
        return "saved", files


def collect(tasks: dict[str, str], out: Path, poll: int, strict: bool) -> dict:
    """Run a non-blocking sweep before waiting on pending tasks one at a time."""
    binary = shutil.which("kling")
    if not binary:
        raise CollectionError("Install the official Kling CLI and run kling login.")
    try:
        out = out.expanduser().resolve()
        out.mkdir(mode=0o700, parents=True, exist_ok=True)
    except (OSError, RuntimeError):
        raise CollectionError("Cannot create the collection directory.") from None
    results = {}
    for wait in ([0, poll] if poll else [0]):
        for name, gid in tasks.items():
            if wait and results[name]["status"] != "pending":
                continue
            try:
                status, files = _collect_one(binary, gid, out / name, wait, strict)
                results[name] = {
                    "status": status,
                    "files": [dict(row, path=f"{name}/{i:02}.mp4") for i, row in enumerate(files, 1)],
                }
            except CollectionError as exc:
                results[name] = {"status": str(exc)}
            except subprocess.TimeoutExpired:
                results[name] = {"status": "timeout"}
            except (OSError, RuntimeError):
                results[name] = {"status": "io_error"}
            except (ValueError, TypeError, KeyError, AttributeError):
                results[name] = {"status": "invalid_response"}
    return {"ok": all(r["status"] in ("saved", "cached") for r in results.values()), "shots": results}
