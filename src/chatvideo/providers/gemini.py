"""Google Gemini API — reserved.

As of 2026-12-18 Veo and Imagen 4 are retired in the Gemini API; video moved to
Gemini Omni Flash (POST /v1beta/interactions) and images to the Gemini image
models, whose free tier has no image output. Listed so it can be switched on.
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
