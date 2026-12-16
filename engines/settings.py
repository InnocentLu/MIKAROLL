from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ImageSettings:
    max_width: int | None = None
    quality: int = 90
    strip_exif: bool = False
    lossless: bool = False
    matte: str = "white"


@dataclass(frozen=True)
class VideoSettings:
    max_width: int | None = None
    crf: int | None = None
    gif_start: float | None = None
    gif_duration: float | None = None
    subtitles: Path | None = None
    gif_fps: int = 12
    mute: bool = False
    audio_bitrate: int | None = None
    channels: int | None = None
    sample_rate: int | None = None
