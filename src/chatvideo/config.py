"""Configuration.

ChatEnv owns the durable profile (``~/.chatarch/envs/ChatVideo/.env``); the
service reads the same keys from its process environment, so a systemd unit
can load the profile with ``EnvironmentFile=``. Secrets never leave the server.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # ChatEnv is optional at import time so the CLI works without it.
    from chatenv import BaseEnvConfig, EnvField
except Exception:  # pragma: no cover - exercised only without chatenv
    BaseEnvConfig = object  # type: ignore[assignment,misc]

    def EnvField(*args, **kwargs):  # type: ignore[no-redef]
        return None


class ChatVideoConfig(BaseEnvConfig):  # type: ignore[misc,valid-type]
    """ChatVideo ChatEnv configuration (one key per provider credential)."""

    _title = "ChatVideo Configuration"
    _aliases = ["chatvideo"]
    _storage_dir = "ChatVideo"

    CHATVIDEO_HOME = EnvField("CHATVIDEO_HOME", desc="Runtime root (database and media). Default ~/.chatarch/chatvideo.")
    CHATVIDEO_PUBLIC_ORIGIN = EnvField("CHATVIDEO_PUBLIC_ORIGIN", default="http://127.0.0.1:18095", desc="Browser origin trusted by ChatLogin.")
    CHATVIDEO_LOGIN_INSTANCE = EnvField("CHATVIDEO_LOGIN_INSTANCE", default="chatvideo", desc="ChatLogin managed-users instance name.")
    CHATVIDEO_ARK_API_KEY = EnvField("CHATVIDEO_ARK_API_KEY", desc="Volcengine Ark (火山方舟) API key for Seedance.", is_sensitive=True)
    CHATVIDEO_ARK_API_BASE = EnvField("CHATVIDEO_ARK_API_BASE", default="https://ark.cn-beijing.volces.com/api/v3", desc="Ark API base.")
    CHATVIDEO_DASHSCOPE_API_KEY = EnvField("CHATVIDEO_DASHSCOPE_API_KEY", desc="Alibaba Bailian / DashScope pay-as-you-go key (Wan and optional Kling video).", is_sensitive=True)
    CHATVIDEO_DASHSCOPE_API_BASE = EnvField("CHATVIDEO_DASHSCOPE_API_BASE", default="https://dashscope.aliyuncs.com/api/v1", desc="DashScope API base.")
    CHATVIDEO_KLING_API_KEY = EnvField("CHATVIDEO_KLING_API_KEY", desc="Kling API key for the versioned video endpoints.", is_sensitive=True)
    CHATVIDEO_KLING_ACCESS_KEY = EnvField("CHATVIDEO_KLING_ACCESS_KEY", desc="Compatibility alias for a single Kling API key when SECRET_KEY is empty.", is_sensitive=True)
    CHATVIDEO_KLING_SECRET_KEY = EnvField("CHATVIDEO_KLING_SECRET_KEY", desc="Legacy AK/SK only. Versioned endpoints require CHATVIDEO_KLING_API_KEY.", is_sensitive=True)
    CHATVIDEO_KLING_API_BASE = EnvField("CHATVIDEO_KLING_API_BASE", default="https://api-beijing.klingai.com", desc="Kling API base (China; global is https://api-singapore.klingai.com).")
    CHATVIDEO_MINIMAX_API_KEY = EnvField("CHATVIDEO_MINIMAX_API_KEY", desc="MiniMax API key.", is_sensitive=True)
    CHATVIDEO_MINIMAX_API_BASE = EnvField("CHATVIDEO_MINIMAX_API_BASE", default="https://api.minimaxi.com", desc="MiniMax API base.")
    CHATVIDEO_VIDU_API_KEY = EnvField("CHATVIDEO_VIDU_API_KEY", desc="ShengShu Vidu API key (reserved).", is_sensitive=True)
    CHATVIDEO_VIDU_API_BASE = EnvField("CHATVIDEO_VIDU_API_BASE", default="https://api.vidu.cn/ent/v2", desc="Vidu API base.")
    CHATVIDEO_PIXVERSE_API_KEY = EnvField("CHATVIDEO_PIXVERSE_API_KEY", desc="AIsphere PixVerse / 拍我 AI API key (reserved).", is_sensitive=True)
    CHATVIDEO_PIXVERSE_API_BASE = EnvField("CHATVIDEO_PIXVERSE_API_BASE", default="https://app-api.pixverse.ai", desc="PixVerse / 拍我 AI API base.")
    CHATVIDEO_GEMINI_API_KEY = EnvField("CHATVIDEO_GEMINI_API_KEY", desc="Gemini API key (video).", is_sensitive=True)
    CHATVIDEO_LOCAL_WORKERS = EnvField("CHATVIDEO_LOCAL_WORKERS", desc="JSON list of local GPU workers: [{id,label,url,token}].", is_sensitive=True)
    CHATVIDEO_CHATIMG_URL = EnvField("CHATVIDEO_CHATIMG_URL", desc="Optional browser link to the ChatImg workbench.")
    CHATVIDEO_CHATVOICE_WEB_URL = EnvField("CHATVIDEO_CHATVOICE_WEB_URL", desc="Optional browser link to the ChatVoice workbench. Independent of the speech API.")
    CHATVIDEO_CHATVOICE_URL = EnvField("CHATVIDEO_CHATVOICE_URL", default="https://voice.public.wzhecnu.cn", desc="ChatVoice base URL for /v1/audio/speech.")
    CHATVIDEO_CHATVOICE_API_KEY = EnvField("CHATVIDEO_CHATVOICE_API_KEY", desc="ChatVoice speech API key.", is_sensitive=True)
    CHATVIDEO_MONTHLY_BUDGET = EnvField("CHATVIDEO_MONTHLY_BUDGET", default="500", desc="Monthly spending cap for all users together (CNY).")
    CHATVIDEO_USER_MONTHLY_BUDGET = EnvField("CHATVIDEO_USER_MONTHLY_BUDGET", default="200", desc="Monthly spending cap per user (CNY).")
    CHATVIDEO_PAID_ROLES = EnvField("CHATVIDEO_PAID_ROLES", default="owner,admin", desc="Roles allowed to start paid jobs.")
    CHATVIDEO_DEMO_CHANNELS = EnvField("CHATVIDEO_DEMO_CHANNELS", default="0", desc="1 enables the free ffmpeg demo channels (tests and previews).")
    CHATVIDEO_DEMO_DIR = EnvField("CHATVIDEO_DEMO_DIR", desc="Optional directory with manifest.json and MP4s for the side-by-side model comparison demo page. Default <CHATVIDEO_HOME>/demos.")
    CHATVIDEO_FFMPEG = EnvField("CHATVIDEO_FFMPEG", desc="ffmpeg binary; default: imageio-ffmpeg's static build, then PATH.")


def _get(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().strip("'\"")


@dataclass
class Settings:
    home: Path
    origin: str
    login_instance: str
    ark_key: str | None = field(default=None, repr=False)
    ark_base: str = "https://ark.cn-beijing.volces.com/api/v3"
    dashscope_key: str | None = field(default=None, repr=False)
    dashscope_base: str = "https://dashscope.aliyuncs.com/api/v1"
    kling_access: str | None = field(default=None, repr=False)
    kling_secret: str | None = field(default=None, repr=False)
    kling_base: str = "https://api-beijing.klingai.com"
    minimax_key: str | None = field(default=None, repr=False)
    minimax_base: str = "https://api.minimaxi.com"
    gemini_key: str | None = field(default=None, repr=False)
    local_workers: str | None = field(default=None, repr=False)
    chatvoice_url: str | None = None
    chatvoice_key: str | None = field(default=None, repr=False)
    monthly_budget: float = 500.0
    user_monthly_budget: float = 200.0
    paid_roles: tuple[str, ...] = ("owner", "admin")
    demo_channels: bool = False
    ffmpeg: str | None = None
    extra: dict = field(default_factory=dict, repr=False)
    kling_key: str | None = field(default=None, repr=False)
    chatimg_url: str | None = None
    chatvoice_web_url: str | None = None
    demo_dir: Path | None = None
    vidu_key: str | None = field(default=None, repr=False)
    vidu_base: str = "https://api.vidu.cn/ent/v2"
    pixverse_key: str | None = field(default=None, repr=False)
    pixverse_base: str = "https://app-api.pixverse.ai"

    @property
    def data_dir(self) -> Path:
        return self.home / "data"

    @property
    def db_path(self) -> Path:
        return self.home / "chatvideo.sqlite3"

    @property
    def demos_dir(self) -> Path:
        return self.demo_dir if self.demo_dir is not None else (self.home / "demos")

    @classmethod
    def from_env(cls, **overrides) -> "Settings":
        home = Path(_get("CHATVIDEO_HOME") or Path(_get("CHATARCH_HOME") or Path.home() / ".chatarch") / "chatvideo").expanduser()
        values = dict(
            home=home,
            origin=_get("CHATVIDEO_PUBLIC_ORIGIN", "http://127.0.0.1:18095"),
            login_instance=_get("CHATVIDEO_LOGIN_INSTANCE", "chatvideo"),
            ark_key=_get("CHATVIDEO_ARK_API_KEY"),
            ark_base=_get("CHATVIDEO_ARK_API_BASE", "https://ark.cn-beijing.volces.com/api/v3"),
            dashscope_key=_get("CHATVIDEO_DASHSCOPE_API_KEY"),
            dashscope_base=_get("CHATVIDEO_DASHSCOPE_API_BASE", "https://dashscope.aliyuncs.com/api/v1"),
            kling_key=_get("CHATVIDEO_KLING_API_KEY"),
            kling_access=_get("CHATVIDEO_KLING_ACCESS_KEY"),
            kling_secret=_get("CHATVIDEO_KLING_SECRET_KEY"),
            kling_base=_get("CHATVIDEO_KLING_API_BASE", "https://api-beijing.klingai.com"),
            minimax_key=_get("CHATVIDEO_MINIMAX_API_KEY"),
            minimax_base=_get("CHATVIDEO_MINIMAX_API_BASE", "https://api.minimaxi.com"),
            vidu_key=_get("CHATVIDEO_VIDU_API_KEY"),
            vidu_base=_get("CHATVIDEO_VIDU_API_BASE", "https://api.vidu.cn/ent/v2"),
            pixverse_key=_get("CHATVIDEO_PIXVERSE_API_KEY"),
            pixverse_base=_get("CHATVIDEO_PIXVERSE_API_BASE", "https://app-api.pixverse.ai"),
            gemini_key=_get("CHATVIDEO_GEMINI_API_KEY"),
            local_workers=_get("CHATVIDEO_LOCAL_WORKERS"),
            chatimg_url=_get("CHATVIDEO_CHATIMG_URL"),
            chatvoice_web_url=_get("CHATVIDEO_CHATVOICE_WEB_URL"),
            chatvoice_url=_get("CHATVIDEO_CHATVOICE_URL", "https://voice.public.wzhecnu.cn"),
            chatvoice_key=_get("CHATVIDEO_CHATVOICE_API_KEY"),
            monthly_budget=float(_get("CHATVIDEO_MONTHLY_BUDGET", "500")),
            user_monthly_budget=float(_get("CHATVIDEO_USER_MONTHLY_BUDGET", "200")),
            paid_roles=tuple(item.strip() for item in (_get("CHATVIDEO_PAID_ROLES", "owner,admin") or "").split(",") if item.strip()),
            demo_channels=_get("CHATVIDEO_DEMO_CHANNELS", "0") == "1",
            demo_dir=Path(_get("CHATVIDEO_DEMO_DIR")).expanduser() if _get("CHATVIDEO_DEMO_DIR") else None,
            ffmpeg=_get("CHATVIDEO_FFMPEG"),
        )
        values.update(overrides)
        return cls(**values)
