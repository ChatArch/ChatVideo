"""ffmpeg helpers: probe, thumbnails, frame grabs, concatenation, audio and subtitles."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
VIDEO_EXT = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
AUDIO_EXT = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".ogg": "audio/ogg"}


class MediaError(RuntimeError):
    pass


@lru_cache(maxsize=4)
def ffmpeg_bin(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    found = shutil.which("ffmpeg")
    if not found:
        raise MediaError("ffmpeg not found; install imageio-ffmpeg or set CHATVIDEO_FFMPEG")
    return found


@lru_cache(maxsize=4)
def has_filter(name: str, explicit: str | None = None) -> bool:
    out = subprocess.run([ffmpeg_bin(explicit), "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    return re.search(rf"^\s*\S+\s+{re.escape(name)}\s", out, re.M) is not None


def run(args: list[str], ffmpeg: str | None = None, timeout: float = 900) -> None:
    cmd = [ffmpeg_bin(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise MediaError((proc.stderr or "ffmpeg failed").strip()[-800:])


def mime_for(path: Path) -> str:
    ext = path.suffix.lower()
    return IMAGE_EXT.get(ext) or VIDEO_EXT.get(ext) or AUDIO_EXT.get(ext) or "application/octet-stream"


def kind_for(path: Path) -> str:
    mime = mime_for(path)
    return mime.split("/", 1)[0] if "/" in mime else "file"


def probe(path: Path, ffmpeg: str | None = None) -> dict[str, Any]:
    """Width, height, duration (s) and whether there is an audio stream."""
    path = Path(path)
    info: dict[str, Any] = {"width": None, "height": None, "duration": None, "has_audio": False, "bytes": path.stat().st_size}
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        proc = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)], capture_output=True, text=True)
        if proc.returncode == 0:
            data = json.loads(proc.stdout or "{}")
            for stream in data.get("streams", []):
                if stream.get("codec_type") == "video" and info["width"] is None:
                    info["width"], info["height"] = stream.get("width"), stream.get("height")
                if stream.get("codec_type") == "audio":
                    info["has_audio"] = True
            duration = (data.get("format") or {}).get("duration")
            if duration and kind_for(path) != "image":
                info["duration"] = round(float(duration), 3)
            return info
    proc = subprocess.run([ffmpeg_bin(ffmpeg), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    text = proc.stderr
    size = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
    if size:
        info["width"], info["height"] = int(size.group(1)), int(size.group(2))
    dur = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", text)
    if dur and kind_for(path) != "image":
        h, m, s = dur.groups()
        info["duration"] = round(int(h) * 3600 + int(m) * 60 + float(s), 3)
    info["has_audio"] = "Audio:" in text
    return info


def thumbnail(src: Path, out: Path, width: int = 480, ffmpeg: str | None = None) -> Path:
    src, out = Path(src), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    seek = ["-ss", "0.5"] if kind_for(src) == "video" else []
    try:
        run([*seek, "-i", str(src), "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(out)], ffmpeg)
    except MediaError:
        run(["-i", str(src), "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(out)], ffmpeg)
    return out


def _review_input(src: Path) -> list[str]:
    # Only read supported local containers. Never follow a playlist or a network URL.
    container = {".mp4": "mov", ".mov": "mov", ".webm": "matroska"}.get(src.suffix.lower())
    if not container:
        raise MediaError("Unsupported video container")
    return ["-protocol_whitelist", "file", "-f", container, "-i", str(src)]


def review_fps(src: Path, ffmpeg: str | None = None) -> float | None:
    """Best-effort frame rate for both old and newly registered assets."""
    try:
        ffprobe = shutil.which("ffprobe")
        if ffprobe:
            result = subprocess.run(
                [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                 "stream=avg_frame_rate,r_frame_rate", "-of", "json", *_review_input(src)],
                capture_output=True, timeout=4,
            )
            stream = (json.loads(result.stdout).get("streams") or [{}])[0]
            for field in ("avg_frame_rate", "r_frame_rate"):
                try:
                    rate = float(Fraction(stream.get(field, "0")))
                except (ValueError, ZeroDivisionError, OverflowError):
                    continue
                if 0 < rate <= 1000:
                    return rate
        else:
            result = subprocess.run(
                [ffmpeg_bin(ffmpeg), "-nostdin", "-hide_banner", *_review_input(src)],
                capture_output=True, timeout=4,
            )
            match = re.search(rb"Video:.*?([\d.]+) fps\b", result.stderr)
            if match and 0 < float(match[1]) <= 1000:
                return float(match[1])
    except (OSError, ValueError, subprocess.TimeoutExpired, MediaError):
        pass
    return None


def review_frame(src: Path, time_ms: int, width: int, ffmpeg: str | None = None) -> bytes:
    """Seek on input and pipe one bounded JPEG. No files or new assets are created."""
    if not 64 <= width <= 640 or time_ms < 0:
        raise MediaError("Invalid frame parameters")
    output = ["-map", "0:v:0", "-an", "-sn", "-dn", "-frames:v", "1",
              "-vf", f"scale={width}:960:force_original_aspect_ratio=decrease,setsar=1",
              "-c:v", "mjpeg", "-threads", "1", "-q:v", "4", "-f", "image2pipe", "pipe:1"]
    # Frame times are rounded to milliseconds, e.g. 1/24 s becomes 42 ms.
    # Near EOF a seek can land just after the last frame, including on clips with an audio tail.
    for offset in (0.0005, 0.1):
        start = max(0.0, time_ms / 1000 - offset)
        try:
            result = subprocess.run(
                [ffmpeg_bin(ffmpeg), "-nostdin", "-v", "error", "-threads", "1", "-filter_threads", "1",
                 "-ss", f"{start:.6f}", *_review_input(src), *output],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MediaError("Frame extraction unavailable") from exc
        if result.returncode:
            break
        data = result.stdout
        if data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
            return data
        if not start:
            break
    raise MediaError("Frame unavailable")


def last_frame(video: Path, out: Path, ffmpeg: str | None = None) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        run(["-sseof", "-0.25", "-i", str(video), "-update", "1", "-frames:v", "1", str(out)], ffmpeg)
    except MediaError:
        run(["-i", str(video), "-vf", "reverse", "-frames:v", "1", str(out)], ffmpeg)
    if not out.exists():
        raise MediaError("could not extract the last frame")
    return out


def first_frame(video: Path, out: Path, ffmpeg: str | None = None) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["-i", str(video), "-frames:v", "1", str(out)], ffmpeg)
    return out


def to_png(src: Path, out: Path, ffmpeg: str | None = None) -> Path:
    run(["-i", str(src), "-frames:v", "1", str(out)], ffmpeg)
    return out


RATIO_SIZES = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (960, 960), "4:3": (1024, 768), "3:4": (768, 1024), "21:9": (1680, 720)}


def _normalize(src: Path, out: Path, width: int, height: int, fps: int, ffmpeg: str | None) -> Path:
    info = probe(src, ffmpeg)
    src_w, src_h = info.get("width") or 0, info.get("height") or 0
    close = src_w and src_h and abs((src_w / src_h) / (width / height) - 1) <= 0.12
    if close:  # nearly the same shape (e.g. 832x480 into 16:9): fill the frame, trim the edges
        fit = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    else:  # a different shape: keep everything, letterbox
        fit = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black"
    vf = f"{fit},setsar=1,fps={fps},format=yuv420p"
    args = ["-i", str(src)]
    if not info["has_audio"]:
        args += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-shortest"]
    args += ["-map", "0:v:0", "-map", "0:a:0" if info["has_audio"] else "1:a:0", "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(out)]
    run(args, ffmpeg)
    return out


def concat(clips: Iterable[Path], out: Path, *, ratio: str = "16:9", fps: int = 24, transition: str = "cut", fade: float = 0.5, workdir: Path | None = None, ffmpeg: str | None = None) -> Path:
    """Join clips into one mp4. transition: 'cut' or 'fade' (crossfade)."""
    clips = [Path(item) for item in clips]
    if not clips:
        raise MediaError("no clips to join")
    width, height = RATIO_SIZES.get(ratio, RATIO_SIZES["16:9"])
    work = Path(workdir or out.parent / f".{out.stem}-work")
    work.mkdir(parents=True, exist_ok=True)
    norm = [_normalize(clip, work / f"n{index:03d}.mp4", width, height, fps, ffmpeg) for index, clip in enumerate(clips)]
    out.parent.mkdir(parents=True, exist_ok=True)
    if transition == "fade" and len(norm) > 1 and has_filter("xfade", ffmpeg):
        durations = [probe(item, ffmpeg)["duration"] or 0 for item in norm]
        fade = max(0.1, min(fade, *(d / 2 for d in durations)))
        args: list[str] = []
        for item in norm:
            args += ["-i", str(item)]
        parts, vprev, aprev, offset = [], "0:v", "0:a", 0.0
        for index in range(1, len(norm)):
            offset += durations[index - 1] - fade
            vout, aout = f"v{index}", f"a{index}"
            parts.append(f"[{vprev}][{index}:v]xfade=transition=fade:duration={fade}:offset={offset:.3f}[{vout}]")
            parts.append(f"[{aprev}][{index}:a]acrossfade=d={fade}[{aout}]")
            vprev, aprev = vout, aout
        args += ["-filter_complex", ";".join(parts), "-map", f"[{vprev}]", "-map", f"[{aprev}]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(out)]
        run(args, ffmpeg)
    else:
        listing = work / "list.txt"
        listing.write_text("".join(f"file '{item.resolve()}'\n" for item in norm), encoding="utf-8")
        run(["-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(out)], ffmpeg)
    return out


def mix_audio(video: Path, tracks: list[tuple[Path, float]], out: Path, *, keep_original: float = 0.3, ffmpeg: str | None = None) -> Path:
    """Overlay audio tracks (path, start seconds) on the video; original audio kept at a lower volume."""
    if not tracks:
        shutil.copyfile(video, out)
        return out
    info = probe(video, ffmpeg)
    args = ["-i", str(video)]
    for path, _ in tracks:
        args += ["-i", str(path)]
    parts, labels = [], []
    for index, (_, start) in enumerate(tracks, start=1):
        delay = int(max(0.0, start) * 1000)
        parts.append(f"[{index}:a]adelay={delay}|{delay},aresample=44100[t{index}]")
        labels.append(f"[t{index}]")
    if info["has_audio"] and keep_original > 0:
        parts.append(f"[0:a]volume={keep_original}[orig]")
        labels.insert(0, "[orig]")
    parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:dropout_transition=0:normalize=0[aout]")
    args += ["-filter_complex", ";".join(parts), "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", str(out)]
    run(args, ffmpeg)
    return out


def srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(cues: list[tuple[float, float, str]], out: Path) -> Path:
    lines = []
    for index, (start, end, text) in enumerate(cues, start=1):
        lines.append(f"{index}\n{srt_time(start)} --> {srt_time(end)}\n{text.strip()}\n")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def add_subtitles(video: Path, srt: Path, out: Path, ffmpeg: str | None = None) -> tuple[Path, str]:
    """Burn subtitles when libass is available, otherwise attach them as a soft track."""
    if has_filter("subtitles", ffmpeg):
        escaped = str(srt).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
        try:
            run(["-i", str(video), "-vf", f"subtitles='{escaped}':force_style='FontSize=20,Outline=1'", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out)], ffmpeg)
            return out, "burned"
        except MediaError:
            pass
    run(["-i", str(video), "-i", str(srt), "-map", "0", "-map", "1", "-c", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=chi", "-movflags", "+faststart", str(out)], ffmpeg)
    return out, "soft"


def demo_video(out: Path, duration: float, width: int, height: int, first: Path | None = None, last: Path | None = None, seed: int = 0, ffmpeg: str | None = None) -> Path:
    """Free placeholder clip: a crossfade from first to last frame, or a moving pattern."""
    duration = max(1.0, float(duration))
    if first is not None:
        end = last or first
        fade_start = max(0.0, duration / 2 - 0.5)
        scale = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p"
        run([
            "-loop", "1", "-t", str(duration), "-i", str(first),
            "-loop", "1", "-t", str(duration), "-i", str(end),
            "-filter_complex", f"[0:v]{scale},zoompan=z='min(zoom+0.0012,1.15)':d=1:s={width}x{height}:fps=24[a];[1:v]{scale},fps=24[b];[a][b]blend=all_expr='A*(1-min(1,max(0,(T-{fade_start})/1)))+B*min(1,max(0,(T-{fade_start})/1))'[v]",
            "-map", "[v]", "-t", str(duration), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(out),
        ], ffmpeg)
    else:
        run(["-f", "lavfi", "-i", f"gradients=s={width}x{height}:seed={seed}:speed=0.03:d={duration}:r=24", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(out)], ffmpeg)
    return out
