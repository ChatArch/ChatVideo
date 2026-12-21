"""Google Gemini API — reserved.

Gemini Omni Flash is listed as a future video channel.
"""

from __future__ import annotations

from chatvideo.providers.base import JobContext, Provider, ProviderError, Result


class GeminiProvider(Provider):
    id = "gemini"
    label = "Google Gemini（预留）"

    def configured(self) -> bool:
        return bool(self.settings.gemini_key)

    def submit(self, ctx: JobContext) -> Result:
        raise ProviderError("Gemini 通道尚未接入", kind="invalid")
