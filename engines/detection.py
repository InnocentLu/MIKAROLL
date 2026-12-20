from dataclasses import dataclass
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from engines.formats import HTML, MARKDOWN, QMC_INPUTS, is_package, target_formats


@dataclass(frozen=True)
class DetectedFormat:
    extension: str
    note: str = ""


def _zip_format(path, declared):
    try:
        with ZipFile(path) as archive:
            names = set(archive.namelist())
            if "word/document.xml" in names:
                return ".docx"
            if "ppt/presentation.xml" in names:
                return ".pptx"
            if "xl/workbook.xml" in names:
                return ".xlsx"
            if "META-INF/container.xml" in names and "mimetype" in names:
                if archive.getinfo("mimetype").file_size <= 32 and archive.read("mimetype").strip() == b"application/epub+zip":
                    return ".epub"
            if declared in {".pages", ".numbers", ".key"} and (
                "Index/Document.iwa" in names or "Index.zip" in names or "index.xml" in names
            ):
                return declared
    except (BadZipFile, OSError, RuntimeError):
        pass
    return ""


def _ole_format(path):
    try:
        from olefile import OleFileIO

        with OleFileIO(path) as archive:
            entries = {parts[0].casefold() for parts in archive.listdir() if len(parts) == 1}
        for stream, extension in (
            ("worddocument", ".doc"), ("powerpoint document", ".ppt"), ("workbook", ".xls"), ("book", ".xls"),
        ):
            if stream in entries:
                return extension
    except (ImportError, OSError, ValueError):
        pass
    return ""


_PDF_HEADER = re.compile(rb"%PDF-[0-9]\.[0-9](?=[\r\n\t ]|$)")
_PDF_TRAILER = re.compile(rb"(?:^|[\r\n])startxref\s+[0-9]+\s+%%EOF(?=[\r\n\t ]|$)")


def _is_pdf(path, header, declared):
    match = _PDF_HEADER.search(header[:1024])
    if match is None:
        return False
    prefix = header[:match.start()].removeprefix(b"\xef\xbb\xbf")
    if not prefix.strip(b"\0 \t\r\n\f") and declared not in MARKDOWN | HTML | {".csv", ".json"}:
        return True
    # A header mentioned in prose or shown as a code sample is ambiguous.
    # Check for the PDF cross-reference trailer, even if it is past the initial read.
    with path.open("rb") as stream:
        length = stream.seek(0, 2)
        stream.seek(max(0, length - 8192))
        return _PDF_TRAILER.search(stream.read()) is not None


def _signature(path, header, declared):
    for marker, extension in (
        (b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF87a", ".gif"),
        (b"GIF89a", ".gif"), (b"fLaC", ".flac"), (b"FLV\x01", ".flv"), (b"ID3", ".mp3"),
        (b"\x00\x00\x01\x00", ".ico"),
    ):
        if header.startswith(marker):
            return extension
    if _is_pdf(path, header, declared):
        return ".pdf"
    if header[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return _zip_format(path, declared)
    if header.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return _ole_format(path)
    if header[:4] in (b"II*\x00", b"MM\x00*"):
        return declared if declared in {".dng", ".nef", ".arw", ".cr2", ".orf", ".pef", ".rw2"} else ".tiff"
    if header.startswith(b"BM") and len(header) >= 18 and header[6:10] == b"\0" * 4:
        return ".bmp"
    if header[:4] in (b"RIFF", b"RF64"):
        return {b"WEBP": ".webp", b"WAVE": ".wav", b"AVI ": ".avi"}.get(header[8:12], "")
    if header.startswith(b"OggS"):
        return ".opus" if b"OpusHead" in header[:256] else ".ogg"
    if header[4:8] == b"ftyp":
        brands = {header[index:index+4] for index in range(8, min(len(header), int.from_bytes(header[:4], "big"), 128), 4)}
        if brands & {b"avif", b"avis"}:
            return ".avif"
        if brands & {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}:
            return ".heic"
        if b"qt  " in brands:
            return ".mov"
        if brands & {b"M4A ", b"M4B "}:
            return ".m4a"
        return declared if declared in {".mp4", ".m4v", ".mov", ".m4a"} else ".mp4"
    if header.startswith(b"\x1a\x45\xdf\xa3"):
        return ".webm" if b"webm" in header[:256] else ".mkv"
    if len(header) >= 377 and all(header[offset] == 0x47 for offset in (0, 188, 376)):
        return ".ts"
    if len(header) >= 7 and header[0] == 0xff and header[1] & 0xf6 == 0xf0:
        return ".aac"
    if re.match(rb"\s*(?:\xef\xbb\xbf\s*)?(?:<\?xml[^>]*>\s*)?(?:<!--.*?-->\s*)*<svg\b", header, re.DOTALL):
        return ".svg"
    return ""


_EQUIVALENT = ({".jpg", ".jpeg"}, {".tiff", ".tif"}, {".heic", ".heif"}, {".ogg", ".oga"})


def detect_format(path):
    path = Path(path)
    declared = path.suffix.lower()
    if is_package(path):
        return DetectedFormat(declared)
    with path.open("rb") as stream:
        header = stream.read(8192)
    actual = _signature(path, header, declared)
    if actual:
        if actual == declared or any({actual, declared} <= group for group in _EQUIVALENT):
            return DetectedFormat(declared)
        label = declared[1:].upper() if declared else "无扩展名"
        return DetectedFormat(actual, f"文件名标记为 {label}，根据内容识别为 {actual[1:].upper()}。")
    if declared in HTML:
        from engines.html_engine import looks_like_html

        if not looks_like_html(header):
            return DetectedFormat("")
        return DetectedFormat(declared, "离线打印本地样式和图片，TXT 仅提取静态正文。")
    if declared in MARKDOWN | {".csv", ".json"}:
        try:
            header.decode("utf-8-sig", errors="strict") if len(header) < 8192 else header.decode("utf-8-sig", errors="ignore")
        except UnicodeError:
            return DetectedFormat(declared, "未识别为 UTF-8 文本，将由转换引擎进一步检查。")
        if b"\0" in header:
            return DetectedFormat(declared, "检测到二进制数据，将由转换引擎检查。")
        return DetectedFormat(declared)
    if declared in QMC_INPUTS:
        return DetectedFormat(declared, "QQ 音乐加密格式按扩展名识别，内容将在解密时验证。")
    if target_formats(declared):
        return DetectedFormat(declared, "未识别到明确的文件签名，将按扩展名交给转换引擎检查。")
    return DetectedFormat("")
