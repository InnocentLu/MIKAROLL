from utils.helpers import find_tool, require_command_success, run_command


def convert_epub(source, output, target, temp, stop_event, *, page_numbers=False):
    pandoc = find_tool("pandoc")
    if not pandoc:
        raise RuntimeError("EPUB 转换需要 Pandoc。请使用含 Pandoc 的测试版，或安装到系统 PATH。")

    destination = temp / "ebook.html" if target == ".pdf" else output
    options = ["--to=html", "--standalone", "--embed-resources"] if target == ".pdf" else ["--to=plain"]
    result = run_command([
        pandoc, "--sandbox", "--from=epub", *options, "--fail-if-warnings",
        str(source), "--output", str(destination),
    ], stop_event)
    require_command_success(result, "Pandoc")
    if target == ".pdf":
        from engines.markdown_engine import render_document_pdf

        render_document_pdf(destination, output, page_numbers, stop_event)
