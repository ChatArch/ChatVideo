# ChatVideo CLI 树

这页列出当前已实现的命令。ChatVideo 使用共享的 `chatstyle.add_tree_option()` 从真实 Click 注册面生成命令树。

- `chatvideo --tree` 显示参数签名，适合接口审查。
- `chatvideo --tree-brief` 保留相同节点和说明，但省略参数签名。

## 完整命令树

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

## 简洁命令树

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

## 命令说明

| 命令 | 作用 |
| --- | --- |
| `serve` | 启动网站（ChatLogin 账号、任务、故事板），默认 `127.0.0.1:18095`。 |
| `channels` | 列出通道及其状态、价格说明；`--capability` 按能力筛选，`--json` 输出 JSON。 |
| `kling account / models / gen` | 本机个人账号。仅 `gen --submit` 提交付费任务。 |
| `kling collect` | 按镜号收取个人 CLI 已有视频，重跑时校验下载记录。 |
| `video gen` | 文生视频；`--first` 为图生视频，`--first` + `--last` 为首尾帧，`--ref` 可重复，为参考图生视频。 |
| `job list` / `job show` | 查看最近任务与单个任务的输出。 |
| `concat` | 把本地多个片段拼成一个 mp4，统一尺寸、帧率和音频，可选淡入淡出转场。 |
| `worker serve` | 在 GPU 主机上启动本地模型服务（支持 `diffusers` 与 `--backend comfy` ComfyUI 桥接）。 |
| `worker pull` | 下载本地模型权重，可指定镜像端点。 |

生成命令共用的选项：`--channel`（通道 id 或 `auto`）、`--param key=value`（比例、时长、分辨率等）、`--owner`、`--no-wait`（只入队，由运行中的网站执行）、`--out`（把结果复制到指定位置）。输入图可以是素材 id 或本地文件路径。

## 更新规则

- 新增命令时，先让 `chatvideo --tree` / `chatvideo --tree-brief` 反映真实注册面，再同步这页、README 和测试。
- 上面两个代码块必须与 `render_click_tree(main, root_name="chatvideo")` 及其 `brief=True` 版本逐字一致，由测试检查。
