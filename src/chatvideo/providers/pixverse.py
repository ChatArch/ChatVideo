"""AIsphere PixVerse / 拍我 AI API — reserved.

PixVerse V6/V7 models are registered as reserved video channels.
"""

from __future__ import annotations

from chatvideo.providers.base import JobContext, Provider, ProviderError, Result


class PixVerseProvider(Provider):
    id = "pixverse"
    label = "拍我 AI / PixVerse（预留）"

    def configured(self) -> bool:
        return bool(self.settings.pixverse_key)

    def submit(self, ctx: JobContext) -> Result:
        raise ProviderError("拍我 AI / PixVerse 通道尚未接入", kind="invalid")
