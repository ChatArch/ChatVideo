"""Free demo channel: ffmpeg placeholders, so the whole flow runs without paid calls.

Enabled only with CHATVIDEO_DEMO_CHANNELS=1 (tests, previews). Images are
gradient patterns; clips crossfade from the first frame to the last.
"""

from __future__ import annotations

import time
import zlib
from pathlib import Path

from chatvideo import media
from chatvideo.providers.base import JobContext, Output, Provider, Result

SIZES = media.RATIO_SIZES


class DemoProvider(Provider):
    id = "demo"
    label = "演示（免费，占位画面）"
    paid = False

    def configured(self) -> bool:
        return bool(self.settings.demo_channels)

    def _size(self, ctx: JobContext) -> tuple[int, int]:
        w, h = SIZES.get(str(ctx.params.get("ratio") or "16:9"), SIZES["16:9"])
        return w // 2, h // 2

    def submit(self, ctx: JobContext) -> Result:
        work = Path(ctx.workdir or ".")
        work.mkdir(parents=True, exist_ok=True)
        seed = zlib.crc32(f"{ctx.prompt}|{ctx.job_id}".encode()) % 997
        width, height = self._size(ctx)
        ff = self.settings.ffmpeg
        if ctx.capability in ("t2i", "i2i"):
            count = max(1, min(4, int(ctx.params.get("n") or 1)))
            outputs = []
            for index in range(count):
                path = media.demo_image(work / f"demo-{index}.png", width, height, seed + index, ff)
                outputs.append(Output(kind="image", path=path, ext=".png"))
            return Result(status="succeeded", outputs=outputs)
        first = ctx.input("first_frame", "image", "reference")
        last = ctx.input("last_frame")
        duration = float(ctx.params.get("duration") or 5)
        path = media.demo_video(work / "demo.mp4", duration, width, height, first.path if first else None, last.path if last else None, seed, ff)
        if self.settings.extra.get("demo_delay"):
            time.sleep(float(self.settings.extra["demo_delay"]))
        return Result(status="succeeded", outputs=[Output(kind="video", path=path, ext=".mp4")])
