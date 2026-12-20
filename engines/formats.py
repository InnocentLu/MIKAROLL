import sys
from pathlib import Path


PRESENTATIONS = {".ppt", ".pptx", ".key"}
WORD_DOCUMENTS = {".doc", ".docx", ".pages"}
SPREADSHEETS = {".xls", ".xlsx", ".numbers"}
MARKDOWN = {".md", ".markdown"}
HTML = frozenset({".html", ".htm"})
PAGE_IMAGES = (".png", ".jpg", ".long.png")

IMAGE_INPUTS = {
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff",
    ".ico", ".avif", ".heic", ".heif", ".gif", ".svg",
}
IMAGE_TARGETS = (".png", ".jpg", ".webp", ".avif", ".heic", ".tiff", ".bmp", ".ico", ".gif")
AUDIO_TARGETS = (".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".opus")
VIDEO_TARGETS = (".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".ts")
AUDIO_INPUTS = {*AUDIO_TARGETS, ".oga"}
VIDEO_INPUTS = {*VIDEO_TARGETS, ".m4v"}
QMC_INPUTS = {
    ".mflac", ".mflac0", ".mgg", ".mgg0", ".mgg1", ".mggl",
    ".qmcflac", ".qmcogg", ".qmc0", ".qmc2", ".qmc3", ".qmc4", ".qmc6", ".qmc8",
}


def target_formats(source, platform=None):
    platform = sys.platform if platform is None else platform
    mac = platform == "darwin"
    if source == ".key":
        return (".pdf", ".pptx", *PAGE_IMAGES) if mac else ()
    if source in PRESENTATIONS:
        native = (".key",) if mac else ()
        modern = (".pptx",) if source == ".ppt" else ()
        return (".pdf", *native, *modern, ".docx", *PAGE_IMAGES)
    if source == ".pages":
        return (".pdf", ".docx", ".txt") if mac else ()
    if source in WORD_DOCUMENTS:
        native = (".pages",) if mac else ()
        modern = (".docx",) if source == ".doc" else ()
        return (".pdf", *native, *modern, ".md", ".txt")
    if source == ".numbers":
        return (".pdf", ".xlsx", ".csv") if mac else ()
    if source in SPREADSHEETS:
        native = (".numbers",) if mac else ()
        modern = (".xlsx",) if source == ".xls" else ()
        return (".pdf", *native, *modern, ".csv")
    if source == ".pdf":
        return (".docx", *PAGE_IMAGES, ".txt")
    if source in MARKDOWN:
        return (".pdf", ".docx", ".html", ".pptx", ".txt")
    if source in HTML:
        return (".pdf", ".txt")
    if source == ".epub":
        return (".pdf", ".txt")
    if source == ".csv":
        return (".xlsx", ".json")
    if source == ".json":
        return (".csv",)
    if source in IMAGE_INPUTS:
        video = VIDEO_TARGETS if source == ".gif" else ()
        return (*IMAGE_TARGETS, *video)
    if source in VIDEO_INPUTS:
        return (".mp3", *VIDEO_TARGETS, ".gif", *AUDIO_TARGETS[1:])
    if source in AUDIO_INPUTS | QMC_INPUTS:
        preferred = ".mp3"
        if source in {".mflac", ".mflac0", ".qmcflac"}:
            preferred = ".flac"
        elif source in {".mgg", ".mgg0", ".mgg1", ".mggl", ".qmcogg", ".qmc2", ".qmc4", ".qmc6", ".qmc8"}:
            preferred = ".ogg"
        return (preferred, *(fmt for fmt in AUDIO_TARGETS if fmt != preferred))
    return ()


def recommended_format(source, choices):
    if source in IMAGE_INPUTS:
        return ".webp" if source == ".png" else ".png"
    if source in VIDEO_INPUTS and source != ".mp4":
        return ".mp4"
    if source == ".mp3":
        return ".wav"
    return choices[0]


def is_package(path):
    path = Path(path)
    return path.suffix.lower() in {".key", ".pages", ".numbers"} and path.is_dir()


def format_label(target, source=None):
    if target == ".long.png":
        return "PNG 长图"
    label = target[1:].upper()
    if source in PRESENTATIONS | {".pdf"} and target in PAGE_IMAGES:
        label += " 分页"
    return label
