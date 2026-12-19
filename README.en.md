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

ChatArch image and video generation workbench: one entry point to several cloud models and local GPU models, with a storyboard that turns keyframes into one narrated, subtitled video.

## Features

- Capabilities: text-to-image, image edit, text-to-video, image-to-video, first/last-frame video, reference-image video.
- Cloud channels: Kling, Volcengine Ark (Seedance / Seedream), Alibaba Cloud DashScope (Wan / Qwen-Image), MiniMax Hailuo; Gemini is registered but not integrated yet.
- Local channels: diffusers on a GPU host running Wan 2.1 / 2.2 and Qwen-Image models.
- Demo channels: free ffmpeg placeholders, for tests and previews only.
- Web app (`chatvideo serve`): Home, Image, Video, Storyboard, Library and Channels pages; a job dock updated over SSE; monthly budgets and paid roles; accounts managed by ChatLogin.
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
chatvideo image gen "an orange cat running in the rain" --out cat.png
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
| `CHATVIDEO_KLING_ACCESS_KEY` / `_SECRET_KEY` / `_API_BASE` | Kling. |
| `CHATVIDEO_MINIMAX_API_KEY` / `_API_BASE` | MiniMax. |
| `CHATVIDEO_GEMINI_API_KEY` | Gemini (reserved). |
| `CHATVIDEO_LOCAL_WORKERS` | Local workers, JSON: `[{id,label,url,token}]`. |
| `CHATVIDEO_CHATVOICE_URL` / `_API_KEY` | Narration (ChatVoice). |
| `CHATVIDEO_MONTHLY_BUDGET` / `CHATVIDEO_USER_MONTHLY_BUDGET` | Site-wide and per-user monthly cap (CNY). |
| `CHATVIDEO_PAID_ROLES` | Roles allowed to start paid jobs. |
| `CHATVIDEO_DEMO_CHANNELS` | `1` enables the demo channels. |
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
