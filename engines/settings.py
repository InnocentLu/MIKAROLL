from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ImageSettings:
    max_width: int | None = None
    quality: int = 90
    strip_exif: bool = False


@dataclass(frozen=True)
class VideoSettings:
    max_width: int | None = None
    crf: int | None = None
    gif_start: float | None = None
    gif_duration: float | None = None
    subtitles: Path | None = None
