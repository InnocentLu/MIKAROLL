"""Format-specific presets shared by the native scanner and conversion worker."""
from dataclasses import dataclass

from engines.formats import (AUDIO_INPUTS, AUDIO_TARGETS, IMAGE_INPUTS, IMAGE_TARGETS,
                             PAGE_IMAGES, PRESENTATIONS, VIDEO_INPUTS, VIDEO_TARGETS)
from engines.settings import ImageSettings, VideoSettings


@dataclass(frozen=True)
class Control:
    key: str
    title: str
    choices: tuple
    default: int = 0

    def describe(self):
        return dict(id=self.key, title=self.title, labels=[name for name, _ in self.choices], defaultIndex=self.default)


def _width():
    return Control("width", "最大宽度 · 像素", (("原尺寸", None), ("1280", 1280), ("1920", 1920), ("2560", 2560)))


def controls(source, target):
    if source in IMAGE_INPUTS and target in IMAGE_TARGETS:
        if target != ".ico":
            yield _width()
        if target in {".jpg", ".webp", ".avif", ".heic"}:
            quality = (("小巧", 65), ("均衡", 90), ("精细", 95))
            if target == ".webp":
                quality += (("无损", "lossless"),)
            yield Control("quality", "图像质量", quality, 1)
        if target in {".jpg", ".bmp"} and source not in {".jpg", ".jpeg", ".bmp"}:
            yield Control("matte", "透明区域填充", (("白色", "white"), ("黑色", "black")))
        if target == ".png":
            yield Control("strip", "移除 EXIF", (("否", False), ("是", True)))
    elif source in VIDEO_INPUTS and target == ".gif":
        yield Control("width", "最大宽度 · 像素", (("320", 320), ("640", 640), ("960", 960)), 1)
        yield Control("fps", "每秒帧数", (("8", 8), ("12", 12), ("24", 24)), 1)
        yield Control("start", "从第几秒开始", (("0", None), ("1", 1), ("5", 5), ("10", 10)))
        yield Control("duration", "截取时长", (("到结尾", None), ("3 秒", 3), ("5 秒", 5), ("10 秒", 10)))
    elif target in VIDEO_TARGETS and source in VIDEO_INPUTS | {".gif"}:
        yield _width()
        if target != ".avi":
            small, normal, fine = (38, 31, 25) if target == ".webm" else (28, 23, 18)
            yield Control("crf", "视频质量", (("小巧", small), ("均衡", normal), ("精细", fine)), 1)
        if source != ".gif":
            yield Control("mute", "声音", (("保留", False), ("静音", True)))
    elif target in AUDIO_TARGETS and source in AUDIO_INPUTS | VIDEO_INPUTS:
        if target in {".mp3", ".m4a", ".aac", ".opus"}:
            yield Control("bitrate", "音频码率 · kbps", (("默认", None), ("96", 96), ("128", 128), ("192", 192)))
        yield Control("channels", "声道", (("自动", None), ("单声道", 1), ("立体声", 2)))
        if target != ".opus":
            yield Control("rate", "采样率 · kHz", (("自动", None), ("44.1", 44100), ("48", 48000)))
    elif source in PRESENTATIONS | {".pdf"} and target in PAGE_IMAGES:
        yield Control("dpi", "导出分辨率 · DPI", (("96", 96), ("144", 144), ("300", 300)),
                      1 if target == ".long.png" else 2)
    elif source == ".csv" or (source in {".xlsx", ".json"} and target == ".csv"):
        if source == ".csv":
            yield Control("encoding", "读取编码", (("UTF-8", "utf-8-sig"), ("GB18030", "gb18030"), ("UTF-16", "utf-16")))
        yield Control("delimiter", "CSV 分隔符", (("逗号", ","), ("分号", ";"), ("制表符", "\t")))


def conversion_settings(source, target, selected):
    """Only resolve values from our allowlist, never forward raw UI or CLI input."""
    specs = {spec.key: spec for spec in controls(source, target)}
    if not isinstance(selected, dict) or selected.keys() - specs.keys():
        raise ValueError("所选参数不适用于当前格式，请重新选择。")
    values = {}
    for key, index in selected.items():
        choices = specs[key].choices
        if type(index) is not int or not 0 <= index < len(choices):
            raise ValueError(f"「{specs[key].title}」选项无效。")
        values[key] = choices[index][1]
    if source in IMAGE_INPUTS and target in IMAGE_TARGETS:
        quality = values.get("quality", 90)
        return dict(image_settings=ImageSettings(
            max_width=values.get("width"), quality=90 if quality == "lossless" else quality,
            lossless=quality == "lossless", strip_exif=values.get("strip", False),
            matte=values.get("matte", "white")))
    if target in VIDEO_TARGETS + AUDIO_TARGETS + (".gif",):
        return dict(video_settings=VideoSettings(
            max_width=values.get("width"), crf=values.get("crf"), mute=values.get("mute", False),
            gif_start=values.get("start"), gif_duration=values.get("duration"), gif_fps=values.get("fps", 12),
            audio_bitrate=values.get("bitrate"), channels=values.get("channels"), sample_rate=values.get("rate")))
    return values
