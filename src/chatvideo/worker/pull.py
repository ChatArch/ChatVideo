"""Download model weights for the local worker.

Lists the files through the Hub API and transfers them with curl, from a mirror
when CHATVIDEO_HF_ENDPOINT is set (servers where the Python Hub client cannot
reach the Hub). Files land in <models_dir>/<org>--<name>/, which the worker
prefers over a Hub download.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


def models_dir() -> Path:
    return Path(os.environ.get("CHATVIDEO_MODELS_DIR") or Path.home() / ".chatarch" / "chatvideo" / "models").expanduser()


def local_path(repo: str) -> Path:
    return models_dir() / repo.replace("/", "--")


def _curl(url: str, out: Path | None = None, direct: bool = True, seconds: int = 3600) -> bytes:
    args = ["curl", "--fail", "--location", "--silent", "--show-error", "--connect-timeout", "20", "--retry", "5", "--retry-delay", "3", "--max-time", str(seconds)]
    if direct:
        args += ["--noproxy", "*"]
    if out is not None:
        args += ["--continue-at", "-", "--output", str(out)]
    args.append(url)
    proc = subprocess.run(args, capture_output=True, timeout=seconds + 120)
    if proc.returncode not in (0, 33):  # 33: range not supported on a complete file
        raise RuntimeError(f"curl {url}: {proc.stderr.decode(errors='replace')[-300:]}")
    return proc.stdout


def pull(repo: str, endpoint: str | None = None, include: tuple[str, ...] = (), log=print) -> Path:
    endpoint = (endpoint or os.environ.get("CHATVIDEO_HF_ENDPOINT") or "https://huggingface.co").rstrip("/")
    # Metadata from the Hub itself (small; through the environment's proxy if any),
    # bytes from the mirror without a proxy — the mirror rate-limits its API.
    try:
        meta = json.loads(_curl(f"https://huggingface.co/api/models/{repo}", direct=False, seconds=120))
    except RuntimeError:
        meta = json.loads(_curl(f"{endpoint}/api/models/{repo}", seconds=120))
    revision = meta.get("sha") or "main"
    files = [item["rfilename"] for item in meta.get("siblings") or []]
    if include:
        files = [name for name in files if any(name.startswith(prefix) for prefix in include)]
    target = local_path(repo)
    target.mkdir(parents=True, exist_ok=True)
    for name in files:
        dest = target / name
        if dest.exists() and dest.stat().st_size > 0 and not name.endswith((".safetensors", ".bin", ".pth")):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        log(f"↓ {name}")
        _curl(f"{endpoint}/{repo}/resolve/{revision}/{name}", out=dest)
    (target / ".chatvideo-pull.json").write_text(json.dumps({"repo": repo, "revision": revision, "files": len(files)}), encoding="utf-8")
    return target
