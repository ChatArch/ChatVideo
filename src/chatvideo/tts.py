"""Narration through ChatVoice's public speech API (POST /v1/audio/speech)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


class TTSError(RuntimeError):
    pass


class ChatVoiceTTS:
    def __init__(self, base_url: str | None, token: str | None, timeout: float = 120) -> None:
        self.base = (base_url or "").rstrip("/")
        self.token = token
        self.timeout = timeout
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @property
    def configured(self) -> bool:
        return bool(self.base and self.token)

    def _request(self, path: str, payload: dict[str, Any] | None = None) -> tuple[bytes, Any]:
        if not self.configured:
            raise TTSError("ChatVoice 配音未配置（CHATVIDEO_CHATVOICE_API_KEY）")
        headers = {"Authorization": f"Bearer {self.token}"}
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with self._opener.open(request, timeout=self.timeout) as resp:
                return resp.read(), resp.headers
        except urllib.error.HTTPError as exc:
            raise TTSError(f"ChatVoice HTTP {exc.code}: {exc.read()[:200].decode('utf-8', 'replace')}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TTSError(f"ChatVoice 不可达：{exc}") from None

    def voices(self) -> list[dict[str, Any]]:
        raw, _ = self._request("/v1/voices")
        data = json.loads(raw or b"{}")
        items = data.get("data") or data.get("voices") or []
        return [item for item in items if isinstance(item, dict)]

    def synthesize(self, text: str, voice: str, out: Path, model: str | None = None) -> Path:
        payload: dict[str, Any] = {"input": text, "voice": voice, "response_format": out.suffix.lstrip(".") or "mp3"}
        if model:
            payload["model"] = model
        audio, _ = self._request("/v1/audio/speech", payload)
        if len(audio) < 100:
            raise TTSError("ChatVoice 返回的音频为空")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(audio)
        return out
