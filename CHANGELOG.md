# 更新日志

## 2026-12-27 · 0.6.0

- 视频审片的修改意见支持按时间点录音或选取音频，显示当前台词、音量与时长，可试听、重录和下载 WAV。
- 录音随标记保存，按账号和视频隔离。旧标记可直接补录，修改备注和圈画时保留录音。删除标记或素材会同步清理对应录音。

## 2026-12-25 · 0.5.1

- 预留生数 Vidu（`vidu:viduq4-preview`、`vidu:viduq3-pro`、`vidu:viduq3-turbo`）与爱诗 拍我 AI / PixVerse（`pixverse:pixverse-v7`、`pixverse:pixverse-v6-max`、`pixverse:pixverse-v6`）模型通道（状态 `unintegrated`，不参与自动路由）。
- 在 `ChatVideoConfig` 与 `Settings` 中新增对应 ChatEnv 配置位：`CHATVIDEO_VIDU_API_KEY` / `CHATVIDEO_VIDU_API_BASE`、`CHATVIDEO_PIXVERSE_API_KEY` / `CHATVIDEO_PIXVERSE_API_BASE`。

## 2026-12-24 · 0.5.0

- 新增 ComfyUI GPU Worker 桥接后端（`chatvideo worker serve --backend comfy --comfy-url ...`），复用标准 `/v1/info` 与 `/v1/jobs` 协议、零重型依赖，支持原生音画输出与首尾帧。
- 正式接入并登记经单卡 24GB 实测验证的本地开源模型通道：`local:minimax-h3-turbo`（8 步原生 32kHz 立体声）、`local:minimax-h3-fl2va`（20 步精修）、`local:wan2.2-i2v-a14b-4step`（Apache-2.0 4 步 LightX2V）、`local:ltx-2.3-22b`（原生 48kHz 音频 + 2× 超分），同步更新中英文选型指南。
- 新增工作台「模型案例」对比页（`#/demos`、深链 `/demos/{case_id}` 与受鉴权保护的 `/api/demos` 媒体接口），支持按 `CHATVIDEO_DEMO_DIR` 加载多模型对比案例集、同步播放/暂停/重头同步、单卡 Solo 听音切换及评分指标总表。

## 2026-12-22 · 0.4.2

- 新增 `chatvideo kling usage`，只读查询可灵开发者 API 资源包的分项余量、状态和有效期，标明统计延迟。个人灵感值仍用 `chatvideo kling account` 查询。

## 2026-12-22 · 0.4.1

- 新增 `chatvideo kling collect`，可按任务 ID、镜号或清单批量收取个人可灵视频。支持分项续查、严格核对官方无水印地址、视频首帧解码检查和 SHA-256 校验，成功镜头不受其他任务失败影响。

## 2026-12-21 · 0.4.0

- 新增审片页、双帧对比、时间轴标记、手绘圈注、截图及标记导出。支持从素材库和故事板成片打开。
- 每位审阅者独立保存标记。视频预览帧、备注和圈画沿用 ChatLogin 鉴权，写入校验 CSRF。删除源素材后清理对应标记。
- 支持显示与成片绑定的章节和双语台词。命令行参数保持不变。

## 2026-12-21 · 0.3.1

- CLI 和 Web 共用任务库时，在一个数据库事务内预留预算并入队。任务只能由一端领取，避免同一任务重复提交或重复保存结果。服务重启时，对提交状态不明的付费任务先提示核账。

## 2026-12-21 · 0.3.0

- 视频工作台整合视频创作、素材、故事板、任务与通道，保留图片作为视频输入。独立生图与改图迁至 ChatImg，原 `chatvideo image gen` 改用 `chatimg gen`，改图使用 `--reference`。
- 支持可灵网页手动交接、本机官方 CLI、开发者 API（含 4.5 Preview）与百炼指定通道。原 AK/SK 配置请更新为 `CHATVIDEO_KLING_API_KEY`。
- 新增批次报价、待执行预算检查、故事板预检及图片和语音工作台链接。

## 2026-12-18

### 新增

- 发布 `0.2.0`：ChatVideo 成为图片与视频生成工作台，支持文生图、改图、文生视频、图生视频、首尾帧视频和参考图生视频。
- 云端通道：可灵、火山方舟（Seedance / Seedream）、阿里云百炼（万相 / 千问图像）、MiniMax 海螺；Gemini 先登记为“预留”。本地通道：GPU worker 上的 diffusers Wan 2.1 / 2.2 与 Qwen-Image；另有免费的 ffmpeg 演示通道。
- 网站 `chatvideo serve`（`.[web]`）：首页、图片、视频、故事板、素材库、模型通道；任务面板经 SSE 实时更新；按月预算与付费角色；账号由 ChatLogin 管理。
- 故事板：镜头用首尾帧相连，支持关键帧模式和接力模式；合成支持淡入淡出、ChatVoice 旁白、字幕和背景音乐。
- 新命令：`serve`、`channels`、`image gen`、`video gen`、`job list` / `job show`、`concat`、`worker serve`、`worker pull`；`--tree` / `--tree-brief` 随之更新。
- 配置由 ChatEnv 的 `ChatVideoConfig` 管理，变量统一以 `CHATVIDEO_` 开头。
- 可选依赖 `web`（网站）与 `worker`（GPU 主机）。

### 变更

- 引入 ChatEnv 与 ChatLogin 依赖；此前“不引入 ChatEnv”的说明作废。
- 重写中英文 README、文档首页和 CLI 树页；工作流蓝图标出已实现与规划中的部分。

## 2026-08-22

### 新增

- 准备 `0.1.2` patch 版本：新增 `chatvideo --tree-brief`，与完整树保持同一真实 Click 注册面。
- 增加 Python 3.10-3.12 的 installed CLI、构建产物、Twine 和独立 wheel CLI CI 验收。

### 变更

- 用 `chatstyle>=0.2.0,<0.3.0` 的共享 `add_tree_option()` 替换包内 tree renderer，并显式固定 root command 名称为 `chatvideo`。
- 同步中英文 README、MkDocs CLI 树、开发说明和 contract tests；当前没有 env/profile/config 行为，继续不引入 ChatEnv。

## 2026-08-12

### 新增

- 准备 `0.1.1` patch 版本：新增 `chatvideo --tree`，从真实 Click 注册面生成当前 root-only CLI 树。
- 增加发布/文档 workflow contract 测试，锁定 tag-only OIDC 发布、默认分支 ancestor guard、Preview Docs 从 `mkdocs.yml site_url` 派生 URL。

### 变更

- 继续保持 ChatVideo 当前没有视频业务子命令；工作流规划保留在文档里，不包装成 `design` 或 `generate` CLI。
- MkDocs Material 启用 emoji renderer baseline，并收紧 docs extra 版本窗口。
- 移除未使用的 ChatStyle/ChatEnv 运行时依赖，当前 CLI 仅依赖 Click。

## 2026-07-18

### 新增

- 在 `0.0.1` 占名版本之后，发布第一个真实 ChatVideo 包版本。
- 增加 MkDocs Material 文档站结构，包括中英文首页、工作流蓝图页面、Preview Docs、Deploy Docs 和严格文档构建。
- 记录隐私安全的工作流蓝图，覆盖剪辑、文生视频、图生视频、首尾帧生成、review 发布和最终交付。
- 明确当前图片到视频模型：三张有序关键帧会拆成相邻首尾帧片段，review 通过后再组装成一个视频。

### 变更

- 按 ChatArch MkDocs hub/card 风格对齐文档首页和命令文档，补充第一等 CLI 树页面和正式能力边界。
- 移除只输出文档内容的 `chatvideo design` CLI；在真实视频操作实现前，工作流规划只保留在文档里。

### 修复
