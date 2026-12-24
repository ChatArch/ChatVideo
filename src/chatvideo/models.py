"""The model list: every channel ChatVideo knows, integrated or reserved.

Facts (model ids, parameter ranges, prices) come from the official docs read on
2026-12-18. Kling and Bailian Kling were rechecked on 2026-12-21. Ids
marked "[未核]" in notes were seen only in third-party sources; a failed call
shows up as channel health, nothing else breaks. Prices are estimates in CNY
(USD at 7.2); the bill is the authority.
"""

from __future__ import annotations

import math

from chatvideo.catalog import ModelSpec, Param

USD = 7.2
RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
VIDEO_SIZE = {"480p": (864, 480), "720p": (1280, 720), "1080p": (1920, 1080), "4k": (3840, 2160)}


def ratio(default: str = "16:9", options=None, caps=()) -> Param:
    return Param("ratio", "画幅", options=list(options or RATIOS), default=default, caps=tuple(caps))


def duration(options, default) -> Param:
    return Param("duration", "时长（秒）", options=list(options), default=default)


def resolution(options, default) -> Param:
    return Param("resolution", "分辨率", options=list(options), default=default)


def per_second(table: dict[str, float], audio_table: dict[str, float] | None = None, audio_key: str = "audio"):
    def price(cap, p):
        res = str(p.get("resolution") or next(iter(table))).lower()
        rate = table.get(res, max(table.values()))
        if audio_table and p.get(audio_key):
            rate = audio_table.get(res, rate)
        return rate * float(p.get("duration") or 5)
    return price


def seedance_tokens(rates: dict[str, float]):
    """Seedance bills tokens ≈ width × height × 24 fps × seconds / 1024 (matches the official 5 s examples)."""
    def price(cap, p):
        res = str(p.get("resolution") or "720p").lower()
        w, h = VIDEO_SIZE.get(res, VIDEO_SIZE["720p"])
        rate = rates.get(res, max(rates.values()))
        return w * h * 24 * float(p.get("duration") or 5) / 1024 * rate / 1e6
    return price


VIDEO_ALL = ("t2v", "i2v", "flf2v")
KLING_STD = {"720p": 1.0, "1080p": 1.5, "4k": 3.5}
KLING_V3 = {"720p": 0.6, "1080p": 0.8, "4k": 3.0}
KLING_V3_AUDIO = {"720p": 0.9, "1080p": 1.2, "4k": 3.0}
KLING_TURBO = {"720p": 0.8, "1080p": 1.0}
KLING_RATIOS = ["16:9", "9:16", "1:1"]


class KlingSpec(ModelSpec):
    """Kling billed by output time on these video-only routes."""

    @staticmethod
    def prompt(params: dict) -> str:
        prompt = str(params.get("prompt") or "").strip()
        if params.get("negative_prompt"):
            prompt += f"\n避免出现：{params['negative_prompt']}"
        return prompt

    def validation_error(self, capability: str, params: dict) -> str:
        if capability in ("t2v", "ref2v") and not str(params.get("prompt") or "").strip():
            return "请填写视频描述"
        if self.model.startswith(("kling-2.", "kling/kling-v3")) and len(self.prompt(params)) > 2500:
            return "该模型的提示词合计不能超过 2500 个字符"
        if self.model.startswith("kling-3.") and len(self.prompt(params)) > 3072:
            return "该模型的提示词合计不能超过 3072 个字符"
        if self.model == "kling-2.6":
            if capability == "flf2v" and (params.get("audio") or params.get("resolution") != "1080p"):
                return "可灵 2.6 首尾帧仅支持 1080p 无声视频"
            if params.get("audio") and params.get("resolution") != "1080p":
                return "可灵 2.6 有声视频仅支持 1080p"
        return ""

    def actual_cost(self, capability: str, params: dict, usage: dict, estimate: float) -> float:
        # Official Kling reports a decimal string in seconds. Bailian reports duration.
        try:
            seconds = float(usage["output_duration" if self.provider == "kling" else "duration"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return estimate
        if not math.isfinite(seconds) or seconds <= 0:
            return estimate
        return self.estimate(capability, {**params, "duration": seconds})


def kling_specs() -> list[KlingSpec]:
    # Mainland official rates for jobs without input video or HDR.
    # https://klingai.com/document-api/pricing/base/video
    v3 = per_second(KLING_V3, KLING_V3_AUDIO)
    omni = per_second(KLING_V3, {"720p": 0.8, "1080p": 1.0, "4k": 3.0})
    k_ratio = ratio(options=KLING_RATIOS, caps=("t2v",))
    audio = Param("audio", "原生音频", kind="bool", default=False)
    return [
        KlingSpec(
            "kling", "kling-4.5-preview", "可灵 4.5 Preview", VIDEO_ALL,
            [ratio(options=RATIOS + ["adaptive"], caps=("t2v",)), resolution(["480p", "1080p"], "480p"),
             duration(range(3, 46), 5), Param("prompt_mode", "提示词模式", options=["director", "precision"], default="director")],
            price=per_second({"480p": 0.3, "1080p": 1.2}),
            price_note="限时 480p ¥0.3 / 1080p ¥1.2 每秒，原价 ¥0.4 / ¥1.5",
            note="官方 API 单独计费。480p 样片，1080p 正片。精准模式 precision 需企业白名单。", family="可灵",
        ),
        KlingSpec(
            "kling", "kling-4.0", "可灵 4.0", (*VIDEO_ALL, "ref2v"),
            [ratio(caps=("t2v", "ref2v")), resolution(list(KLING_STD), "720p"), duration(range(3, 31), 5)],
            price=per_second(KLING_STD), price_note="720p ¥1 / 1080p ¥1.5 / 4K ¥3.5 每秒",
            note="参考图可在提示词中按顺序用 @image_1 等标明用途。", family="可灵", max_refs=10,
        ),
        KlingSpec(
            "kling", "kling-4.0-flash", "可灵 4.0 Flash", ("t2v", "i2v", "ref2v"),
            [ratio(caps=("t2v", "ref2v")), resolution(["720p"], "720p"), duration(range(3, 21), 5)],
            price=per_second({"720p": 0.6}), price_note="720p ¥0.6/秒",
            note="3 至 20 秒，支持首帧或参考图。", family="可灵", max_refs=10,
        ),
        KlingSpec(
            "kling", "kling-3.0", "可灵 3.0", (*VIDEO_ALL, "ref2v"),
            [ratio(options=KLING_RATIOS, caps=("t2v", "ref2v")), resolution(list(KLING_V3), "720p"), duration(range(3, 16), 5), audio],
            price=lambda cap, p: (omni if cap == "ref2v" else v3)(cap, p),
            price_note="无声 720p ¥0.6 / 1080p ¥0.8 每秒，有声另计", note="参考图走可灵 3.0 Omni 接口。", family="可灵", max_refs=7,
        ),
        KlingSpec(
            "kling", "kling-3.0-turbo", "可灵 3.0 Turbo", ("t2v", "i2v"),
            [k_ratio, resolution(list(KLING_TURBO), "720p"), duration(range(3, 16), 5)],
            price=per_second(KLING_TURBO), price_note="含原生音频，720p ¥0.8 / 1080p ¥1 每秒", family="可灵",
        ),
        KlingSpec(
            "kling", "kling-2.6", "可灵 2.6", VIDEO_ALL,
            [k_ratio, resolution(["720p", "1080p"], "720p"), duration([5, 10], 5),
             Param("audio", "原生音频（仅 1080p）", kind="bool", default=False, caps=("t2v", "i2v"))],
            price=per_second({"720p": 0.3, "1080p": 0.5}, {"1080p": 1.0}),
            price_note="无声 720p ¥0.3 / 1080p ¥0.5 每秒，有声 ¥1/秒", note="首尾帧仅支持 1080p 无声。", family="可灵",
        ),
        KlingSpec(
            "kling", "kling-2.5-turbo", "可灵 2.5 Turbo", ("t2v", "i2v"),
            [k_ratio, resolution(["720p", "1080p"], "720p"), duration([5, 10], 5)],
            price=per_second({"720p": 0.3, "1080p": 0.5}), price_note="720p ¥0.3 / 1080p ¥0.5 每秒", family="可灵",
        ),
    ]


def bailian_kling_specs() -> list[KlingSpec]:
    # https://help.aliyun.com/zh/model-studio/kling-video-generation-api-reference/
    # This product requires public URLs for source frames. Keep private assets local.
    k_ratio = ratio(options=KLING_RATIOS)
    note = "北京地域按量计费，需在百炼单独授权可灵。仅文生视频，须手动选择。"
    return [
        KlingSpec(
            "dashscope", "kling/kling-v4-video-generation", "可灵 4.0 · 百炼", ("t2v",),
            [ratio(options=KLING_RATIOS + ["21:9"]), resolution(list(KLING_STD), "720p"), duration(range(3, 31), 5)],
            price=per_second(KLING_STD), price_note="含原生音频，720p ¥1 / 1080p ¥1.5 / 4K ¥3.5 每秒",
            note=note, family="可灵", manual_only=True,
        ),
        KlingSpec(
            "dashscope", "kling/kling-v3-video-generation", "可灵 3.0 · 百炼", ("t2v",),
            [k_ratio, resolution(list(KLING_V3), "720p"), duration(range(3, 16), 5), Param("audio", "原生音频", kind="bool", default=False)],
            price=per_second(KLING_V3, KLING_V3_AUDIO), price_note="无声 720p ¥0.6 / 1080p ¥0.8 每秒，有声另计",
            note=note, family="可灵", manual_only=True,
        ),
        KlingSpec(
            "dashscope", "kling/kling-v3-turbo-video-generation", "可灵 3.0 Turbo · 百炼", ("t2v",),
            [k_ratio, resolution(list(KLING_TURBO), "720p"), duration(range(3, 16), 5)],
            price=per_second(KLING_TURBO), price_note="含原生音频，720p ¥0.8 / 1080p ¥1 每秒",
            note=note, family="可灵", manual_only=True,
        ),
    ]


def ark_specs() -> list[ModelSpec]:
    audio = Param("generate_audio", "原生音频", kind="bool", default=True)
    seed = Param("seed", "种子", kind="text", default="")
    caps4 = ("t2v", "i2v", "flf2v", "ref2v")
    return [
        ModelSpec("ark", "doubao-seedance-2-6-261215", "Seedance 2.6", caps4, [ratio("16:9", RATIOS + ["adaptive"]), resolution(["720p", "1080p"], "720p"), duration([5, 8, 10, 15, 20, 30], 5), audio, seed],
                  price=seedance_tokens({"720p": 70, "1080p": 77}), price_note="5 秒 720p 约 ¥7.6 / 1080p ¥18.7", note="最新；首帧时画幅固定为 adaptive；参考图最多 30 张", family="Seedance", max_refs=9),
        ModelSpec("ark", "doubao-seedance-2-5-260628", "Seedance 2.5", caps4, [ratio("16:9", RATIOS + ["adaptive"]), resolution(["480p", "720p", "1080p"], "720p"), duration([5, 8, 10, 15, 20, 30], 5), audio, seed],
                  price=seedance_tokens({"480p": 70, "720p": 70, "1080p": 77}), price_note="5 秒 480p 约 ¥3.4 / 720p ¥7.6", note="支持 Draft 预览", family="Seedance", max_refs=9),
        ModelSpec("ark", "doubao-seedance-2-0-260128", "Seedance 2.0", caps4, [ratio("16:9", RATIOS + ["adaptive"]), resolution(["480p", "720p", "1080p"], "720p"), duration([5, 8, 10, 15], 5), audio, seed],
                  price=seedance_tokens({"480p": 46, "720p": 46, "1080p": 51}), price_note="5 秒 480p 约 ¥2.3 / 720p ¥5.0", note="参考图 ≤9", family="Seedance", max_refs=9),
        ModelSpec("ark", "doubao-seedance-2-0-fast-260128", "Seedance 2.0 Fast", caps4, [ratio("16:9", RATIOS + ["adaptive"]), resolution(["480p", "720p"], "720p"), duration([5, 8, 10, 15], 5), audio, seed],
                  price=seedance_tokens({"480p": 37, "720p": 37}), price_note="5 秒 720p 约 ¥4.0", note="模型 ID 来自三方 [未核]", family="Seedance", max_refs=9),
        ModelSpec("ark", "doubao-seedance-2-0-mini-260615", "Seedance 2.0 Mini", caps4, [ratio("16:9", RATIOS + ["adaptive"]), resolution(["480p", "720p"], "480p"), duration([5, 8, 10, 15], 5), audio, seed],
                  price=seedance_tokens({"480p": 23, "720p": 23}), price_note="5 秒 480p 约 ¥1.2", note="最便宜；模型 ID 来自三方 [未核]", family="Seedance", max_refs=9),
        ModelSpec("ark", "doubao-seedance-1-5-pro-251215", "Seedance 1.5 Pro", VIDEO_ALL, [ratio(), resolution(["480p", "720p", "1080p"], "720p"), duration([5, 10], 5), audio, seed],
                  price=seedance_tokens({"480p": 46, "720p": 46, "1080p": 51}), price_note="单价未核（按 2.0 估）", note="音画同出；模型 ID 来自三方 [未核]", family="Seedance"),
        ModelSpec("ark", "doubao-seedance-1-0-pro-250528", "Seedance 1.0 Pro", VIDEO_ALL, [ratio(), resolution(["480p", "1080p"], "1080p"), duration([5, 10], 5), seed],
                  price=seedance_tokens({"480p": 15, "1080p": 15}), price_note="单价未核（按 ¥15/百万 token 估）", note="旧版", family="Seedance"),
    ]


def dashscope_specs() -> list[ModelSpec]:
    res3 = resolution(["480P", "720P", "1080P"], "720P")
    res2 = resolution(["720P", "1080P"], "720P")
    return [
        ModelSpec("dashscope", "wan3.0-video", "万相 3.0", ("t2v", "i2v", "flf2v"), [ratio(caps=("t2v",)), res3, duration([5, 10, 15], 5)],
                  price=per_second({"480p": 0.3, "720p": 0.6, "1080p": 1.2}), price_note="480P ¥0.3 / 720P ¥0.6 / 1080P ¥1.2 每秒", note="请求体按 wan2.7 形状 [未核]", family="万相"),
        ModelSpec("dashscope", "wan2.7-t2v", "万相 2.7 文生", ("t2v",), [ratio(), res2, duration([5, 10, 15], 5)],
                  price=per_second({"720p": 0.6, "1080p": 1.0}), price_note="720P ¥0.6 / 1080P ¥1 每秒", note="自动配乐/音效", family="万相"),
        ModelSpec("dashscope", "wan2.7-i2v", "万相 2.7 图生", ("i2v", "flf2v"), [res2, duration([5, 10, 15], 5)],
                  price=per_second({"720p": 0.6, "1080p": 1.0}), price_note="单价未核（按文生估）", note="首帧 / 首尾帧 / 续写", family="万相"),
        ModelSpec("dashscope", "wan2.2-kf2v-flash", "万相 2.2 首尾帧 Flash", ("flf2v",), [res3, duration([5], 5)],
                  price=per_second({"480p": 0.1, "720p": 0.2, "1080p": 0.48}), price_note="单价未核（估）", note="便宜的首尾帧", family="万相"),
        ModelSpec("dashscope", "wan2.7-r2v-2026-06-12", "万相 2.7 参考生视频", ("ref2v",), [], integrated=False, price_note="未核", note="多角色参考，请求体未核", family="万相"),
    ]


def minimax_specs() -> list[ModelSpec]:
    audio = Param("generate_audio", "原生音频", kind="bool", default=True)
    caps4 = ("t2v", "i2v", "flf2v", "ref2v")
    return [
        ModelSpec("minimax", "MiniMax-H3", "海螺 H3", caps4, [ratio(caps=("t2v",)), resolution(["768P", "1080P", "2K"], "768P"), duration([6, 10, 15], 6), audio],
                  price=per_second({"768p": 0.08 * USD, "1080p": 0.1 * USD, "2k": 0.13 * USD}), price_note="768P 约 ¥0.58/秒", note="支持仅尾帧", family="海螺", max_refs=9),
        ModelSpec("minimax", "MiniMax-H3-Highspeed", "海螺 H3 Highspeed", caps4, [ratio(caps=("t2v",)), resolution(["480P", "768P"], "768P"), duration([6, 10], 6), audio],
                  price=per_second({"480p": 0.04 * USD, "768p": 0.06 * USD}), price_note="768P 约 ¥0.43/秒", family="海螺", max_refs=9),
        ModelSpec("minimax", "MiniMax-H3-Lite", "海螺 H3 Lite", caps4, [ratio(caps=("t2v",)), resolution(["480P", "768P"], "480P"), duration([6, 10], 6), audio],
                  price=per_second({"480p": 0.025 * USD, "768p": 0.04 * USD}), price_note="480P 约 ¥0.18/秒", family="海螺", max_refs=9),
    ]


def vidu_specs() -> list[ModelSpec]:
    caps4 = ("t2v", "i2v", "flf2v", "ref2v")
    return [
        ModelSpec("vidu", "viduq4-preview", "Vidu Q4 Preview", caps4, [], integrated=False, price_note="待接入核价（platform.vidu.cn）", note="生数旗舰，支持原生音画与多主体参考；待接入", family="Vidu", max_refs=15),
        ModelSpec("vidu", "viduq3-pro", "Vidu Q3 Pro", caps4, [], integrated=False, price_note="待接入核价（platform.vidu.cn）", note="二次元/漫剧强项，原生音画与多主体参考；待接入", family="Vidu", max_refs=7),
        ModelSpec("vidu", "viduq3-turbo", "Vidu Q3 Turbo", caps4, [], integrated=False, price_note="待接入核价（platform.vidu.cn）", note="高性价比快出片版；待接入", family="Vidu", max_refs=7),
    ]


def pixverse_specs() -> list[ModelSpec]:
    caps4 = ("t2v", "i2v", "flf2v", "ref2v")
    return [
        ModelSpec("pixverse", "pixverse-v7", "拍我 AI V7", caps4, [], integrated=False, price_note="待接入核价（platform.pai.video）", note="爱诗科技 PixVerse V7，待核对开放平台枚举名后接入", family="拍我 AI", max_refs=7),
        ModelSpec("pixverse", "pixverse-v6-max", "拍我 AI V6 Max", caps4, [], integrated=False, price_note="待接入核价（platform.pai.video）", note="爱诗科技 PixVerse V6 Max，原生音画与动漫风格；待接入", family="拍我 AI", max_refs=7),
        ModelSpec("pixverse", "pixverse-v6", "拍我 AI V6", VIDEO_ALL, [], integrated=False, price_note="待接入核价（platform.pai.video）", note="爱诗科技 PixVerse V6 标准版；待接入", family="拍我 AI"),
    ]


def gemini_specs() -> list[ModelSpec]:
    return [
        ModelSpec("gemini", "gemini-omni-1.2-flash", "Gemini Omni Flash", ("t2v", "i2v", "flf2v", "ref2v"), [], integrated=False, price_note="720p 约 $0.07/秒 [三方]", note="Veo 已于 2026-10-22 在 Gemini API 下线，由它取代", family="Google"),
    ]


LOCAL_MODELS = {
    # key: (label, capabilities, integrated, note, defaults)
    "minimax-h3-turbo": (
        "MiniMax-H3 Turbo 8 步（本地）",
        ("t2v", "i2v", "flf2v"),
        True,
        "MiniMax H3 社区许可（中国商用 <$20M）；原生 32kHz 立体声日语/中文对白；单卡 24GB 约 1.5–1.8 分钟（ComfyUI 后端）",
        {"resolutions": ["480p", "544p", "720p"], "resolution": "544p", "durations": [3, 4, 5], "duration": 4, "steps_opts": [8, 12], "steps": 8},
    ),
    "minimax-h3-fl2va": (
        "MiniMax-H3 FL2VA 20 步（本地）",
        ("t2v", "i2v", "flf2v"),
        True,
        "MiniMax H3 社区许可；原生 32kHz 立体声与首尾帧精修；单卡 24GB 约 3.9 分钟（ComfyUI 后端）",
        {"resolutions": ["480p", "544p", "720p"], "resolution": "544p", "durations": [3, 4, 5], "duration": 4, "steps_opts": [12, 20, 28], "steps": 20},
    ),
    "wan2.2-i2v-a14b-4step": (
        "Wan2.2 I2V-A14B 4 步 LightX2V（本地）",
        ("i2v", "flf2v"),
        True,
        "Apache-2.0；4 步蒸馏无声，单卡 24GB 约 90 秒，支持首尾帧（ComfyUI 后端）",
        {"resolutions": ["480p", "720p"], "resolution": "480p", "durations": [3, 4, 5], "duration": 4, "steps_opts": [4, 6], "steps": 4},
    ),
    "wan2.2-i2v-a14b": (
        "Wan2.2 I2V-A14B（本地）",
        ("i2v", "flf2v"),
        True,
        "Apache-2.0；16fps 无声，支持首尾帧（Diffusers 或 ComfyUI 后端）",
        {"resolutions": ["480p", "720p"], "resolution": "480p", "durations": [3, 4, 5], "duration": 4, "steps_opts": [20, 30, 40], "steps": 20},
    ),
    "wan2.2-ti2v-5b": (
        "Wan2.2 TI2V-5B（本地）",
        ("t2v", "i2v"),
        True,
        "Apache-2.0；单卡 24GB 起，720P 24fps 无声（Diffusers 或 ComfyUI 后端）",
        {"resolutions": ["480p", "720p"], "resolution": "480p", "durations": [3, 4, 5], "duration": 4, "steps_opts": [20, 30, 40], "steps": 20},
    ),
    "ltx-2.3-22b": (
        "LTX-2.3 22B（本地）",
        ("t2v", "i2v"),
        True,
        "LTX 社区许可（<$10M ARR）；原生 48kHz 立体声 + 2× 潜空间超分，单卡 24GB 约 65–75 秒（ComfyUI 后端）",
        {"resolutions": ["480p", "720p"], "resolution": "480p", "durations": [3, 4, 5], "duration": 4, "steps_opts": [8], "steps": 8},
    ),
    "wan2.1-t2v-1.3b": (
        "Wan2.1 T2V-1.3B（本地）",
        ("t2v",),
        True,
        "Apache-2.0；约 8GB 显存，480P，小卡也能跑（Diffusers 后端）",
        {"resolutions": ["480p"], "resolution": "480p", "durations": [3, 5], "duration": 5, "steps_opts": [20, 30, 40, 50], "steps": 30},
    ),
    "wan2.1-flf2v-14b": (
        "Wan2.1 FLF2V-14B（本地）",
        ("flf2v",),
        True,
        "Apache-2.0；首尾帧专用，80GB 卡（Diffusers 后端）",
        {"resolutions": ["480p", "720p"], "resolution": "480p", "durations": [3, 5], "duration": 5, "steps_opts": [20, 30, 40, 50], "steps": 30},
    ),
    "hunyuanvideo-1.5-480p": (
        "HunyuanVideo 1.5 480p（本地）",
        ("t2v", "i2v"),
        False,
        "腾讯社区许可；14GB 起；待接入",
        {"resolutions": ["480p"], "resolution": "480p", "durations": [3, 5], "duration": 5, "steps_opts": [20, 30], "steps": 30},
    ),
}


def local_specs() -> list[ModelSpec]:
    specs = []
    for key, (label, caps, integrated, note, cfg) in LOCAL_MODELS.items():
        params = [
            ratio(options=["16:9", "9:16", "1:1", "4:3"]),
            duration(cfg["durations"], cfg["duration"]),
            resolution(cfg["resolutions"], cfg["resolution"]),
            Param("steps", "步数", options=cfg["steps_opts"], default=cfg["steps"]),
            Param("seed", "种子", kind="text", default=""),
        ]
        specs.append(ModelSpec("local", key, label, caps, params, integrated=integrated, kind="local", price_note="免费（自有 GPU）", note=note, family="本地"))
    return specs


def demo_specs() -> list[ModelSpec]:
    return [
        ModelSpec("demo", "demo-video", "演示视频（免费）", ("t2v", "i2v", "flf2v", "ref2v"), [ratio(), duration([3, 5], 3)], kind="demo", price_note="免费", note="首帧到尾帧的占位过渡，只用于测试流程", family="演示"),
    ]


def all_specs(settings=None) -> list[ModelSpec]:
    return kling_specs() + ark_specs() + dashscope_specs() + bailian_kling_specs() + minimax_specs() + vidu_specs() + pixverse_specs() + gemini_specs() + local_specs() + demo_specs()
