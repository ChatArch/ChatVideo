"""ShengShu Vidu API — reserved.

Vidu Q3/Q4 models are registered as reserved video channels.
"""

from __future__ import annotations

from chatvideo.providers.base import JobContext, Provider, ProviderError, Result


class ViduProvider(Provider):
    id = "vidu"
    label = "生数 Vidu（预留）"

    def configured(self) -> bool:
        return bool(self.settings.vidu_key)

    def submit(self, ctx: JobContext) -> Result:
        raise ProviderError("Vidu 通道尚未接入", kind="invalid")
