# Choosing a model by shot

For ChatVideo 0.4.2, choose by input first. Test one three-second shot before batching. Check framing, identity, props and audio.

| Goal | Cloud API candidates | Built-in GPU worker |
|---|---|---|
| Prompt only | Kling, Seedance, Wan, MiniMax H3 | wan2.1-t2v-1.3b or wan2.2-ti2v-5b |
| Animate a first frame | Kling 4.5 Preview, Seedance, Wan I2V | wan2.2-ti2v-5b or wan2.2-i2v-a14b |
| Match two endpoints | Kling 4.5 Preview, Seedance, Wan KF2V | Prefer wan2.1-flf2v-14b. Verify A14B endpoint adherence separately |
| Multiple reference images | Kling 4.0, Seedance, MiniMax H3 | No ref2v implementation |

These are registered developer API capabilities. Personal Kling CLI gen exposes first and last frames only. Check web, personal CLI and API billing separately. Verify audio support per channel. Built-in Wan outputs silent clips.

## Verify availability

Run `chatvideo channels` where jobs will run. Unintegrated entries are placeholders. Unconfigured entries need configuration. Follow the [setup guide](index.md), protect the worker with CHATVIDEO_WORKER_TOKEN and match its url, token and models in CHATVIDEO_LOCAL_WORKERS. Check GPU memory and model keys via authenticated GET /v1/info. Pin local for private inputs because auto prefers cloud APIs. This example runs inference.

```bash
chatvideo video gen "Static camera, paper boat drifting right" --first boat.png \
  --channel local:wan2.2-ti2v-5b --param duration=3 \
  --param resolution=480p --param seed=42 --out boat-test.mp4
```

Check frame count, framing and motion. Test the 5B Diffusers image pipeline separately from text generation. The worker caps 5B at 121 frames at 24 fps and the others at 81 frames at 16 fps. Longer requests truncate near five seconds. Choose a longer channel for continuous seven-second shots or split at a cut.

## Adding open weights

The upstream [Wan 2.2](https://github.com/Wan-Video/Wan2.2) 5B offload example targets 24 GB. Measure Diffusers peak usage separately. [HunyuanVideo 1.5](https://github.com/Tencent-Hunyuan/HunyuanVideo-1.5) lists 14 GB with offloading. Evaluate [LTX-2](https://github.com/Lightricks/LTX-2) for synchronized audio and [MiniMax H3](https://github.com/MiniMax-AI/MiniMax-H3) for multimodal references. These last three are local placeholders. Check each checkpoint license and dependencies.

Update channel capabilities, worker registry, loader and inference, or adapt a separate backend to /v1/info and /v1/jobs including status, cancellation and download. Test unsupported inputs, out-of-memory handling, cancellation, downloads and audio preservation before enabling routing.
