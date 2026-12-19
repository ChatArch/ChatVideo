# ChatVideo 文档

ChatVideo 是 ChatArch 的图片与视频生成工作台：一个入口调用可灵、火山方舟（Seedance / Seedream）、阿里云百炼（万相 / 千问图像）、MiniMax 海螺等云端模型和本地 GPU 模型，把有序关键图串成故事板，合成一部带旁白和字幕的视频。线上实例：<https://video.public.wzhecnu.cn>。

站点入口：<https://arch.gh.wzhecnu.cn/ChatVideo/>

## 选择入口

<div class="grid cards" markdown>

-   **看当前命令**

    `serve`、`channels`、`image gen`、`video gen`、`job`、`concat`、`worker`。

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
| 预留 | 已登记但尚未接入的模型（如 Gemini），不参与路由。 |

`--channel auto` 先走云端接口，再走本地 GPU，最后是免费演示通道。

## 配置

配置由 ChatEnv 管理（配置名 `chatvideo`），服务读取同名环境变量；密钥只放在环境文件里。

| 变量 | 用途 |
| --- | --- |
| `CHATVIDEO_HOME`、`CHATVIDEO_PUBLIC_ORIGIN`、`CHATVIDEO_LOGIN_INSTANCE` | 数据目录、ChatLogin 信任的来源、托管用户实例名。 |
| `CHATVIDEO_ARK_API_KEY`、`CHATVIDEO_DASHSCOPE_API_KEY`、`CHATVIDEO_MINIMAX_API_KEY`、`CHATVIDEO_GEMINI_API_KEY` | 各云端服务商的密钥；另有对应的 `_API_BASE`（Gemini 除外）。 |
| `CHATVIDEO_KLING_ACCESS_KEY`、`CHATVIDEO_KLING_SECRET_KEY`、`CHATVIDEO_KLING_API_BASE` | 可灵。 |
| `CHATVIDEO_LOCAL_WORKERS` | 本地 worker 列表（JSON：`[{id,label,url,token}]`）。 |
| `CHATVIDEO_CHATVOICE_URL`、`CHATVIDEO_CHATVOICE_API_KEY` | 旁白配音。 |
| `CHATVIDEO_MONTHLY_BUDGET`、`CHATVIDEO_USER_MONTHLY_BUDGET`、`CHATVIDEO_PAID_ROLES` | 月预算（元）与可发起付费任务的角色。 |
| `CHATVIDEO_DEMO_CHANNELS`、`CHATVIDEO_FFMPEG` | 启用演示通道；指定 ffmpeg。 |

## 阅读路线

| 想确认什么 | 推荐页面 |
| --- | --- |
| 当前真实命令面 | [CLI 树](cli-tree.md) |
| 三图关键帧如何生成一个视频 | [工作流蓝图](workflow-blueprint.md#chatvideo-generate-frames) |
| 哪些已实现、哪些仍是规划 | [工作流蓝图](workflow-blueprint.md#implemented-vs-planned) |
