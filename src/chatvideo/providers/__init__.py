"""Provider registry."""

from __future__ import annotations

from chatvideo.providers.ark import ArkProvider
from chatvideo.providers.dashscope import DashScopeProvider
from chatvideo.providers.demo import DemoProvider
from chatvideo.providers.gemini import GeminiProvider
from chatvideo.providers.kling import KlingProvider
from chatvideo.providers.local import LocalProvider
from chatvideo.providers.minimax import MiniMaxProvider
from chatvideo.providers.pixverse import PixVerseProvider
from chatvideo.providers.vidu import ViduProvider

PROVIDERS = (KlingProvider, ArkProvider, DashScopeProvider, MiniMaxProvider, ViduProvider, PixVerseProvider, GeminiProvider, LocalProvider, DemoProvider)


def load_providers(settings) -> dict:
    providers = {cls.id: cls(settings) for cls in PROVIDERS}
    if not settings.demo_channels:
        providers.pop("demo", None)
    return providers
