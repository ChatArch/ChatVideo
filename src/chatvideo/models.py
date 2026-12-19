"""The model list: every channel ChatVideo knows, integrated or reserved.

Facts (model ids, parameter ranges, prices) come from the official docs read on
2026-12-18 (projects/12-18-chatvideo-redesign/reports/provider-docs.md). Ids
marked "[未核]" in notes were seen only in third-party sources; a failed call
shows up as channel health, nothing else breaks. Prices are estimates in CNY
(USD at 7.2); the bill is the authority.
"""

from __future__ import annotations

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


def per_image(value: float):
    return lambda cap, p: value * max(1, int(p.get("n") or 1))


def n_images(default=1) -> Param:
    return Param("n", "张数", options=[1, 2, 3, 4], default=default)


VIDEO_ALL = ("t2v", "i2v", "flf2v")


def kling_specs() -> list[ModelSpec]:
    audio = Param("audio", "原生音频", kind="bool", default=False)
    k_ratio = ratio(caps=("t2v",))
    note_slug = "路径按官方规律推测 [未核]"
    return [
        ModelSpec("kling", "kling-4.5-preview", "可灵 4.5 Preview", ("i2v", "flf2v"), [resolution(["1080p", "480p"], "1080p"), duration([5, 10, 15, 30], 10)],
                  price=per_second({"1080p": 1.25, "480p": 1.25}), price_note="约 ¥1.25/秒（限时）", note="12-15 开放的预览版，最长 45 秒；480p 为 Draft 模式", family="可灵"),
        ModelSpec("kling", "kling-4.0", "可灵 4.0", VIDEO_ALL, [k_ratio, resolution(["720p", "1080p", "4k"], "1080p"), duration([5, 10, 15, 30], 5)],
                  price=per_second({"720p": 1.0, "1080p": 1.5, "4k": 3.5}), price_note="720p ¥1 / 1080p ¥1.5 / 4K ¥3.5 每秒", note="支持首帧、中间帧、尾帧", family="可灵"),
        ModelSpec("kling", "kling-4.0-flash", "可灵 4.0 Flash", ("t2v", "i2v"), [k_ratio, resolution(["720p"], "720p"), duration([5, 10], 5)],
                  price=per_second({"720p": 0.6}), price_note="¥0.6/秒", note=note_slug, family="可灵"),
        ModelSpec("kling", "kling-3.0", "可灵 3.0", ("t2v", "i2v", "flf2v", "ref2v"), [k_ratio, resolution(["720p", "1080p", "4k"], "720p"), duration([5, 10, 15], 5), audio],
                  price=per_second({"720p": 0.6, "1080p": 0.8, "4k": 3.0}, {"720p": 0.9, "1080p": 1.2, "4k": 3.0}), price_note="720p ¥0.6 / 1080p ¥0.8 每秒，带音频更高", note="多镜头、最多 3 个主体元素", family="可灵", max_refs=3),
        ModelSpec("kling", "kling-3.0-turbo", "可灵 3.0 Turbo", ("t2v", "i2v"), [k_ratio, resolution(["720p", "1080p"], "720p"), duration([5, 10], 5)],
                  price=per_second({"720p": 0.8, "1080p": 1.0}), price_note="含原生音频，720p ¥0.8/秒", note=note_slug + "；只支持 API Key 鉴权", family="可灵"),
        ModelSpec("kling", "kling-2.6", "可灵 2.6", VIDEO_ALL, [k_ratio, resolution(["720p", "1080p"], "720p"), duration([5, 10], 5), audio],
                  price=per_second({"720p": 0.3, "1080p": 0.5}, {"720p": 1.0, "1080p": 1.0}), price_note="720p ¥0.3 / 1080p ¥0.5 每秒", note="便宜档", family="可灵"),
        ModelSpec("kling", "kling-2.5-turbo", "可灵 2.5 Turbo", ("t2v", "i2v"), [k_ratio, resolution(["720p", "1080p"], "720p"), duration([5, 10], 5)],
                  price=per_second({"720p": 0.3, "1080p": 0.5}), price_note="720p ¥0.3/秒", note=note_slug, family="可灵"),
        ModelSpec("kling", "kling-4.0-image", "可灵图像 4.0", ("t2i", "i2i"), [ratio(options=RATIOS + ["3:2", "2:3"]), resolution(["2k", "4k"], "2k"), n_images()],
                  price=per_image(0.2), price_note="单价未核（按 ¥0.2/张估）", note="参考图 ≤10 张", family="可灵"),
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
        ModelSpec("ark", "doubao-seedream-5-0-pro-260628", "Seedream 5.0 Pro", ("t2i", "i2i"), [ratio(options=RATIOS + ["3:2", "2:3"]), n_images()],
                  price=per_image(0.30), price_note="¥0.30/张", note="模型 ID 来自三方 [未核]", family="Seedream"),
        ModelSpec("ark", "doubao-seedream-5-0-260128", "Seedream 5.0", ("t2i", "i2i"), [ratio(options=RATIOS + ["3:2", "2:3"]), n_images()],
                  price=per_image(0.12), price_note="约 ¥0.12/张", note="模型 ID 来自三方 [未核]", family="Seedream"),
        ModelSpec("ark", "doubao-seedream-4-0-250828", "Seedream 4.0", ("t2i", "i2i"), [ratio(options=RATIOS + ["3:2", "2:3"]), n_images()],
                  price=per_image(0.20), price_note="¥0.20/张", note="参考图 ≤14", family="Seedream"),
        ModelSpec("ark", "doubao-seedream-5-5", "Seedream 5.5", ("t2i", "i2i"), [], integrated=False, price_note="¥0.13/张起", note="官方已发布，模型 ID 未公开，控制台查到后启用", family="Seedream"),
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
        ModelSpec("dashscope", "qwen-image-3.0", "千问图像 3.0", ("t2i", "i2i"), [ratio(), n_images()],
                  price=per_image(0.25), price_note="单价未核（按 ¥0.25/张估）", note="文生图与编辑一体", family="千问图像"),
        ModelSpec("dashscope", "wan2.7-image-pro", "万相图像 2.7 Pro", ("t2i", "i2i"), [ratio(), n_images()], price=per_image(0.5), price_note="¥0.5/张", family="万相"),
        ModelSpec("dashscope", "wan2.7-image", "万相图像 2.7", ("t2i", "i2i"), [ratio(), n_images()], price=per_image(0.2), price_note="¥0.2/张", family="万相"),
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


def gemini_specs() -> list[ModelSpec]:
    return [
        ModelSpec("gemini", "gemini-omni-1.2-flash", "Gemini Omni Flash", ("t2v", "i2v", "flf2v", "ref2v"), [], integrated=False, price_note="720p 约 $0.07/秒 [三方]", note="Veo 已于 2026-10-22 在 Gemini API 下线，由它取代", family="Google"),
        ModelSpec("gemini", "gemini-3.1-flash-image", "Gemini 3.1 Flash Image", ("t2i", "i2i"), [], integrated=False, price_note="1K $0.067/张", note="免费档没有图像输出", family="Google"),
    ]


LOCAL_MODELS = {
    # key: (label, capabilities, integrated, note)
    "wan2.2-ti2v-5b": ("Wan2.2 TI2V-5B（本地）", ("t2v", "i2v"), True, "Apache-2.0；单卡 24GB 起，A100 不需 offload；720P 24fps"),
    "wan2.1-t2v-1.3b": ("Wan2.1 T2V-1.3B（本地）", ("t2v",), True, "Apache-2.0；约 8GB 显存，480P，小卡也能跑"),
    "wan2.1-flf2v-14b": ("Wan2.1 FLF2V-14B（本地）", ("flf2v",), True, "Apache-2.0；首尾帧专用，80GB 卡"),
    "wan2.2-i2v-a14b": ("Wan2.2 I2V-A14B（本地）", ("i2v", "flf2v"), True, "Apache-2.0；80GB 卡；last_image 做首尾帧"),
    "qwen-image-2512": ("Qwen-Image-2512（本地）", ("t2i",), True, "Apache-2.0；80GB 卡，24GB 需 offload"),
    "qwen-image-edit-2511": ("Qwen-Image-Edit-2511（本地）", ("i2i",), True, "Apache-2.0；多图编辑"),
    "hunyuanvideo-1.5-480p": ("HunyuanVideo 1.5 480p（本地）", ("t2v", "i2v"), False, "腾讯社区许可；14GB 起；待接入"),
    "minimax-h3-open": ("MiniMax-H3 开源版（本地）", ("t2v", "flf2v", "ref2v"), False, "33B，两张 80GB 卡 bf16；音画同出；许可需审；待接入"),
    "ltx-2": ("LTX-2（本地）", ("t2v", "i2v", "flf2v"), False, "19B，音画同出；待接入"),
}


def local_specs() -> list[ModelSpec]:
    specs = []
    for key, (label, caps, integrated, note) in LOCAL_MODELS.items():
        params = [ratio(options=["16:9", "9:16", "1:1"]), duration([3, 5], 5)] if caps != ("t2i",) and caps != ("i2i",) else [ratio(options=["16:9", "9:16", "1:1"])]
        if "t2v" in caps or "i2v" in caps or "flf2v" in caps:
            params.append(resolution(["480p", "720p"], "480p"))
        params.append(Param("steps", "步数", options=[20, 30, 40, 50], default=30))
        params.append(Param("seed", "种子", kind="text", default=""))
        specs.append(ModelSpec("local", key, label, caps, params, integrated=integrated, kind="local", price_note="免费（自有 GPU）", note=note, family="本地"))
    return specs


def demo_specs() -> list[ModelSpec]:
    return [
        ModelSpec("demo", "demo-image", "演示图片（免费）", ("t2i", "i2i"), [ratio(), n_images()], kind="demo", price_note="免费", note="ffmpeg 生成的占位图，只用于测试流程", family="演示"),
        ModelSpec("demo", "demo-video", "演示视频（免费）", ("t2v", "i2v", "flf2v", "ref2v"), [ratio(), duration([3, 5], 3)], kind="demo", price_note="免费", note="首帧到尾帧的占位过渡，只用于测试流程", family="演示"),
    ]


def all_specs(settings=None) -> list[ModelSpec]:
    return kling_specs() + ark_specs() + dashscope_specs() + minimax_specs() + gemini_specs() + local_specs() + demo_specs()
