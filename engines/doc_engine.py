import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from engines.formats import (
    HTML, MARKDOWN, PAGE_IMAGES, PRESENTATIONS, SPREADSHEETS, WORD_DOCUMENTS, target_formats,
)
from utils.helpers import check_cancelled, find_tool, require_command_success, run_command


_NATIVE_APPS = {
    ".key": ("Keynote", "com.apple.Keynote", "com.apple.iWork.Keynote", {".pdf": "PDF", ".pptx": "Microsoft PowerPoint"}),
    ".pages": ("Pages", "com.apple.Pages", "com.apple.iWork.Pages",
               {".pdf": "PDF", ".docx": "Microsoft Word", ".txt": "unformatted text"}),
    ".numbers": ("Numbers", "com.apple.Numbers", "com.apple.iWork.Numbers",
                 {".pdf": "PDF", ".xlsx": "Microsoft Excel", ".csv": "CSV"}),
}


def _mac_app_id(*bundle_ids):
    lookup = """
ObjC.import('AppKit');
function run(ids) {
    for (const id of ids) {
        const url = $.NSWorkspace.sharedWorkspace.URLForApplicationWithBundleIdentifier(id);
        if (!url.isNil()) return id;
    }
    return '';
}
"""
    result = subprocess.run(
        ["/usr/bin/osascript", "-l", "JavaScript", "-e", lookup, *bundle_ids],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode:
        raise RuntimeError(f"无法查询 macOS 上已安装的应用。\n{result.stderr.strip()}")
    return result.stdout.strip()


def _run_native_export(name, script, *args, timeout):
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", script, *map(str, args)],
            capture_output=True, text=True, timeout=timeout + 10,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{name} 响应超时。请检查该应用是否有打开、授权或导出提示。") from error
    if result.returncode:
        message = result.stderr.strip()
        if "(-1743)" in message:
            raise RuntimeError(
                f"macOS 未授权控制 {name}。请在「系统设置 → 隐私与安全性 → 自动化」允许控制该应用。\n{message}"
            )
        if "(-1712)" in message:
            raise RuntimeError(f"{name} 响应超时。请检查该应用是否有打开、授权或导出提示。\n{message}")
        raise RuntimeError(f"{name} 导出失败。\n{message}")


def _mac_word_pdf(source, output, temp):
    bundle_id = _mac_app_id("com.microsoft.Word")
    if not bundle_id:
        raise RuntimeError("未找到 Microsoft Word。请确认已安装并可正常启动。")
    copy = temp / f"MikaRoll-{temp.name}.doc"
    shutil.copy2(source, copy)
    timeout = 45
    script = f"""
on run argv
    set inFile to POSIX file (item 1 of argv)
    set outFile to POSIX file (item 2 of argv)
    tell application id "{bundle_id}"
        with timeout of {timeout} seconds
            open file name (inFile as text) read only true add to recent files false confirm conversions false
            set docName to item 3 of argv
            if not (exists document docName) then error "Word could not open the copied DOC."
            set myDoc to document docName
            try
                save as myDoc file name (outFile as text) file format format PDF add to recent files false
            on error errorText number errorCode
                try
                    close myDoc saving no
                end try
                error errorText number errorCode
            end try
            close myDoc saving no
        end timeout
    end tell
end run
"""
    _run_native_export("Microsoft Word", script, copy, output, copy.name, timeout=timeout)
    if not output.is_file() or not output.stat().st_size:
        raise RuntimeError("Microsoft Word 没有生成 PDF。")


def _mac_convert(source, output, native_type, temp, *, timeout=120):
    name, current_id, legacy_id, exports = _NATIVE_APPS[native_type]
    bundle_id = _mac_app_id(current_id, legacy_id)
    if not bundle_id:
        raise RuntimeError(f"未找到 {name}。请确认已安装并可正常启动。")
    target = output.suffix.lower()
    # Some Office imports become untitled documents. Work on a copy in all cases so
    # closing the import cannot affect a document the user already has open.
    import_dir = temp / "native-input"
    import_dir.mkdir(exist_ok=True)
    copy = import_dir / source.name
    if source.is_dir():
        shutil.copytree(source, copy)
    else:
        shutil.copy2(source, copy)

    action = "save myDoc in outFile" if target == native_type else f"export myDoc to outFile as {exports[target]}"
    export_path = output
    if target == ".csv":
        export_path = temp / "csv-export"

    script = f"""
on run argv
    set inFile to POSIX file (item 1 of argv)
    set outFile to POSIX file (item 2 of argv)
    tell application id "{bundle_id}"
        with timeout of {timeout} seconds
            set myDoc to open inFile
            try
                {action}
            on error errorText number errorCode
                try
                    close myDoc saving no
                end try
                error errorText number errorCode
            end try
            close myDoc saving no
        end timeout
    end tell
end run
"""
    _run_native_export(name, script, copy, export_path, timeout=timeout)

    if target == ".csv":
        if not export_path.exists() and export_path.with_suffix(".csv").is_file():
            export_path = export_path.with_suffix(".csv")
        if export_path.is_file():
            export_path.rename(output)
        elif export_path.is_dir():
            files = list(export_path.rglob("*.csv"))
            if len(files) == 1:
                files[0].rename(output)
            elif files:
                export_path.rename(output)


def _office_convert(source, output, native_type, temp, stop_event):
    check_cancelled(stop_event)
    if sys.platform == "darwin":
        if source.suffix.lower() == ".doc" and output.suffix.lower() == ".pdf":
            # Word opens legacy binary documents directly. Pages still works
            # as a fallback on macOS systems where Word is unavailable.
            word_output = temp / "word-export.pdf"
            try:
                _mac_word_pdf(source, word_output, temp)
            except RuntimeError as word_error:
                check_cancelled(stop_event)
                try:
                    _mac_convert(source, output, native_type, temp, timeout=45)
                except RuntimeError as pages_error:
                    raise RuntimeError(f"{word_error}\n\n{pages_error}") from pages_error
                if not output.is_file() or not output.stat().st_size:
                    raise RuntimeError(f"{word_error}\n\nPages 没有生成 PDF。") from word_error
            else:
                word_output.replace(output)
        else:
            _mac_convert(source, output, native_type, temp)
    else:
        soffice = find_tool("soffice")
        if soffice is None:
            if sys.platform == "win32" and native_type in {".key", ".pages"}:
                _windows_office(source, output, native_type)
                return
            raise RuntimeError("此转换需要安装 LibreOffice，并让程序能找到 soffice。")
        export_dir = temp / "office-export"
        export_dir.mkdir(exist_ok=True)
        target = output.suffix.lower()
        fmt = "txt:Text (encoded):UTF8" if target == ".txt" else target[1:]
        result = run_command([
            soffice, f"-env:UserInstallation={(temp / 'lo-profile').as_uri()}",
            "--headless", "--convert-to", fmt, "--outdir", str(export_dir), str(source),
        ], stop_event, timeout=135)
        require_command_success(result, "LibreOffice")
        exported = export_dir / (source.stem + target)
        if exported.is_file():
            exported.rename(output)
    check_cancelled(stop_event)


def _windows_office(source, output, native_type):
    try:
        from comtypes import CoInitialize, CoUninitialize
        from comtypes.client import CreateObject
    except ImportError as error:
        raise RuntimeError("此转换需要 LibreOffice，或 Microsoft Office 与 comtypes。") from error

    CoInitialize()
    try:
        if native_type == ".key":
            app = CreateObject("PowerPoint.Application")
            try:
                document = app.Presentations.Open(str(source), ReadOnly=True, WithWindow=False)
                try:
                    document.SaveAs(str(output), {".pdf": 32, ".pptx": 24}[output.suffix.lower()])
                finally:
                    document.Close()
            finally:
                app.Quit()
        else:
            app = CreateObject("Word.Application")
            try:
                document = app.Documents.Open(str(source), ReadOnly=True)
                try:
                    target = output.suffix.lower()
                    if target == ".txt":
                        document.SaveAs2(str(output), FileFormat=7, Encoding=65001)
                    else:
                        document.SaveAs2(str(output), FileFormat={".pdf": 17, ".docx": 16}[target])
                finally:
                    document.Close(False)
            finally:
                app.Quit()
    finally:
        CoUninitialize()


def _write_pdf_derivative(source, output, target, stop_event, dpi=None):
    import pymupdf

    with pymupdf.open(source) as document:
        if document.needs_pass:
            raise ValueError("PDF 需要密码。请先解锁后再转换。")
        if not document.page_count:
            raise ValueError("PDF 中没有可转换的页面。")
        if target == ".docx":
            from pdf2docx import Converter

            converter = Converter(str(source))
            try:
                converter.convert(str(output), ignore_page_error=False)
            finally:
                converter.close()
        elif target == ".txt":
            found_text = False
            with output.open("w", encoding="utf-8") as stream:
                for index, page in enumerate(document):
                    check_cancelled(stop_event)
                    if index:
                        stream.write("\n\n")
                    text = page.get_text(sort=True)
                    found_text |= bool(text.strip())
                    stream.write(text)
            if not found_text:
                raise ValueError("PDF 没有可提取的文本。扫描件需要先进行 OCR。")
        elif target == ".long.png":
            _write_long_image(document, output, stop_event, dpi or 144)
        else:
            dpi = dpi or 300
            output.mkdir()
            digits = max(2, len(str(document.page_count)))
            for index, page in enumerate(document, 1):
                check_cancelled(stop_event)
                if (page.rect * (dpi / 72)).irect.get_area() > 100_000_000:
                    raise ValueError(f"PDF 页面过大，无法以 {dpi} DPI 导出。")
                pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB)
                pixmap.save(output / f"第{index:0{digits}d}页{target}")


def _write_long_image(document, output, stop_event, dpi=144):
    from PIL import Image
    import pymupdf

    dimensions = [(page.rect * (dpi / 72)).irect for page in document]
    width = max(rect.width for rect in dimensions)
    height = sum(rect.height for rect in dimensions)
    if width * height > 100_000_000:
        raise ValueError("长图超过 1 亿像素。请选择 PNG 或 JPG 分页导出。")
    with Image.new("RGB", (width, height), "white") as image:
        top = 0
        for page in document:
            check_cancelled(stop_event)
            pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB)
            with Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples) as frame:
                image.paste(frame, ((width - frame.width) // 2, top))
                top += frame.height
        image.save(output, dpi=(dpi, dpi))


def _pandoc_convert(source, output, target, temp, stop_event):
    pandoc = find_tool("pandoc")
    if pandoc is None:
        if sys.platform == "win32" and source.suffix.lower() in MARKDOWN and target == ".docx":
            from engines.markdown_engine import markdown_html

            intermediate = temp / "markdown.html"
            intermediate.write_text(
                markdown_html(source.read_text(encoding="utf-8-sig"), source.parent),
                encoding="utf-8",
            )
            _windows_office(intermediate, output, ".pages")
            return
        raise RuntimeError("此转换需要 Pandoc。请安装 Pandoc，或将可执行文件放入程序的 bin 目录。")

    if target == ".md":
        package = temp / "markdown-export"
        package.mkdir()
        result = run_command([
            pandoc, "--from=docx", "--to=gfm", "--wrap=none", "--extract-media=.",
            str(source), "--output", str(package / output.name),
        ], stop_event, cwd=package)
        require_command_success(result, "Pandoc")
        if (package / "media").is_dir():
            package.rename(output)
        else:
            (package / output.name).rename(output)
        return

    # Reading the local source and writing it in two steps lets us reject remote
    # images before the Office writers try to download them.
    result = run_command([
        pandoc, "--sandbox", "--from=markdown+tex_math_single_backslash",
        "--to=json", str(source),
    ], stop_event)
    require_command_success(result, "Pandoc")

    pending = [json.loads(result.stdout)]
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            pending.extend(node)
        elif isinstance(node, dict):
            if node.get("t") == "Image":
                url = urlsplit(node["c"][-1][0])
                if url.netloc or url.scheme not in ("", "file", "data"):
                    raise ValueError("Markdown 中含远程图片。请先保存图片到本地，再转换为 Office 文档。")
            pending.extend(node.values())

    parsed = temp / "markdown.json"
    parsed.write_bytes(result.stdout)
    result = run_command([
        pandoc, "--from=json", f"--to={target[1:]}", "--fail-if-warnings",
        str(parsed), "--output", str(output),
    ], stop_event, cwd=source.parent)
    require_command_success(result, "Pandoc")


def convert_document(
    input_path, output_path, format_enhance=False, stop_event=None, *,
    target_format=None, source_type=None, add_toc=None, page_numbers=None, require_contents=False,
    dpi=None, delimiter=",",
):
    try:
        source, output = Path(input_path).absolute(), Path(output_path).absolute()
        source_ext = source_type or source.suffix.lower()
        target = target_format or (".long.png" if output.name.lower().endswith(".long.png") else output.suffix.lower())
        add_toc = format_enhance if add_toc is None else add_toc
        page_numbers = format_enhance if page_numbers is None else page_numbers
        if target not in target_formats(source_ext):
            raise ValueError(f"不支持 {source_ext} → {target}。")
        if source.resolve() == output.resolve():
            raise ValueError("输出路径与源文件相同。")
        check_cancelled(stop_event)

        with tempfile.TemporaryDirectory(prefix=".mikaroll-doc-", dir=output.parent) as directory:
            temp = Path(directory)
            detail = None
            if source_ext in PRESENTATIONS:
                if target in {*PAGE_IMAGES, ".docx"}:
                    intermediate = temp / "slides.pdf"
                    _office_convert(source, intermediate, ".key", temp, stop_event)
                    _write_pdf_derivative(intermediate, output, target, stop_event, dpi)
                else:
                    _office_convert(source, output, ".key", temp, stop_event)
            elif source_ext in WORD_DOCUMENTS:
                if target == ".md":
                    docx = source
                    if source_ext != ".docx":
                        docx = temp / "word.docx"
                        _office_convert(source, docx, ".pages", temp, stop_event)
                    _pandoc_convert(docx, output, target, temp, stop_event)
                else:
                    _office_convert(source, output, ".pages", temp, stop_event)
            elif source_ext in SPREADSHEETS:
                if source_ext == ".xlsx" and target == ".csv":
                    from engines.table_engine import convert_xlsx_to_csv

                    convert_xlsx_to_csv(source, output, stop_event, delimiter=delimiter)
                else:
                    _office_convert(source, output, ".numbers", temp, stop_event)
            elif source_ext == ".pdf":
                _write_pdf_derivative(source, output, target, stop_event, dpi)
            elif source_ext == ".epub":
                from engines.ebook_engine import convert_epub

                convert_epub(source, output, target, temp, stop_event, page_numbers=page_numbers)
            elif source_ext in HTML:
                from engines.html_engine import convert_html

                detail = convert_html(source, output, target, page_numbers=page_numbers, stop_event=stop_event)
            elif source_ext in MARKDOWN:
                if target in {".docx", ".pptx"}:
                    _pandoc_convert(source, output, target, temp, stop_event)
                else:
                    text = source.read_text(encoding="utf-8-sig")
                    if target == ".txt":
                        output.write_text(text, encoding="utf-8")
                    else:
                        from engines.markdown_engine import markdown_html, render_markdown_pdf

                        if target == ".pdf":
                            render_markdown_pdf(
                                text, source.parent, temp / "markdown.html", output,
                                add_contents=add_toc, require_contents=require_contents,
                                page_numbers=page_numbers, stop_event=stop_event,
                            )
                        else:
                            output.write_text(markdown_html(text, source.parent), encoding="utf-8")

        check_cancelled(stop_event)
        if not output.exists():
            raise RuntimeError("转换引擎没有生成预期的输出。")
        if target == ".pdf":
            import pymupdf

            with pymupdf.open(output) as pdf:
                if not pdf.is_pdf or not pdf.page_count:
                    raise RuntimeError("转换引擎没有生成有效的 PDF。")
        return True, detail
    except Exception as error:
        return False, str(error)
