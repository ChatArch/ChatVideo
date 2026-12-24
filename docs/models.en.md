# Choosing a model by shot

For ChatVideo 0.5.1, pick by input frames and whether native dialogue audio is required. Test one 3–4 second shot first to verify framing, character identity, small props and sound before batching. ShengShu Vidu (Q4/Q3) and AIsphere PixVerse / 拍我 AI (V7/V6) are registered as reserved slots in the model catalog and ChatEnv schema.

| Goal | Cloud API candidates | Local GPU worker (Diffusers / ComfyUI bridge) |
|---|---|---|
| Prompt only | Kling, Seedance, Wan, MiniMax H3 | `minimax-h3-turbo` (audio), `ltx-2.3-22b` (audio), `wan2.2-ti2v-5b` (silent) |
| Animate a first frame with dialogue | Kling 4.5 Preview, Seedance, MiniMax H3 | **`minimax-h3-turbo`** (8-step, 32 kHz stereo) or `minimax-h3-fl2va` (20-step) |
| Animate a first frame (silent / Apache-2.0) | Wan I2V, Kling 4.0 | **`wan2.2-i2v-a14b-4step`** (4-step LightX2V) or `wan2.2-i2v-a14b` |
| Match first and last frames | Kling 4.5 Preview, Seedance, Wan KF2V | `minimax-h3-turbo` / `minimax-h3-fl2va` (audio), or `wan2.2-i2v-a14b-4step` / `wan2.1-flf2v-14b` (silent) |
| Multiple reference images | Kling 4.0, Seedance, MiniMax H3 | No local ref2v implementation yet |

Cloud capabilities reflect registered developer API routes. Personal Kling CLI `gen` exposes first and last frames only; check web, personal CLI and API billing separately.

## Single RTX 3090 24 GB Benchmark Notes (2026-12)

Measured on one RTX 3090 24 GB running ComfyUI `v0.50.0` (`comfy-aimdo` dynamic VRAM streaming) against anime storyboard frames:

- **`minimax-h3-turbo` (8-step, `int8_convrot` + `qwen3vl_32b_nvfp4_awq`)**: **86–108 s** per 3–4.5 s clip at 24 fps (`960×544/640`, ~23.5 GiB peak VRAM), accurate 32 kHz stereo Japanese dialogue and strongest cel/prop consistency. Check the MiniMax H3 Community License territory terms before commercial deployment, and omit vocal cues on wordless action shots to avoid hallucinated speech.
- **`minimax-h3-fl2va` (20-step)**: ~232 s warm per clip; similar visual fidelity for final polish passes.
- **`wan2.2-i2v-a14b-4step` (Apache-2.0, 4-step LightX2V)**: **88–90 s** (16 fps, silent, ~23.5 GiB peak)—over 8× faster than 20-step FP8 (~12 min on Ampere without native FP8 tensor cores) with cleaner expressions and motion.
- **`ltx-2.3-22b` (LTX Community License)**: fastest at **64–74 s** warm (24 fps + 48 kHz audio), good for rapid rough drafts, though anime cel consistency, burned-in subtitle artifacts and unwanted BGM limit final-shot use.

## Verify availability

1. Run `chatvideo channels` where jobs will execute. `unintegrated` entries are placeholders; `unconfigured` entries need configuration.
2. Start the worker on your GPU host:
   - **ComfyUI bridge backend** (recommended for MiniMax-H3, Wan 2.2 4-step and LTX-2.3; keeps PyTorch out of the ChatVideo environment):
     ```bash
     chatvideo worker serve --backend comfy --comfy-url http://127.0.0.1:8188 \
       --models minimax-h3-turbo,minimax-h3-fl2va,wan2.2-i2v-a14b-4step,ltx-2.3-22b
     ```
   - **Built-in Diffusers backend**:
     ```bash
     chatvideo worker serve --models wan2.2-ti2v-5b --device cuda:0
     ```
3. Protect the worker with `CHATVIDEO_WORKER_TOKEN`, configure `CHATVIDEO_LOCAL_WORKERS` with `url`, `token` and `models`, and verify via authenticated `GET /v1/info`.
4. Pin a local channel for private inputs (`auto` prefers cloud APIs):

```bash
chatvideo video gen "Fixed camera, crisp anime dialogue shot" --first frame.png \
  --channel local:minimax-h3-turbo --param duration=4 \
  --param resolution=544p --param seed=42 --out shot-test.mp4
```

You can also point `CHATVIDEO_DEMO_DIR` to a curated comparison bundle and open `#/demos` in the web workbench for synchronized multi-model playback and solo-audio comparison.
