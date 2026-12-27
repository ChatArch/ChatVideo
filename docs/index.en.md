# ChatVideo Documentation

ChatVideo is ChatArch's video workbench: one entry point to Kling, Volcengine Ark (Seedance), Alibaba Cloud DashScope (Wan), MiniMax Hailuo and local GPU models. It turns ordered keyframes into a storyboard and composes one narrated, subtitled video. Hosted instance: <https://video.public.wzhecnu.cn>.

Site entry: <https://arch.gh.wzhecnu.cn/ChatVideo/>

[Choose a model and verify GPU support](models.md)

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

## Choose An Entry Point

<div class="grid cards" markdown>

-   **See The Commands**

    `serve`, `channels`, `kling`, `video gen`, `job`, `concat`, `worker`.

    [Open the CLI tree](cli-tree.md)

-   **Understand The Storyboard**

    Three ordered keyframes become adjacent first/last-frame segments and then one video.

    [Open the workflow blueprint](workflow-blueprint.md#chatvideo-generate-image)

-   **First/Last-Frame Segments**

    Keyframe mode and relay mode.

    [Open the frame blueprint](workflow-blueprint.md#chatvideo-generate-frames)

-   **Implemented vs Planned**

    What exists today and what is still planned.

    [Open the delivery boundary](workflow-blueprint.md#review-to-final)

</div>

## Quick Start

```bash
pip install -e ".[web]"      # web app and cloud channels
pip install -e ".[worker]"   # additionally on a GPU host, for local models
chatvideo channels           # channel states
chatvideo serve              # start the web app, default 127.0.0.1:18095
chatvideo worker serve --models wan2.2-ti2v-5b   # on a GPU host: local model service
chatvideo worker serve --backend comfy --comfy-url http://127.0.0.1:8188 --models minimax-h3-turbo,wan2.2-i2v-a14b-4step  # ComfyUI bridge backend
```

Command trees:

```bash
chatvideo --tree
chatvideo --tree-brief
```

## Channel States

| State | Meaning |
| --- | --- |
| Available (可用) | The latest real call succeeded. |
| Unverified (未验证) | Configured, but no recent successful call. |
| Failed (失败) | The latest call failed; it reverts to unverified shortly. |
| Unconfigured (未配置) | The provider's key or endpoint is missing. |
| Reserved (预留) | Registered but not integrated (for example Vidu, PixVerse and Gemini); never routed to. |

`--channel auto` routes cloud APIs first, then local GPU workers, then the free demo channels.

## Configuration

Configuration is managed by ChatEnv (config name `chatvideo`); the service reads the same variables from its environment. Secrets live only in the env file.

| Variable | Purpose |
| --- | --- |
| `CHATVIDEO_HOME`, `CHATVIDEO_PUBLIC_ORIGIN`, `CHATVIDEO_LOGIN_INSTANCE` | Data directory, origin trusted by ChatLogin, managed-users instance name. |
| `CHATVIDEO_ARK_API_KEY`, `CHATVIDEO_DASHSCOPE_API_KEY`, `CHATVIDEO_MINIMAX_API_KEY`, `CHATVIDEO_VIDU_API_KEY`, `CHATVIDEO_PIXVERSE_API_KEY`, `CHATVIDEO_GEMINI_API_KEY` | Provider keys (Vidu, PixVerse and Gemini are currently reserved); each has a matching `_API_BASE` (except Gemini). |
| `CHATVIDEO_KLING_API_KEY` / `CHATVIDEO_KLING_API_BASE` | Kling developer API. Use the matching region. |
| `CHATVIDEO_CHATIMG_URL` / `CHATVIDEO_CHATVOICE_WEB_URL` | Optional workbench links. |
| `CHATVIDEO_LOCAL_WORKERS` | Local workers (JSON: `[{id,label,url,token}]`). |
| `CHATVIDEO_CHATVOICE_URL`, `CHATVIDEO_CHATVOICE_API_KEY` | Narration. |
| `CHATVIDEO_MONTHLY_BUDGET`, `CHATVIDEO_USER_MONTHLY_BUDGET`, `CHATVIDEO_PAID_ROLES` | Monthly caps (CNY) and roles allowed to start paid jobs. |
| `CHATVIDEO_DEMO_CHANNELS`, `CHATVIDEO_DEMO_DIR`, `CHATVIDEO_FFMPEG` | Enable demo channels; showcase comparison directory (`#/demos`); ffmpeg binary. |

## Reading Path

| What to confirm | Page |
| --- | --- |
| The real command surface | [CLI tree](cli-tree.md) |
| How three keyframes become one video | [Workflow blueprint](workflow-blueprint.md#chatvideo-generate-frames) |
| What is implemented and what is planned | [Workflow blueprint](workflow-blueprint.md#implemented-vs-planned) |
