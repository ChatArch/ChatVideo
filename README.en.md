<div align="center">
    <a href="https://pypi.python.org/pypi/ChatVideo">
        <img src="https://img.shields.io/pypi/v/ChatVideo.svg" alt="PyPI version" />
    </a>
    <a href="https://github.com/ChatArch/ChatVideo/actions/workflows/ci.yml">
        <img src="https://github.com/ChatArch/ChatVideo/actions/workflows/ci.yml/badge.svg" alt="Tests" />
    </a>
</div>

<div align="center">

[English](README.en.md) | [Simplified Chinese](README.md)
</div>

# ChatVideo

ChatArch video workbench: one entry point to several cloud models and local GPU models, with a storyboard that turns keyframes into one narrated, subtitled video.

[Choose a model and verify GPU support](docs/models.en.md)

## Video review

Open Review on a video or final in the Library or Storyboard, or switch videos in the review workspace. A direct link at `/review/{asset_id}` returns to the clip after login. Space plays or pauses, arrows skip five seconds and comma/period step by one frame at the detected rate (25 fps fallback). Pin a frame to compare it with a different moment. M pauses and starts a marker. Draw on the picture, add a note and save. S downloads a full-size PNG with the visible strokes. Reopen, edit, resolve, delete or export markers as JSON. Each viewer's timeline is private to that account and video. Previews come from the original video, which stays untouched.

### Attach a voice take to a marker

Press **M** or reopen an existing marker. The editor shows the current line when one is available. Select **Start recording**, grant microphone access, then stop and listen. You can record again, choose a file or paste an audio file. Only **Save marker** uploads the take. Each marker holds one take of up to 60 seconds. File imports are limited to 16 MiB. Microphone access requires HTTPS or localhost.

Reopen the marker to download a timestamped 48 kHz mono PCM16 WAV. Editing the note or drawing keeps the take. Remove the recording and save to clear just the audio. Cancelling keeps the previous version. Deleting a marker deletes its recording. Each reviewer has 128 MiB per video. JSON exports list audio size and duration. Download the audio separately for editing. The original video remains intact.

## Video inputs and billing

Generate or edit stills separately with [ChatImg](https://github.com/ChatArch/ChatImg) (`chatimg gen`, `--reference` for edits). Upload existing images as frames or references. [ChatVoice](https://github.com/ChatArch/ChatVoice) handles narration.

- For the consumer website, copy your prompt and finish in Kling. Upload frames there and check the price before submitting. The workbench does not read the browser session.
- For personal paid credits, install the official `@klingai/cli-cn` or `@klingai/cli-global`, then run `kling login`, `chatvideo kling account` and `chatvideo kling models`. `chatvideo kling gen "slow dolly in"` previews a local command. Adding `--submit` spends personal paid credits outside server budgets. Gift credits may have different eligibility.
- The server uses a separately billed developer API. Select `kling:kling-4.5-preview` (subject to access), `kling:kling-4.0` or `kling:kling-4.0-flash` with `video gen --channel`. For Bailian text-to-video, configure `CHATVIDEO_DASHSCOPE_API_KEY` and select `dashscope:kling/kling-v4-video-generation`. This route requires explicit selection. Quotes are estimates. The provider determines final charges.

### Developer API resource packages

Run `chatvideo kling usage` to read developer API resource packages. Use `chatvideo kling account` for personal credits. The usage command sends one authenticated GET to [Kling Account Usage](https://kling.ai/document-api/apiReference/accountInfoInquiry), using the configured Beijing or Singapore API endpoint. It does not open a local job store or submit any jobs. No developer key returns `status=not_configured` with `packages=null` and a nonzero exit code.

The default is the last 30 days. To select a window, pass both `--start-ms` and `--end-ms` as Unix milliseconds. JSON includes each package's `remaining_quantity`, status, timing, tier and any recognized model names. An empty list means no packages were returned in the window. Do not add unrelated packages or treat the result as spendable credit. The service reports a 12-hour delay and a maximum of one request per second.

### Collect Kling videos in batches

Sign in with the official local Kling CLI and keep the `generationId` returned by each generation. This command calls only `kling query_tasks`. It does not submit, upscale or regenerate tasks, and needs no developer API key. Website filenames and ChatVideo job IDs cannot replace generation IDs.

```bash
chatvideo kling collect 01=ID_A 02=ID_B --out takes --poll 60 --no-watermark
chatvideo kling collect --manifest shots.json --out takes --poll 60 --no-watermark
```

The examples are equivalent with a UTF-8 `shots.json` containing `{"01":"ID_A","02":"ID_B"}`. Bare IDs get a directory derived from the ID hash. The default is one sweep. After the sweep, `--poll` waits 0–3600 seconds per pending task, excluding transfer time. With `--no-watermark`, every work must have the official watermark-free URL. The entire shot is withheld if the field disappears. This checks the provider response, so visually check the final cut too.

Each completed shot gets a directory with numbered videos such as `takes/01/01.mp4` and a `receipt.json`. Reruns verify the task digest, file sizes and SHA-256 before skipping saved shots. Use a new shot name or output directory for conflicts or changed files. JSON reports relative paths and per-shot status. An incomplete batch returns nonzero and keeps successful shots. Repeat the same command after `pending` or `timeout`.

## Features

- Capabilities: text-to-video, image-to-video, first/last-frame video, reference-image video.
- Cloud channels: Kling, Volcengine Ark (Seedance), Alibaba Cloud DashScope (Wan), MiniMax Hailuo; ShengShu Vidu, AIsphere PixVerse (拍我 AI) and Gemini are registered as reserved channels (not integrated yet).
- Local channels: GPU host via built-in Diffusers (Wan 2.1 / 2.2) or `--backend comfy` ComfyUI bridge (MiniMax-H3 Turbo/FL2VA native audio-video, Wan 2.2 I2V-A14B 4-step/20-step, LTX-2.3 22B).
- Demo channels: free ffmpeg placeholders, for tests and previews only.
- Web app (`chatvideo serve`): Video, Storyboard, Review, Model Demos (`#/demos` synchronized multi-model playback & solo-audio toggle), Library and Channels pages; a job dock updated over SSE; monthly budgets and paid roles; accounts managed by ChatLogin.
- Storyboard: shots linked by first/last frames, in two modes — keyframe mode (each shot generated on its own, neighbours share the boundary frame) and relay mode (a clip's last frame becomes the next shot's first frame). Composition supports crossfade, ChatVoice narration, subtitles and background music.
- CLI: generation, job inspection, clip concatenation, and launching the web app and the GPU worker.

## Quick Start

```bash
pip install -e ".[web]"      # web app and cloud channels
pip install -e ".[worker]"   # additionally on a GPU host, for local models
chatvideo --help
chatvideo --tree
chatvideo --tree-brief
```

Configure channels first, then check their state:

```bash
chatvideo channels
chatimg gen "an orange cat running in the rain" --output cat.png
chatvideo video gen "slow push-in" --first cat.png --out clip.mp4
chatvideo serve --port 18095
```

Hosted instance: <https://video.public.wzhecnu.cn>. Documentation site: <https://arch.gh.wzhecnu.cn/ChatVideo/>

## Channel States

| State | Meaning |
| --- | --- |
| Available (可用) | The latest real call succeeded. |
| Unverified (未验证) | Configured, but no recent successful call. |
| Failed (失败) | The latest call failed; auto routing ranks it last and it reverts to unverified shortly. |
| Unconfigured (未配置) | The provider's key or endpoint is missing. |
| Reserved (预留) | Registered but not integrated; never routed to. |

`--channel auto` routes cloud APIs first, then local GPU workers, then demo channels.

## Local GPU Worker

```bash
chatvideo worker pull wan2.2-ti2v-5b          # download weights; --endpoint selects a mirror
chatvideo worker serve --models wan2.2-ti2v-5b --device cuda:0
# Or bridge a local/LAN ComfyUI server (MiniMax-H3 / Wan 2.2 4-step / LTX-2.3, no heavy torch deps):
chatvideo worker serve --backend comfy --comfy-url http://127.0.0.1:8188 \
  --models minimax-h3-turbo,minimax-h3-fl2va,wan2.2-i2v-a14b-4step,ltx-2.3-22b
```

Add `--offload` or `--low-vram` on tight GPU memory. Put the worker's address into `CHATVIDEO_LOCAL_WORKERS` and the web app shows the local channels.

## Configuration

Configuration is managed by ChatEnv (config name `chatvideo`); the service reads the same variables from its environment. Secrets live only in the env file, never in docs or the repository.

| Variable | Purpose |
| --- | --- |
| `CHATVIDEO_HOME` | Root for the database and media. |
| `CHATVIDEO_PUBLIC_ORIGIN` | Browser origin trusted by ChatLogin. |
| `CHATVIDEO_LOGIN_INSTANCE` | ChatLogin managed-users instance name. |
| `CHATVIDEO_ARK_API_KEY` / `_API_BASE` | Volcengine Ark. |
| `CHATVIDEO_DASHSCOPE_API_KEY` / `_API_BASE` | Alibaba Cloud DashScope. |
| `CHATVIDEO_KLING_API_KEY` / `CHATVIDEO_KLING_API_BASE` | Kling developer API. Use the matching region. |
| `CHATVIDEO_CHATIMG_URL` / `CHATVIDEO_CHATVOICE_WEB_URL` | Optional workbench links. |
| `CHATVIDEO_MINIMAX_API_KEY` / `_API_BASE` | MiniMax. |
| `CHATVIDEO_VIDU_API_KEY` / `_API_BASE` | ShengShu Vidu (reserved, default `https://api.vidu.cn/ent/v2`). |
| `CHATVIDEO_PIXVERSE_API_KEY` / `_API_BASE` | AIsphere PixVerse / 拍我 AI (reserved, default `https://app-api.pixverse.ai`). |
| `CHATVIDEO_GEMINI_API_KEY` | Gemini (reserved). |
| `CHATVIDEO_LOCAL_WORKERS` | Local workers, JSON: `[{id,label,url,token}]`. |
| `CHATVIDEO_CHATVOICE_URL` / `_API_KEY` | Narration (ChatVoice). |
| `CHATVIDEO_MONTHLY_BUDGET` / `CHATVIDEO_USER_MONTHLY_BUDGET` | Site-wide and per-user monthly cap (CNY). |
| `CHATVIDEO_PAID_ROLES` | Roles allowed to start paid jobs. |
| `CHATVIDEO_DEMO_CHANNELS` | `1` enables the demo channels. |
| `CHATVIDEO_DEMO_DIR` | Optional directory with `manifest.json` and clips for the `#/demos` side-by-side comparison page (default `<CHATVIDEO_HOME>/demos`). |
| `CHATVIDEO_FFMPEG` | ffmpeg binary; default is the bundled static build, then PATH. |

The worker process also reads `CHATVIDEO_WORKER_TOKEN` (access token) and `CHATVIDEO_WORKER_DIR` (work directory); weight downloads read `CHATVIDEO_MODELS_DIR` and `CHATVIDEO_HF_ENDPOINT`.

## Workflow Blueprint

The storyboard's first/last-frame chain and composition are implemented; review links and final delivery are still planned. See `docs/workflow-blueprint.md`.

## CLI Contract

ChatVideo uses the shared `add_tree_option()` from `chatstyle>=0.2.0,<0.3.0` for `--tree` / `--tree-brief`; it does not maintain a package-local tree renderer. When adding a command, update the real Click registry first, then sync the README, the MkDocs CLI tree and the tests.

## Layout

- `src/chatvideo/`: package source (`cli.py`, `catalog.py`, `models.py`, `jobs.py`, `storyboard.py`, `providers/`, `web/`, `worker/`)
- `tests/`: tests
- `docs/`: MkDocs documentation

## Development Notes

See `DEVELOP.md` and `AGENTS.md` before extending.
