# ChatVideo 文档

ChatVideo 是 ChatArch 的视频工作台：一个入口调用可灵、火山方舟（Seedance）、阿里云百炼（万相）、MiniMax 海螺等云端模型和本地 GPU 模型，把有序关键图串成故事板，合成一部带旁白和字幕的视频。线上实例：<https://video.public.wzhecnu.cn>。

站点入口：<https://arch.gh.wzhecnu.cn/ChatVideo/>

[按镜头选择模型与验证 GPU 通道](models.md)

## 视频审片

从「视频审片」切换素材，或在素材库与故事板成片上选择「审片」。链接 `/review/{asset_id}` 支持登录后返回。空格播放或暂停，方向键前后 5 秒，逗号和句号逐帧移动。可用帧率来自视频信息，缺少时按 25 fps 估算。点「对比」固定当前画面，再跳到另一帧。按 M 暂停并标记，可在画面上圈画、写备注或直接保存。按 S 下载带当前圈画的原尺寸 PNG。标记可重新打开、修改、标为已处理、删除或导出 JSON。标记随账号和视频保存，截图由源视频按时间点取得。原视频保持不变。

### 给修改意见附一段录音

按 **M** 新建标记，或点开已有标记。当前画面有台词时，编辑框会显示原句。点「开始录音」并允许麦克风，念完后点「停止录音」。可以先试听、重录，也可以选择或粘贴已有音频文件。点「保存标记」才会上传录音。每个标记可留一段，最长 60 秒，文件导入上限为 16 MiB。浏览器录音需要 HTTPS 或 localhost。

重新打开标记即可下载带时间点的 WAV（48 kHz、单声道、16 位 PCM）。改文字或圈画会保留原录音。点「移除录音」再保存可单独去掉音频。取消编辑保留上次保存的版本。删除标记会一并删除其录音。每位审阅者在每条视频中可保存合计 128 MiB 的录音。导出标记的 JSON 包含录音时长和大小，音频需单独下载。原视频不会自动换音。

## 视频素材与可灵计费

独立生图、改图由 [ChatImg](https://github.com/ChatArch/ChatImg) 提供，使用 `chatimg gen`，改图加 `--reference`。已有图片可直接作为首尾帧或参考图上传。旁白由 [ChatVoice](https://github.com/ChatArch/ChatVoice) 提供。

- 网页创作可复制提示词后打开可灵，在官网上传素材、确认扣点、提交。工作台不会读取官网登录态，赠点适用范围以结算页为准。
- 个人付费积分通过本机官方 CLI 使用。安装 `@klingai/cli-cn` 或 `@klingai/cli-global` 后执行 `kling login`，再用 `chatvideo kling account` 和 `chatvideo kling models` 查看账号与模型。`chatvideo kling gen "镜头缓慢推近"` 只预览命令，加 `--submit` 才提交。此渠道独立于服务器预算。
- 开发者 API 单独计费。使用 `video gen --channel` 指定 `kling:kling-4.5-preview`（需账号有权限）、`kling:kling-4.0` 或 `kling:kling-4.0-flash`。百炼文生视频配置 `CHATVIDEO_DASHSCOPE_API_KEY`，手选 `dashscope:kling/kling-v4-video-generation`。提交前报价为估算，实际以服务商结算为准。

### 开发者 API 资源包

用 `chatvideo kling usage` 查开发者 API 资源包，个人灵感值仍用 `chatvideo kling account` 查询。用量命令只向配置的北京或新加坡官方端点发送一次 [GET /account/costs](https://kling.ai/document-api/apiReference/accountInfoInquiry)，不打开本地任务库或提交任务。未配置开发者密钥时，返回 `status=not_configured`、`packages=null` 和非零退出码。

默认查询近 30 天。自选窗口同时传入 `--start-ms` 和 `--end-ms`，使用 Unix 毫秒时间戳。JSON 按包列出 `remaining_quantity`、状态、有效期、档位和可识别的模型名。成功返回空列表仅说明该窗口未返回资源包。不同包不直接相加，也不能当成实时可用额度。官方注明统计延迟 12 小时，请求频率每秒最多一次。

### 批量收取可灵视频

在本机登录可灵官方 CLI 后，保存每次生成返回的 `generationId`。按镜号从已有任务收片，无需开发者 API 密钥。该命令只调用 `kling query_tasks`，不会提交、升级或重拍。网页文件名和 ChatVideo 服务端的 job ID 不能代替 `generationId`。

```bash
chatvideo kling collect 01=ID_A 02=ID_B --out takes --poll 60 --no-watermark
chatvideo kling collect --manifest shots.json --out takes --poll 60 --no-watermark
```

两种输入等价。`shots.json` 是 UTF-8 对象 `{"01":"ID_A","02":"ID_B"}`。也可直接传 ID，目录名由 ID 摘要生成。默认先查所有任务一次，`--poll` 按待完成任务分别等待 0–3600 秒，网络传输另计。指定 `--no-watermark` 时，每份作品必须有官方无水印地址，缺失或回退时该镜头不会入库。这项检查依据官方返回的字段，交付前还应回看画面。

下载成功后按镜号保存为 `takes/01/01.mp4`、`takes/01/02.mp4` 等。每个目录含 `receipt.json`。重跑会核对任务摘要、文件大小与 SHA-256，跳过已完成镜头。已有同名目录冲突或文件校验失败时换新镜号或新输出目录。输出 JSON 中包含相对路径和各镜头状态。只要一项未完成就返回非零，已收片段保留。对 `pending` 或 `timeout` 可用原命令续查。

## 选择入口

<div class="grid cards" markdown>

-   **看当前命令**

    `serve`、`channels`、`kling`、`video gen`、`job`、`concat`、`worker`。

    [查看 CLI 树](cli-tree.md)

-   **理解故事板**

    三张有序关键图拆成相邻首尾帧片段，再合成一个视频。

    [查看工作流蓝图](workflow-blueprint.md#chatvideo-generate-image)

-   **首尾帧分段**

    关键帧模式与接力模式两种出片方式。

    [查看首尾帧蓝图](workflow-blueprint.md#chatvideo-generate-frames)

-   **实现与规划**

    哪些已经实现，哪些仍在规划。

    [查看交付边界](workflow-blueprint.md#review-to-final)

</div>

## 快速开始

```bash
pip install -e ".[web]"      # 网站与云端通道
pip install -e ".[worker]"   # GPU 主机上再装，用于本地模型
chatvideo channels           # 查看通道状态
chatvideo serve              # 启动网站，默认 127.0.0.1:18095
chatvideo worker serve --models wan2.2-ti2v-5b   # 在 GPU 主机上启动本地模型服务
chatvideo worker serve --backend comfy --comfy-url http://127.0.0.1:8188 --models minimax-h3-turbo,wan2.2-i2v-a14b-4step  # ComfyUI 桥接模式
```

命令树：

```bash
chatvideo --tree
chatvideo --tree-brief
```

## 通道状态

| 状态 | 含义 |
| --- | --- |
| 可用 | 最近一次真实调用成功。 |
| 未验证 | 已配置，但近期没有成功调用的记录。 |
| 失败 | 最近一次调用失败，片刻后恢复为“未验证”。 |
| 未配置 | 缺少该服务商的密钥或地址。 |
| 预留 | 已登记但尚未接入的模型（如 Vidu、拍我 AI、Gemini），不参与路由。 |

`--channel auto` 先走云端接口，再走本地 GPU，最后是免费演示通道。

## 配置

配置由 ChatEnv 管理（配置名 `chatvideo`），服务读取同名环境变量；密钥只放在环境文件里。

| 变量 | 用途 |
| --- | --- |
| `CHATVIDEO_HOME`、`CHATVIDEO_PUBLIC_ORIGIN`、`CHATVIDEO_LOGIN_INSTANCE` | 数据目录、ChatLogin 信任的来源、托管用户实例名。 |
| `CHATVIDEO_ARK_API_KEY`、`CHATVIDEO_DASHSCOPE_API_KEY`、`CHATVIDEO_MINIMAX_API_KEY`、`CHATVIDEO_VIDU_API_KEY`、`CHATVIDEO_PIXVERSE_API_KEY`、`CHATVIDEO_GEMINI_API_KEY` | 各云端服务商的密钥（Vidu、拍我 AI 与 Gemini 当前为预留）；另有对应的 `_API_BASE`（Gemini 除外）。 |
| `CHATVIDEO_KLING_API_KEY` / `CHATVIDEO_KLING_API_BASE` | 可灵开发者 API，按账户选择区域。 |
| `CHATVIDEO_CHATIMG_URL` / `CHATVIDEO_CHATVOICE_WEB_URL` | 可选的图片、语音工作台入口。 |
| `CHATVIDEO_LOCAL_WORKERS` | 本地 worker 列表（JSON：`[{id,label,url,token}]`）。 |
| `CHATVIDEO_CHATVOICE_URL`、`CHATVIDEO_CHATVOICE_API_KEY` | 旁白配音。 |
| `CHATVIDEO_MONTHLY_BUDGET`、`CHATVIDEO_USER_MONTHLY_BUDGET`、`CHATVIDEO_PAID_ROLES` | 月预算（元）与可发起付费任务的角色。 |
| `CHATVIDEO_DEMO_CHANNELS`、`CHATVIDEO_DEMO_DIR`、`CHATVIDEO_FFMPEG` | 启用演示通道；指定模型案例对比目录（`#/demos`）；指定 ffmpeg。 |

## 阅读路线

| 想确认什么 | 推荐页面 |
| --- | --- |
| 当前真实命令面 | [CLI 树](cli-tree.md) |
| 三图关键帧如何生成一个视频 | [工作流蓝图](workflow-blueprint.md#chatvideo-generate-frames) |
| 哪些已实现、哪些仍是规划 | [工作流蓝图](workflow-blueprint.md#implemented-vs-planned) |
