"""Narrow structural recovery. Never overwrite or silently replace an input."""
from pathlib import Path
import struct
import tempfile
import wave

from engines.detection import detect_format
from utils.helpers import check_cancelled

REPAIR_HINTS = {
    ".pdf": "尝试重建 PDF 索引。只能保留可读取的页面，请核对内容。",
    ".png": "仅补齐静态 PNG 的结束块，无法补回缺失的像素。",
    ".wav": "修正标准 PCM WAV 的长度，保留现有完整音频帧。缺失的声音无法补回。",
}
_IEND = bytes.fromhex("0000000049454e44ae426082")


def _copy(reader, writer, length, stop):
    while length:
        check_cancelled(stop)
        chunk = reader.read(min(length, 1024 * 1024))
        if not chunk:
            raise ValueError("读取未完成，请检查源文件是否发生变化。")
        writer.write(chunk)
        length -= len(chunk)


def _png(source, output, stop):
    from PIL import Image

    size = source.stat().st_size
    with source.open("rb") as reader, output.open("wb") as writer:
        if reader.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("PNG 文件头无效。")
        has_data = False
        while size - reader.tell() >= 12:
            check_cancelled(stop)
            length, kind = struct.unpack(">I4s", reader.read(8))
            if kind == b"IEND":
                raise ValueError("已存在 PNG 结束块，不适用此修复。")
            if kind == b"acTL":
                raise ValueError("暂不修复动画 PNG。")
            if length + 4 > size - reader.tell():
                raise ValueError("PNG 数据块已截断，无法只靠补齐文件尾修复。")
            has_data |= kind == b"IDAT"
            reader.seek(length + 4, 1)
        offset = reader.tell()
        if not has_data or not _IEND.startswith(reader.read(12)):
            raise ValueError("没有找到可安全补齐的 PNG 文件尾。")
        reader.seek(0)
        _copy(reader, writer, offset, stop)
        writer.write(_IEND)
    try:
        with Image.open(output) as im:
            im.verify()  # check chunk CRCs before decoding pixels
        with Image.open(output) as im:
            im.load()
    except (OSError, SyntaxError, ValueError) as exc:
        raise ValueError("PNG 校验或解码失败，未保存副本。") from exc
    return "已补齐 PNG 结束块并验证解码"


def _wav(source, output, stop):
    # Only unambiguous canonical 44-byte headers with a final data chunk.
    size = source.stat().st_size
    with source.open("rb") as reader, output.open("wb") as writer:
        header = reader.read(44)
        if (header[:4] != b"RIFF" or header[8:16] != b"WAVEfmt " or header[36:40] != b"data"
                or len(header) != 44 or size > 0xffffffff):
            raise ValueError("仅支持标准 44 字节文件头、单数据块的 PCM WAV。")
        fmt_size, codec, channels, rate, byte_rate, align, bits = struct.unpack("<IHHIIHH", header[16:36])
        if (fmt_size != 16 or codec != 1 or bits not in (16, 24, 32) or channels not in (1, 2)
                or not rate or align != channels * bits // 8 or byte_rate != rate * align):
            raise ValueError("仅支持参数完整的单声道或双声道 16/24/32 位 PCM WAV。")
        declared = int.from_bytes(header[40:], "little")
        available = size - 44
        if declared < available and not (declared % 2 and declared + 1 == available):
            raise ValueError("WAV 尾部有额外数据，不能安全判断音频边界。")
        length = min(available, declared) // align * align
        if not length:
            raise ValueError("没有可保留的完整音频帧。")
        riff_size = 36 + length + length % 2
        if declared == length and size == riff_size + 8 and int.from_bytes(header[4:8], "little") == riff_size:
            raise ValueError("WAV 长度正确，无需修复。")
        writer.write(b"RIFF" + struct.pack("<I", riff_size) + header[8:40] + struct.pack("<I", length))
        _copy(reader, writer, length, stop)
        if length % 2:
            writer.write(b"\0")
    with wave.open(str(output), "rb") as audio:
        if audio.getnframes() * align != length or output.stat().st_size != riff_size + 8:
            raise ValueError("WAV 长度校验失败。")
    return f"已保留 {length // align} 帧，约 {length / byte_rate:.2f} 秒，请试听"


def _pdf(source, output, stop):
    import pymupdf

    try:
        with pymupdf.open(source, filetype="pdf") as pdf:
            if pdf.needs_pass or pdf.xref_get_key(-1, "Encrypt")[0] != "null":
                raise ValueError("不修复加密 PDF，请使用未加密的原件。")
            if pdf.get_sigflags() > 0:
                raise ValueError("重写可能破坏数字签名，已停止修复。")
            if not pdf.is_repaired:
                raise ValueError("未检测到可重建的 PDF 索引错误。")
            count = pdf.page_count
            if count < 1:
                raise ValueError("没有可读取的 PDF 页面。")
            check_cancelled(stop)
            pdf.save(output, garbage=1, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
        pymupdf.TOOLS.mupdf_warnings()  # discard the expected input xref diagnostics
        with pymupdf.open(output) as copy:
            if copy.is_repaired or copy.page_count != count:
                raise ValueError("PDF 索引或页数校验失败。")
            has_marks = False
            for page in copy:
                check_cancelled(stop)
                has_marks |= bool(page.get_bboxlog())
                scale = min(1, 256 / max(1, page.rect.width, page.rect.height))
                page.get_pixmap(matrix=pymupdf.Matrix(scale, scale))
            if not has_marks or pymupdf.TOOLS.mupdf_warnings():
                raise ValueError("页面为空或解码存在异常，无法确认修复结果。")
    except (RuntimeError, pymupdf.FileDataError) as exc:
        raise ValueError("无法重建可读取的 PDF，请尝试从备份恢复。") from exc
    return f"已重建索引，可读取 {count} 页，请核对内容"


def repair_copy(source, folder, stop_event=None, *, expected_source=None):
    from engines.converter import _publish_output

    source = Path(source)
    check_cancelled(stop_event)
    fmt = detect_format(source).extension
    if expected_source is not None and fmt != expected_source:
        raise ValueError("文件格式已变化，请重新导入。")
    handler = {".png": _png, ".wav": _wav, ".pdf": _pdf}.get(fmt)
    if handler is None:
        raise ValueError("此格式不支持修复。")
    with tempfile.TemporaryDirectory(prefix=".mikaroll-", dir=folder) as temp:
        staged = Path(temp) / ("copy" + fmt)
        detail = handler(source, staged, stop_event)
        check_cancelled(stop_event)
        result = _publish_output(staged, Path(folder) / (source.stem + "_修复" + fmt))
        return result, detail
