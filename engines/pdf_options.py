from dataclasses import dataclass

from engines.formats import HTML, MARKDOWN, target_formats


@dataclass(frozen=True)
class PdfOptions:
    contents: bool = False
    page_numbers: bool = False


@dataclass(frozen=True)
class PdfCapabilities:
    contents_reason: str = ""
    page_numbers_reason: str = ""


def pdf_capabilities(source_type, target, structure=None, *, scan_error=""):
    if ".pdf" not in target_formats(source_type):
        reason = "此源格式没有 PDF 转换目标"
        return PdfCapabilities(reason, reason)
    if target != ".pdf":
        reason = "请先将目标格式设为 PDF"
        return PdfCapabilities(reason, reason)
    if source_type in MARKDOWN:
        if scan_error:
            return PdfCapabilities(scan_error)
        if structure is None:
            return PdfCapabilities("正在检查文档标题")
        if not structure.has_headings:
            return PdfCapabilities("文档中没有可生成目录的标题")
        if structure.has_toc_marker:
            return PdfCapabilities("原文已有 [TOC]，会保留")
        return PdfCapabilities()
    if source_type == ".epub":
        return PdfCapabilities("EPUB 转换尚未接入可见目录")
    if source_type in HTML:
        return PdfCapabilities("HTML 转换尚未接入可见目录")
    reason = "当前 PDF 导出引擎尚未接入"
    return PdfCapabilities(reason, reason)
