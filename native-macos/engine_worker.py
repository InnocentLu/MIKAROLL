"""One JSON request and response per process, using MikaRoll's existing engines."""
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import signal
import sys
from threading import Event

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engines.detection import detect_format
from engines.advanced import controls
from engines.repair import REPAIR_HINTS, repair_copy
from engines.formats import MARKDOWN, format_label, is_package, recommended_format, target_formats
from engines.pdf_options import PdfOptions, pdf_capabilities
from utils.helpers import ConversionCancelled, check_cancelled


def input_files(paths, warnings):
    def unreadable(_error):
        warnings["unreadable"] += 1

    for value in paths:
        if not isinstance(value, str) or not value.startswith("/") or "\0" in value:
            warnings["unsupported"] += 1
            continue
        initial = Path(value)
        if not initial.is_dir() or is_package(initial):
            yield initial
            continue
        found = False
        errors = warnings["unreadable"]
        for folder, directories, filenames in os.walk(initial, onerror=unreadable):
            path = Path(folder)
            directories[:] = sorted(name for name in directories if not name.startswith("."))
            packages = [name for name in directories if is_package(path / name)]
            directories[:] = [name for name in directories if name not in packages]
            for name in sorted(filenames + packages):
                if not name.startswith("."):
                    found = True
                    yield path / name
        if not found and warnings["unreadable"] == errors:
            warnings["empty"] += 1


def scan(request, stop):
    existing = set(request.get("existing", ()))
    warnings = {"unsupported": 0, "duplicates": 0, "empty": 0, "unreadable": 0}
    tasks = []
    for path in input_files(request["paths"], warnings):
        check_cancelled(stop)
        try:
            if not (path.is_file() or is_package(path)):
                warnings["unsupported"] += 1
                continue
            key = str(path.resolve(strict=True))
            if key in existing:
                warnings["duplicates"] += 1
                continue
            detected = detect_format(path)
            choices = target_formats(detected.extension)
            if getattr(sys, "frozen", False) and sys.platform == "darwin" and detected.extension == ".pdf":
                # The Apple Silicon beta excludes the OpenCV-based PDF-to-Word module.
                choices = tuple(choice for choice in choices if choice != ".docx")
        except (OSError, RuntimeError, ValueError):
            warnings["unreadable"] += 1
            continue
        if not choices:
            warnings["unsupported"] += 1
            continue
        structure = None
        scan_error = ""
        if detected.extension in MARKDOWN:
            from engines.markdown_engine import inspect_markdown

            try:
                structure = inspect_markdown(path)
            except UnicodeError:
                scan_error = "无法读取 UTF-8 文档标题"
            except (OSError, RuntimeError, ValueError):
                scan_error = "无法检查文档标题"
        caps = pdf_capabilities(detected.extension, ".pdf", structure, scan_error=scan_error)
        formats = [dict(id=target, label=format_label(target, detected.extension),
                        controls=[option.describe() for option in controls(detected.extension, target)])
                   for target in choices]
        repair_hint = REPAIR_HINTS.get(detected.extension)
        if repair_hint:
            formats.append(dict(id="repair", label="修复副本", controls=[]))
        tasks.append(dict(id=key, path=str(path), name=path.name, source=detected.extension, note=detected.note,
                          formats=formats, repairHint=repair_hint,
                          target=recommended_format(detected.extension, choices),
                          contentsReason=caps.contents_reason, pageNumbersReason=caps.page_numbers_reason))
        existing.add(key)
    return dict(rows=tasks, warnings=warnings)


def convert(request, stop):
    from engines.converter import convert_file

    paths = request["path"], request["folder"]
    if not all(isinstance(value, str) and value.startswith("/") and "\0" not in value for value in paths):
        raise ValueError("源文件和输出位置必须是本地绝对路径。")
    source, folder = map(Path, paths)
    if not folder.is_dir():
        raise ValueError("输出文件夹不存在或无法读取。")
    target = request["target"]
    if target == "repair":
        if request.get("advanced") or request.get("contents") or request.get("pageNumbers"):
            raise ValueError("修复任务不能同时转换格式。")
        result, detail = repair_copy(source, folder, stop, expected_source=request["source"])
        return dict(output=str(result), detail=detail)
    extras = PdfOptions(contents=request.get("contents") is True,
                        page_numbers=request.get("pageNumbers") is True) if target == ".pdf" else None
    notices = []
    result = convert_file(source, target, folder, pdf_options=extras, stop_event=stop, on_notice=notices.append,
                          advanced=request.get("advanced"), expected_source=request.get("source"))
    reply = dict(output=str(result))
    if notices:
        reply["detail"] = " ".join(notices)
    return reply


def main():
    stop = Event()

    def terminate(_signal, _frame):
        stop.set()

    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    try:
        request = json.load(sys.stdin)
        if request["operation"] == "pdf":
            from pdf_actions import pdf_action
            action = pdf_action
        else:
            action = {"scan": scan, "convert": convert}[request["operation"]]
        with redirect_stdout(sys.stderr):
            result = action(request, stop)
    except ConversionCancelled:
        result = {"error": "操作已停止。", "cancelled": True}
    except Exception as error:
        result = {"error": str(error) or type(error).__name__}
    json.dump(result, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
