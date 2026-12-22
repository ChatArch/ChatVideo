# 按镜头选择视频模型

适用 ChatVideo 0.4.2。先看手里的素材，再选模型。已有分镜时，建议先试一段 3 秒动作，检查首帧、人物、道具和声音，再决定是否批量提交。

| 输入与目标 | 云端候选 | 内置 GPU worker |
|---|---|---|
| 提示词试运镜 | 可灵、Seedance、万相、MiniMax H3 | `wan2.1-t2v-1.3b` 或 `wan2.2-ti2v-5b` |
| 一张首帧驱动动作 | 可灵 4.5 Preview、Seedance、万相 I2V | `wan2.2-ti2v-5b` 或 `wan2.2-i2v-a14b` |
| 首尾两帧衔接重拍 | 可灵 4.5 Preview、Seedance、万相 KF2V | 优先专用 `wan2.1-flf2v-14b`。A14B 也传入尾帧，需验证约束效果 |
| 多张参考图保持角色 | 可灵 4.0、Seedance、MiniMax H3 | 当前没有 ref2v 实现 |

表中云端能力按 ChatVideo 开发者通道登记。个人可灵 CLI 的 gen 只暴露首尾帧选项，网页、个人 CLI 和开发者 API 分开核价。需要原声时先核对具体模型和参数，内置 Wan 导出静音视频。

## 核实可用性

1. 在实际提交任务的环境运行 `chatvideo channels`。unintegrated 表示尚未接入，unconfigured 表示缺配置。通道显示已配置也无法证明权重可用。
2. 参照[安装说明](index.md)启动 GPU worker，用 CHATVIDEO_WORKER_TOKEN 保护接口。在客户端 CHATVIDEO_LOCAL_WORKERS 中填入对应 url、token 和实际 models 列表。通过带认证的 GET /v1/info 核对模型和显存。
3. 固定通道试片。以下命令会执行 GPU 推理。auto 优先云端，私有素材测试应显式指定 local 通道。

```bash
chatvideo video gen "固定机位，纸船缓慢漂向右侧" --first boat.png \
  --channel local:wan2.2-ti2v-5b --param duration=3 \
  --param resolution=480p --param seed=42 --out boat-test.mp4
```

检查输出帧数、首帧构图和运动方向。5B 的图生路径依赖 Diffusers 成功创建图生管线，文生成功不能代替该测试。5B 上限 121 帧（24 fps），其余三款 81 帧（16 fps）。长请求会截到约 5 秒。连续 7 秒镜头应选支持完整时长的通道，允许剪切时可拆镜。

## 扩展开放权重模型

[Wan 2.2](https://github.com/Wan-Video/Wan2.2) 官方 5B 卸载示例以 24 GB 显存为起点，ChatVideo 的 Diffusers 实际峰值需另测。[混元 1.5](https://github.com/Tencent-Hunyuan/HunyuanVideo-1.5) 的卸载基线为 14 GB。[LTX-2](https://github.com/Lightricks/LTX-2) 可评估音画同步，[MiniMax H3](https://github.com/MiniMax-AI/MiniMax-H3) 可评估多参考音视频。后三者在本地目录中仅为预留项。逐版本核对权重许可、依赖和商用条件。

新增模型需同步通道能力、worker 模型表、加载和推理路径。独立推理服务也可适配现有 /v1/info、/v1/jobs、状态查询、取消和文件下载协议。验收应覆盖不支持的输入、显存不足、取消、下载和音轨保留，再开放路由。
