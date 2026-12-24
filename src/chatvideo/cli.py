"""CLI entrypoint for chatvideo."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import click
from chatstyle import add_tree_option

from chatvideo import __version__


def _runtime(require_runner: bool = True):
    from chatvideo.catalog import build_catalog
    from chatvideo.config import Settings
    from chatvideo.jobs import JobRunner
    from chatvideo.store import Store

    settings = Settings.from_env()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    store = Store(settings.db_path)
    catalog = build_catalog(settings)
    runner = JobRunner(settings, store, catalog)
    return settings, store, catalog, runner


def _print(data) -> None:
    click.echo(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _upload(settings, store, path: Path, owner: str) -> str:
    from datetime import datetime

    from chatvideo.jobs import register_file
    from chatvideo.store import new_id

    dest_dir = settings.data_dir / owner / datetime.now().strftime("%Y-%m") / "uploads"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / (new_id("input") + path.suffix.lower())
    shutil.copyfile(path, dest)
    return register_file(store, settings, dest, owner=owner, label=path.name)["id"]


def _input(settings, store, value: str, owner: str) -> str:
    """An input is either an asset id or a local file path."""
    if value.startswith("ast_") and store.get_asset(value):
        return value
    path = Path(value).expanduser()
    if not path.is_file():
        raise click.BadParameter(f"not an asset id or file: {value}")
    return _upload(settings, store, path, owner)


def _run_job(capability: str, prompt: str, channel: str, params: dict, inputs: list[tuple[str, str]], owner: str, wait: bool, out: Path | None) -> None:
    from chatvideo.jobs import JobError

    settings, store, catalog, runner = _runtime()
    if not owner or Path(owner).name != owner or owner in (".", ".."):
        raise click.BadParameter("invalid owner")
    resolved = [{"asset_id": _input(settings, store, value, owner), "role": role} for role, value in inputs]
    try:
        job = runner.enqueue(owner=owner, role="owner", capability=capability, params={"prompt": prompt, **params}, inputs=resolved, channel=channel)
    except JobError as exc:
        raise click.ClickException(str(exc)) from None
    click.echo(f"job {job['id']} → {job['channel']} (估算 ¥{job['cost']:.2f})", err=True)
    if not wait:
        _print({"job": job["id"]})
        return
    job = runner.run_inline(job["id"])
    if job["status"] != "succeeded":
        raise click.ClickException(job.get("error") or job["status"])
    paths = []
    for asset_id in job["outputs"]:
        asset = store.get_asset(asset_id)
        src = settings.data_dir / asset["path"]
        if out:
            out.parent.mkdir(parents=True, exist_ok=True)
            target = out if len(job["outputs"]) == 1 else out.with_name(f"{out.stem}-{len(paths)}{src.suffix}")
            shutil.copyfile(src, target)
            paths.append(str(target))
        else:
            paths.append(str(src))
    _print({"job": job["id"], "status": job["status"], "cost": job["cost"], "outputs": paths})


def _kv(values: tuple[str, ...]) -> dict:
    params = {}
    for item in values:
        if "=" not in item:
            raise click.BadParameter(f"expected key=value: {item}")
        key, value = item.split("=", 1)
        params[key.strip()] = value.strip()
    return params


common = [
    click.option("--channel", default="auto", show_default=True, help="Channel id (provider:model) or auto."),
    click.option("--param", "-p", multiple=True, help="Model parameter key=value (ratio, duration, resolution, ...)."),
    click.option("--owner", default="cli", show_default=True, help="Owner recorded on the job and assets."),
    click.option("--no-wait", is_flag=True, help="Only enqueue; a running server picks it up."),
    click.option("--out", type=click.Path(path_type=Path), help="Copy the result here."),
]


def with_common(fn):
    for option in reversed(common):
        fn = option(fn)
    return fn


@click.group(name="chatvideo", invoke_without_command=True)
@click.version_option(__version__, prog_name="chatvideo")
@add_tree_option(renderer_options={"root_name": "chatvideo"})
@click.pass_context
def main(ctx: click.Context) -> None:
    """ChatVideo: video generation and storyboard workbench."""
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@main.command()
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=18095, show_default=True, type=int)
def serve(host: str, port: int) -> None:
    """Run the web app (ChatLogin accounts, jobs, storyboard)."""
    import uvicorn

    uvicorn.run("chatvideo.web.server:app_factory", factory=True, host=host, port=port, proxy_headers=True, forwarded_allow_ips="127.0.0.1")


@main.command()
@click.option("--capability", "-c", help="Only channels serving this capability (t2v, i2v, flf2v, ref2v).")
@click.option("--json", "as_json", is_flag=True, help="Print JSON.")
def channels(capability: str | None, as_json: bool) -> None:
    """List channels: configured, reserved, price notes."""
    _, _, catalog, _ = _runtime()
    view = catalog.view()["channels"]
    if capability:
        view = [item for item in view if capability in item["capabilities"]]
    if as_json:
        _print(view)
        return
    for item in view:
        state = item["health"]["state"]
        click.echo(f"{item['id']:<52} {state:<13} {','.join(item['capabilities']):<22} {item['price_note']}")


@main.group()
def video() -> None:
    """Video generation."""


@video.command("gen")
@click.argument("prompt", default="")
@click.option("--first", "first", help="First frame (asset id or file): image-to-video.")
@click.option("--last", "last", help="Last frame (asset id or file): first-last-frame video.")
@click.option("--ref", "refs", multiple=True, help="Reference image (repeatable): reference-to-video.")
@with_common
def video_gen(prompt: str, first: str | None, last: str | None, refs: tuple[str, ...], channel: str, param: tuple[str, ...], owner: str, no_wait: bool, out: Path | None) -> None:
    """Text, first-frame, first+last-frame or reference video."""
    if last and not first:
        raise click.UsageError("--last requires --first")
    if refs and (first or last):
        raise click.UsageError("Use either --ref or --first/--last")
    if not prompt.strip() and not (refs or first):
        raise click.UsageError("Provide a prompt or an image")
    inputs: list[tuple[str, str]] = []
    if refs:
        capability = "ref2v"
        inputs = [("reference", item) for item in refs]
    elif first and last:
        capability = "flf2v"
        inputs = [("first_frame", first), ("last_frame", last)]
    elif first:
        capability = "i2v"
        inputs = [("first_frame", first)]
    else:
        capability = "t2v"
    _run_job(capability, prompt, channel, _kv(param), inputs, owner, not no_wait, out)


@main.group()
def kling() -> None:
    """Personal Kling CLI and read-only developer API usage."""


def _kling(*args: str) -> None:
    binary = shutil.which("kling")
    if not binary:
        raise click.ClickException("Install @klingai/cli-cn or @klingai/cli-global and run kling login first.")
    result = subprocess.run([binary, *args], check=False)
    if result.returncode:
        raise click.ClickException(f"Kling CLI exited with status {result.returncode}")


@kling.command("account")
def kling_account() -> None:
    """Show membership and usable credits for the signed-in CLI account."""
    _kling("account")


@kling.command("models")
def kling_models() -> None:
    """Show account-specific model and parameter availability."""
    _kling("who_am_i")


@kling.command("usage")
@click.option("--start-ms", type=click.IntRange(min=0), help="Window start, Unix milliseconds.")
@click.option("--end-ms", type=click.IntRange(min=0), help="Window end, Unix milliseconds.")
def kling_usage(start_ms: int | None, end_ms: int | None) -> None:
    """Read developer API resource packages (12h delay), separate from personal credits.

    Defaults to the last 30 days. Supply both timestamps to override the window.
    Call at most once per second. Unknown usage is null, never a zero balance.
    """
    import time

    from chatvideo.config import Settings
    from chatvideo.providers.kling import KlingProvider

    if start_ms is None and end_ms is None:
        end_ms = time.time_ns() // 1_000_000
        start_ms = end_ms - 30 * 86_400_000
    if start_ms is None or end_ms is None or start_ms >= end_ms:
        raise click.UsageError("Specify both --start-ms and --end-ms in ascending order.")
    result = KlingProvider(Settings.from_env()).usage(start_ms, end_ms)
    _print(result)
    if result["status"] != "ok":
        raise click.exceptions.Exit(1)


@kling.command("gen")
@click.argument("prompt")
@click.option("--first", type=click.Path(exists=True, dir_okay=False, resolve_path=True))
@click.option("--last", type=click.Path(exists=True, dir_okay=False, resolve_path=True))
@click.option("--model", default="kling-video-v4_5_preview", show_default=True)
@click.option("--duration", type=click.IntRange(3, 45), default=5, show_default=True)
@click.option("--submit", is_flag=True, help="Spend personal paid credits. Without this flag only previews the arguments.")
def kling_gen(prompt: str, first: str | None, last: str | None, model: str, duration: int, submit: bool) -> None:
    """Prepare or submit a video using the local paid account, outside server budgets."""
    if not prompt.strip() or not model.startswith("kling-video-"):
        raise click.UsageError("Provide a prompt and a Kling video model from kling models")
    if last and not first:
        raise click.UsageError("--last requires --first")
    args = ["image_to_video" if first else "text_to_video", "--model", model, "--prompt", prompt, "--duration", str(duration)]
    if first:
        args.extend(["--image", first])
    if last:
        args.extend(["--tailImage", last])
    if not submit:
        _print({"command": ["kling", *args], "billing": "personal paid credits", "submitted": False})
        return
    _kling(*args)


@kling.command("collect")
@click.argument("tasks", nargs=-1)
@click.option("--manifest", type=click.Path(dir_okay=False, path_type=Path),
              help='JSON map of shot names to generation IDs, e.g. {"01": "ID_1"}.')
@click.option("--out", required=True, type=click.Path(file_okay=False, path_type=Path),
              help="Destination directory. Verified shots are skipped on rerun.")
@click.option("--poll", default=0, show_default=True, type=click.IntRange(0, 3600),
              help="Seconds to poll per pending task after checking every ID once.")
@click.option("--no-watermark", is_flag=True, help="Require the official watermark-free URL for every work.")
def kling_collect(tasks: tuple[str, ...], manifest: Path | None, out: Path, poll: int, no_watermark: bool) -> None:
    """Collect existing Kling videos by generation ID or SHOT=ID without submitting jobs."""
    from chatvideo.kling_collect import CollectionError, collect, parse_tasks

    try:
        selected = parse_tasks(tasks, manifest)
    except ValueError as exc:
        raise click.UsageError(str(exc)) from None
    try:
        report = collect(selected, out, poll, no_watermark)
    except CollectionError as exc:
        raise click.ClickException(str(exc)) from None
    _print(report)
    if not report["ok"]:
        raise click.exceptions.Exit(1)


@main.group()
def job() -> None:
    """Inspect jobs."""


@job.command("list")
@click.option("--limit", default=20, show_default=True, type=int)
def job_list(limit: int) -> None:
    """Recent jobs."""
    _, store, _, _ = _runtime()
    for item in store.list_jobs(None, limit=limit):
        click.echo(f"{item['id']}  {item['status']:<11} {item['capability']:<6} {item['channel']:<44} ¥{item['cost']:.2f}  {(item['error'] or '')[:60]}")


@job.command("show")
@click.argument("job_id")
def job_show(job_id: str) -> None:
    """One job with its outputs."""
    settings, store, _, _ = _runtime()
    item = store.get_job(job_id)
    if item is None:
        raise click.ClickException("no such job")
    item.pop("upstream_id", None)
    item["output_paths"] = [str(settings.data_dir / store.get_asset(a)["path"]) for a in item["outputs"] if store.get_asset(a)]
    _print(item)


@main.command()
@click.argument("clips", nargs=-1, required=True, type=click.Path(exists=True, path_type=Path))
@click.option("--out", required=True, type=click.Path(path_type=Path))
@click.option("--ratio", default="16:9", show_default=True)
@click.option("--transition", type=click.Choice(["cut", "fade"]), default="fade", show_default=True)
def concat(clips: tuple[Path, ...], out: Path, ratio: str, transition: str) -> None:
    """Join local clips into one mp4 (normalised size, fps and audio)."""
    from chatvideo import media
    from chatvideo.config import Settings

    settings = Settings.from_env()
    media.concat(list(clips), out, ratio=ratio, transition=transition, ffmpeg=settings.ffmpeg)
    click.echo(str(out))


@main.group()
def worker() -> None:
    """Local GPU worker (runs on a GPU host, serves open-weight models)."""


@worker.command("serve")
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=18096, show_default=True, type=int)
@click.option("--models", default="wan2.2-ti2v-5b", show_default=True, help="Comma-separated model keys to offer.")
@click.option("--backend", type=click.Choice(["diffusers", "comfy"]), default="diffusers", show_default=True, help="Inference backend (diffusers or ComfyUI bridge).")
@click.option("--comfy-url", default="http://127.0.0.1:8188", show_default=True, help="ComfyUI base URL when --backend comfy is selected.")
@click.option("--device", default="cuda:0", show_default=True)
@click.option("--offload", is_flag=True, help="Enable model CPU offload (less VRAM, slower).")
@click.option("--low-vram", is_flag=True, help="Keep the text encoder on the CPU (cards around 11 GB).")
def worker_serve(host: str, port: int, models: str, backend: str, comfy_url: str, device: str, offload: bool, low_vram: bool) -> None:
    """Serve open-weight models over HTTP for the local channel."""
    import uvicorn

    from chatvideo.worker.app import create_worker_app

    app = create_worker_app(
        [item.strip() for item in models.split(",") if item.strip()],
        device=device,
        offload=offload,
        low_vram=low_vram,
        backend=backend,
        comfy_url=comfy_url,
    )
    uvicorn.run(app, host=host, port=port)


@worker.command("pull")
@click.argument("model")
@click.option("--endpoint", help="Hub endpoint or mirror (default $CHATVIDEO_HF_ENDPOINT or huggingface.co).")
def worker_pull(model: str, endpoint: str | None) -> None:
    """Download a worker model's weights with curl (works through a mirror)."""
    from chatvideo.worker.app import MODELS
    from chatvideo.worker.pull import pull

    if model not in MODELS:
        raise click.BadParameter(f"known models: {', '.join(MODELS)}")
    path = pull(MODELS[model].repo, endpoint=endpoint, log=lambda line: click.echo(line, err=True))
    click.echo(str(path))


if __name__ == "__main__":
    main()
