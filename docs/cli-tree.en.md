# ChatVideo CLI Tree

This page lists the commands that are implemented today. ChatVideo uses the shared `chatstyle.add_tree_option()` to generate the tree from the real Click registry.

- `chatvideo --tree` shows parameter signatures, for interface review.
- `chatvideo --tree-brief` keeps the same nodes and descriptions without signatures.

## Full Tree

```text
chatvideo
├── --help  # Show this message and exit.
├── --version  # Show the version and exit.
├── --tree  # Print the registered CLI tree and exit.
├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.
├── channels [--capability CAPABILITY] [--json]  # List channels: configured, reserved, price notes.
├── concat <CLIPS...> [--out OUT] [--ratio RATIO] [--transition TRANSITION]  # Join local clips into one mp4 (normalised size, fps and audio).
├── job  # Inspect jobs.
│   ├── list [--limit LIMIT]  # Recent jobs.
│   └── show <JOB-ID>  # One job with its outputs.
├── kling  # Personal Kling CLI and read-only developer API usage.
│   ├── account  # Show membership and usable credits for the signed-in CLI account.
│   ├── collect [TASKS...] [--manifest MANIFEST] [--out OUT] [--poll POLL] [--no-watermark]  # Collect existing Kling videos by generation ID or SHOT=ID without submitting jobs.
│   ├── gen <PROMPT> [--first FIRST] [--last LAST] [--model MODEL] [--duration DURATION] [--submit]  # Prepare or submit a video using the local paid account, outside server budgets.
│   ├── models  # Show account-specific model and parameter availability.
│   └── usage [--start-ms START-MS] [--end-ms END-MS]  # Read developer API resource packages (12h delay), separate from personal credits.
├── serve [--host HOST] [--port PORT]  # Run the web app (ChatLogin accounts, jobs, storyboard).
├── video  # Video generation.
│   └── gen [PROMPT] [--first FIRST] [--last LAST] [--ref REFS] [--channel CHANNEL] [--param PARAM] [--owner OWNER] [--no-wait] [--out OUT]  # Text, first-frame, first+last-frame or reference video.
└── worker  # Local GPU worker (runs on a GPU host, serves open-weight models).
    ├── pull <MODEL> [--endpoint ENDPOINT]  # Download a worker model's weights with curl (works through a mirror).
    └── serve [--host HOST] [--port PORT] [--models MODELS] [--backend BACKEND] [--comfy-url COMFY-URL] [--device DEVICE] [--offload] [--low-vram]  # Serve open-weight models over HTTP for the local channel.
```

## Brief Tree

```text
chatvideo
├── --help  # Show this message and exit.
├── --version  # Show the version and exit.
├── --tree  # Print the registered CLI tree and exit.
├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.
├── channels  # List channels: configured, reserved, price notes.
├── concat  # Join local clips into one mp4 (normalised size, fps and audio).
├── job  # Inspect jobs.
│   ├── list  # Recent jobs.
│   └── show  # One job with its outputs.
├── kling  # Personal Kling CLI and read-only developer API usage.
│   ├── account  # Show membership and usable credits for the signed-in CLI account.
│   ├── collect  # Collect existing Kling videos by generation ID or SHOT=ID without submitting jobs.
│   ├── gen  # Prepare or submit a video using the local paid account, outside server budgets.
│   ├── models  # Show account-specific model and parameter availability.
│   └── usage  # Read developer API resource packages (12h delay), separate from personal credits.
├── serve  # Run the web app (ChatLogin accounts, jobs, storyboard).
├── video  # Video generation.
│   └── gen  # Text, first-frame, first+last-frame or reference video.
└── worker  # Local GPU worker (runs on a GPU host, serves open-weight models).
    ├── pull  # Download a worker model's weights with curl (works through a mirror).
    └── serve  # Serve open-weight models over HTTP for the local channel.
```

## Commands

| Command | Purpose |
| --- | --- |
| `serve` | Start the web app (ChatLogin accounts, jobs, storyboard); default `127.0.0.1:18095`. |
| `channels` | List channels with their state and price notes; `--capability` filters, `--json` prints JSON. |
| `kling account / models / gen` | Personal CLI. Only `gen --submit` submits a paid task. |
| `kling collect` | Collect existing videos from the personal CLI. Verify the receipt on resume. |
| `video gen` | Text-to-video; `--first` makes image-to-video, `--first` + `--last` first/last-frame video, repeatable `--ref` reference video. |
| `job list` / `job show` | Recent jobs, and one job with its outputs. |
| `concat` | Join local clips into one mp4 with normalised size, frame rate and audio; optional crossfade. |
| `worker serve` | Start the local model service on a GPU host (`diffusers` or `--backend comfy` ComfyUI bridge). |
| `worker pull` | Download local model weights, optionally through a mirror endpoint. |

Options shared by the generation commands: `--channel` (channel id or `auto`), `--param key=value` (ratio, duration, resolution, ...), `--owner`, `--no-wait` (only enqueue; a running web app executes it), `--out` (copy the result). An input image is an asset id or a local file path.

## Update Rules

- When adding a command, make `chatvideo --tree` / `chatvideo --tree-brief` reflect the real registry first, then sync this page, the README and the tests.
- The two code blocks above must match `render_click_tree(main, root_name="chatvideo")` and its `brief=True` form exactly; a test checks this.
