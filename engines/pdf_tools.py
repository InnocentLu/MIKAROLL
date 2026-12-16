from pathlib import Path
import re

from utils.helpers import check_cancelled


def _page_indices(selection, count):
    result = []
    seen = set()
    for item in selection.replace("，", ",").split(","):
        match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", item)
        if not match:
            raise ValueError("请输入页码或范围，例如 1,3-5。")
        start = int(match[1])
        end = int(match[2] or start)
        if not 1 <= start <= end <= count:
            raise ValueError(f"页码范围超出文档的 1–{count} 页。")
        for index in range(start - 1, end):
            if index not in seen:
                result.append(index)
                seen.add(index)
    return result


def assemble_pdf(sources, output, selection, stop_event):
    import pymupdf

    with pymupdf.open() as result:
        for source in sources:
            check_cancelled(stop_event)
            with pymupdf.open(source) as document:
                if not document.is_pdf or not document.page_count:
                    raise ValueError(f"{Path(source).name} 不是可读取的 PDF。")
                if document.needs_pass:
                    raise ValueError(f"{Path(source).name} 需要密码，请先解锁。")
                if selection:
                    document.select(_page_indices(selection, document.page_count))
                result.insert_pdf(document)
        check_cancelled(stop_event)
        result.save(output, garbage=3, deflate=True)
