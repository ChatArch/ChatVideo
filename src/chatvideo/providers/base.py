"""Provider adapter interface.

Every adapter turns a job into upstream calls and nothing else: ``submit``
starts the work (returning either finished outputs or an upstream task id),
``poll`` asks for the state of an upstream task. Downloading, storing files,
thumbnails, costs and retries are the job runner's business.
"""

from __future__ import annotations

import base64
import json
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from chatvideo.media import mime_for


class ProviderError(RuntimeError):
    """An upstream failure; ``kind`` is one of auth, quota, entitlement, invalid, upstream, network."""

    def __init__(self, message: str, kind: str = "upstream", status: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.status = status


@dataclass
class InputFile:
    asset_id: str
    role: str  # first_frame, last_frame, reference
    path: Path
    mime: str

    def data_url(self) -> str:
        return f"data:{self.mime};base64,{self.b64()}"

    def b64(self) -> str:
        return base64.b64encode(self.path.read_bytes()).decode("ascii")


@dataclass
class JobContext:
    job_id: str
    capability: str
    model: str  # upstream model id
    params: dict[str, Any]
    inputs: list[InputFile] = field(default_factory=list)
    upstream_id: str | None = None
    workdir: Path | None = None

    def input(self, *roles: str) -> InputFile | None:
        for role in roles:
            for item in self.inputs:
                if item.role == role:
                    return item
        return None

    def inputs_with(self, role: str) -> list[InputFile]:
        return [item for item in self.inputs if item.role == role]

    @property
    def prompt(self) -> str:
        return str(self.params.get("prompt") or "").strip()


@dataclass
class Output:
    kind: str  # video
    url: str | None = None
    path: Path | None = None
    data: bytes | None = None
    ext: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Result:
    """Outcome of submit/poll. status: running | succeeded | failed."""

    status: str
    upstream_id: str | None = None
    outputs: list[Output] = field(default_factory=list)
    progress: float | None = None
    error: str | None = None
    error_kind: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    poll_after: float = 5.0


class Provider:
    id = "base"
    label = "base"
    paid = True

    def __init__(self, settings) -> None:
        self.settings = settings

    def configured(self) -> bool:
        return False

    def submit(self, ctx: JobContext) -> Result:  # pragma: no cover - interface
        raise NotImplementedError

    def poll(self, ctx: JobContext) -> Result:
        return Result(status="failed", error="this provider has no asynchronous tasks")

    def cancel(self, ctx: JobContext) -> None:
        return None


def http_json(method: str, url: str, *, headers: dict[str, str] | None = None, body: Any = None, timeout: float = 120) -> Any:
    data = None
    hdrs = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    authorization = hdrs.pop("Authorization", None)
    request = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    if authorization:
        # A redirect target must not receive the API key.
        request.add_unredirected_header("Authorization", authorization)
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=ssl.create_default_context()) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        # Error bodies sometimes repeat credentials, prompts or uploaded files.
        # ProviderError is persisted to the job and displayed in the browser.
        exc.close()
        kind = {401: "auth", 403: "entitlement", 402: "quota", 429: "quota", 400: "invalid", 404: "entitlement"}.get(exc.code, "upstream")
        raise ProviderError(f"HTTP {exc.code} ({kind})", kind=kind, status=exc.code) from None
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise ProviderError(f"network: {type(exc).__name__}", kind="network") from None
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        raise ProviderError("non-JSON reply") from None


def download(url: str, dest: Path, timeout: float = 600) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "chatvideo"})
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=ssl.create_default_context()) as resp, open(dest, "wb") as fh:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
    except urllib.error.HTTPError as exc:
        raise ProviderError(f"download HTTP {exc.code}", kind="upstream", status=exc.code) from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ProviderError(f"download failed: {exc}", kind="network") from None
    return dest


def guess_ext(url: str | None, default: str) -> str:
    if url:
        path = url.split("?", 1)[0].lower()
        for ext in (".mp4", ".mov", ".webm", ".png", ".jpg", ".jpeg", ".webp", ".mp3", ".wav"):
            if path.endswith(ext):
                return ext
    return default


__all__ = ["InputFile", "JobContext", "Output", "Provider", "ProviderError", "Result", "download", "guess_ext", "http_json", "mime_for"]
