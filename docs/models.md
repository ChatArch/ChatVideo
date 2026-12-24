# 按镜头选择视频模型

适用 ChatVideo 0.5.1。先看手里的素材与是否需要原生人声对白，再选模型。已有分镜时，建议先试一段 3–4 秒动作，检查首帧、人物、小道具和声音，再决定是否批量提交。生数 Vidu（Q4/Q3）与拍我 AI / PixVerse（V7/V6）已在模型目录与 ChatEnv 中预留配置位，待接入官方 API 后启用。

| 输入与目标 | 云端候选 | 本地 GPU worker（Diffusers / ComfyUI 桥接） |
|---|---|---|
| 提示词试运镜 | 可灵、Seedance、万相、MiniMax H3 | `minimax-h3-turbo`（有声）、`ltx-2.3-22b`（有声）、`wan2.2-ti2v-5b`（无声） |
| 一张首帧驱动动作（含日语/中文对白） | 可灵 4.5 Preview、Seedance、MiniMax H3 | **首选 `minimax-h3-turbo`**（8 步，32kHz 立体声）或 `minimax-h3-fl2va`（20 步） |
| 一张首帧驱动动作（纯无声 / Apache-2.0） | 万相 I2V、可灵 4.0 | **首选 `wan2.2-i2v-a14b-4step`**（4 步 LightX2V）或 `wan2.2-i2v-a14b` |
| 首尾两帧衔接重拍 | 可灵 4.5 Preview、Seedance、万相 KF2V | `minimax-h3-turbo` / `minimax-h3-fl2va`（有声），无声可选 `wan2.2-i2v-a14b-4step` 或 `wan2.1-flf2v-14b` |
| 多张参考图保持角色 | 可灵 4.0、Seedance、MiniMax H3 | 当前本地无 ref2v 实现 |

表中云端能力按 ChatVideo 开发者通道登记。个人可灵 CLI 的 `gen` 只暴露首尾帧选项，网页、个人 CLI 和开发者 API 分开核价。

## 单卡 RTX 3090 24GB 实测参考（2026-12）

在单卡 RTX 3090 24GB + ComfyUI `v0.50.0`（`comfy-aimdo` 动态显存卸载）+ 共享存储 `/nfs/pretrains` 上，针对二次元定稿分镜的横向实测表现：

- **`minimax-h3-turbo`（8 步，`int8_convrot` + `qwen3vl_32b_nvfp4_awq`）**：单镜 3–4.5s 仅 **86–108s**（24fps，960×544/640，峰值 ~23.5 GiB），原生 32kHz 日语对白口型精准、角色发饰与五指一致性最佳。注意：许可为 MiniMax H3 Community License（中国大陆 <$20M 商用可用，美/欧/英/韩除外）；无台词镜头避免提示“笑声”以免幻觉人声。
- **`minimax-h3-fl2va`（20 步）**：单镜 ~232s，画面精细度与 8 步版相近，适合精修定稿镜。
- **`wan2.2-i2v-a14b-4step`（Apache-2.0，4 步 LightX2V）**：单镜 **88–90s**（16fps，无声，峰值 ~23.5 GiB），在无原生 FP8 硬件的 Ampere 卡上比 20 步标准版（~12 分钟）快 8× 且动作与表情更稳。
- **`ltx-2.3-22b`（LTX Community License）**：热态 **64–74s** 最快（24fps + 48kHz 音频），适合快速草稿试镜；但在二次元分镜上容易出现人物转头漂移、烧录乱码字幕与多余配乐。

## 核实可用性

1. 在实际提交任务的环境运行 `chatvideo channels`。`unintegrated` 表示预留未接入，`unconfigured` 表示缺配置。
2. 在 GPU 主机上启动 worker：
   - **ComfyUI 桥接模式**（推荐，支持 MiniMax-H3、Wan 2.2 4-step、LTX-2.3，无需在 ChatVideo 环境安装 PyTorch）：
     ```bash
     chatvideo worker serve --backend comfy --comfy-url http://127.0.0.1:8188 \
       --models minimax-h3-turbo,minimax-h3-fl2va,wan2.2-i2v-a14b-4step,ltx-2.3-22b
     ```
   - **Diffusers 内置模式**：
     ```bash
     chatvideo worker serve --models wan2.2-ti2v-5b --device cuda:0
     ```
3. 用 `CHATVIDEO_WORKER_TOKEN` 保护接口，在服务端 `CHATVIDEO_LOCAL_WORKERS` 填入 `url`、`token` 与 `models`，通过带认证的 `GET /v1/info` 核对模型列表与显存。
4. 固定本地通道试片（`auto` 优先云端，私有素材请显式指定 `local:`）：

```bash
chatvideo video gen "固定机位，人物清晰说出日语台词" --first frame.png \
  --channel local:minimax-h3-turbo --param duration=4 \
  --param resolution=544p --param seed=42 --out shot-test.mp4
```

也可以在工作台「模型案例」（`#/demos`）中加载 `CHATVIDEO_DEMO_DIR` 多模型对照案例集，同步播放并独奏各模型音轨进行直观选型。
