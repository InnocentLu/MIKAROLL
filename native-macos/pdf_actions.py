"""Offline PDF actions for the macOS JSON worker. All indices here are zero-based."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

from engines.converter import _publish_output, convert_pdf_pages
from engines.pdf_tools import _page_indices
from utils.helpers import check_cancelled


def _local(value):
    if not isinstance(value, str) or not value.startswith("/") or "\0" in value:
        raise ValueError("请选择本机上的文件或文件夹。")
    return Path(value)


def _signature_present(pdf):
    if pdf.get_sigflags() > 0 or pdf.xref_get_key(pdf.pdf_catalog(), "Perms/DocMDP")[0] != "null":
        return True
    if pdf.is_form_pdf:
        for page in pdf:
            if any(w.is_signed for w in page.widgets(types=[pymupdf.PDF_WIDGET_TYPE_SIGNATURE])):
                return True
    return False


def _inspect(path):
    if not path.is_file():
        raise ValueError(f"找不到 {path.name}，请重新导入。")
    try:
        stat = path.stat()
        with pymupdf.open(path) as pdf:
            if not pdf.is_pdf:
                raise ValueError(f"{path.name} 不是 PDF。")
            if pdf.needs_pass or pdf.xref_get_key(-1, "Encrypt")[0] != "null":
                raise ValueError(f"{path.name} 已加密，请先用密码解锁并保存未加密副本。")
            if pdf.is_repaired or not pdf.page_count:
                raise ValueError(f"{path.name} 已损坏或没有页面，请先尝试修复副本。")
            return pdf.page_count, _signature_present(pdf), stat.st_size, stat.st_mtime_ns, stat.st_ino
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError) as exc:
        raise ValueError(f"{path.name} 已损坏或无法读取，请先检查原件。") from exc


def _order(indices):
    # Consecutive pages form a single range. Preserve the existing parser's
    # first-occurrence order even when the user asks for e.g. 9,2-5.
    groups = []
    for page in indices:
        if groups and page == groups[-1][1] + 1:
            groups[-1][1] = page
        else:
            groups.append([page, page])
    return "、".join(str(a+1) if a == b else f"{a+1}–{b+1}" for a, b in groups)


def _assemble(paths, stage, selection, stop, count):
    file = convert_pdf_pages(paths, stage, selection=selection, stop_event=stop)
    _verify(file, count)
    return file


def _verify(path, count):
    with pymupdf.open(path) as result:
        if result.is_repaired or not result.is_pdf or result.page_count != count:
            raise ValueError("生成的 PDF 未通过页数或完整性检查，没有保存。")
        for page in result:
            if page.rect.is_empty:
                raise ValueError("生成的 PDF 有无效页面，没有保存。")


def _sections(request, selection, total):
    every = request.get("every")
    if every is not None:
        if type(every) is not int or every <= 0:
            raise ValueError("请输入大于 0 的整数。")
        return [(n, min(n+every, total)-1) for n in range(0, total, every)]
    result = []
    for part in selection.replace("，", ",").split(","):
        pages = _page_indices(part, total)
        result.append((pages[0], pages[-1]))
    return result


def _part_names(sections):
    digits = max(3, len(str(len(sections))))
    return [f"{n:0{digits}}_{first+1}-{last+1}.pdf"
            for n, (first, last) in enumerate(sections, 1)]


def _split(doc, dest, sections, stop):
    dest.mkdir()
    for name, (first, last) in zip(_part_names(sections), sections):
        check_cancelled(stop)
        output = dest / name
        with pymupdf.open() as part:
            part.insert_pdf(doc, from_page=first, to_page=last)
            part.save(output, garbage=3, deflate=True)
        _verify(output, last-first+1)


def _compress(doc, file, smaller):
    options = dict(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=1)
    doc.save(file, **options)
    if smaller:
        if not hasattr(doc, "rewrite_images"):
            raise ValueError("当前 PDF 引擎不支持缩小图片，请选择保留清晰度。")
        doc.rewrite_images(dpi_threshold=185, dpi_target=150, quality=78, bitonal=False)
        # JPEG can be bigger for diagrams or flat colours. Keep the better candidate.
        candidate = file.with_name("downsampled.pdf")
        doc.save(candidate, **options)
        if candidate.stat().st_size < file.stat().st_size:
            candidate.replace(file)


def pdf_action(request, stop):
    tool = request.get("pdfTool")
    paths = [_local(value) for value in request.get("paths", [])]
    if not paths or (tool != "merge" and len(paths) != 1):
        raise ValueError("请选择需要处理的 PDF。")
    if len({path.resolve() for path in paths}) != len(paths):
        raise ValueError("同一个 PDF 只能选择一次。")
    stats = []
    for path in paths:
        check_cancelled(stop)
        stats.append(_inspect(path))
    total = sum(s[0] for s in stats)
    before = sum(s[2] for s in stats)
    signed = any(s[1] for s in stats)
    info = dict(pageCount=total, signed=signed, beforeBytes=before)
    plan = request.get("plan") is True
    selection = request.get("selection", "").strip()
    if len(selection) > 2000:
        raise ValueError("页码太长，请合并相邻的页段。")
    path = paths[0]
    try:
        if tool == "merge":
            if len(paths) < 2:
                raise ValueError("请至少选择两份 PDF。")
            summary = f"已选 {len(paths)} 份，共 {total} 页。按列表从上到下合并。"
        elif tool == "extract":
            pages = _page_indices(selection, total)
            summary = f"导出 {len(pages)} 页，顺序为 {_order(pages)}。重复页只保留第一次。"
        elif tool == "split":
            sections = _sections(request, selection, total)
            summary = f"将生成 {len(sections)} 份 PDF，按顺序编号并放入新文件夹。"
        elif tool == "rotate":
            angle = request.get("angle")
            if angle not in (-90, 90):
                raise ValueError("请选择向左或向右旋转 90°。")
            pages = range(total) if request.get("allPages") is True else _page_indices(selection, total)
            summary = f"将旋转 {len(pages)} 页，其他页面保持不变。"
        elif tool == "compress":
            summary = ("缩小高分辨率图片，细节可能减少。保留原有文字层。" if request.get("smaller")
                       else "清理重复数据，不降低图片分辨率。")
        else:
            raise ValueError("不支持这个 PDF 操作。")
    except ValueError as error:
        if plan:
            return dict(info, problem=str(error))
        raise
    if plan:
        if tool == "split":
            info["partNames"] = _part_names(sections)
        return dict(info, detail=summary)
    if signed and request.get("acceptSignatureLoss") is not True:
        raise ValueError("文件带有数字签名，编辑后的 PDF 不能沿用原签名状态。请先确认。")
    folder = _local(request.get("folder"))
    if not folder.is_dir():
        raise ValueError("输出文件夹不存在，请重新选择。")
    with TemporaryDirectory(prefix=".mikaroll-", dir=folder) as temp:
        stage = Path(temp)
        if tool in ("merge", "extract"):
            file = _assemble(paths, stage, selection if tool == "extract" else "", stop,
                             len(pages) if tool == "extract" else total)
        else:
            with pymupdf.open(path) as doc:
                if tool == "split":
                    file = stage / (path.stem + "_拆分")
                    _split(doc, file, sections, stop)
                elif tool == "rotate":
                    file = stage / (path.stem + "_旋转.pdf")
                    for i in pages:
                        check_cancelled(stop)
                        page = doc[i]
                        page.set_rotation((page.rotation + angle) % 360)
                    doc.save(file, garbage=3, deflate=True)
                elif tool == "compress":
                    file = stage / (path.stem + "_压缩.pdf")
                    _compress(doc, file, request.get("smaller") is True)
            if tool != "split":
                _verify(file, total)
        check_cancelled(stop)
        for path, prior in zip(paths, stats):
            st = path.stat()
            if (st.st_size, st.st_mtime_ns, st.st_ino) != prior[2:]:
                raise ValueError("处理期间原文件有变化，请重新导入。")
        if tool == "compress":
            info["afterBytes"] = file.stat().st_size
            if info["afterBytes"] >= before:
                return dict(info, detail="文件没有变小，已保留原件，未另存。")
            summary = "已保存较小的副本。"
        saved = _publish_output(file, folder / file.name)
        return dict(info, output=str(saved), detail=summary)
