from contextlib import contextmanager
import json
from pathlib import Path
import sys


def document_print_options(page_numbers):
    margin = {"top": "2cm", "bottom": "2.5cm", "left": "1.5cm", "right": "1.5cm"}
    options = dict(format="A4", print_background=True, margin=margin)
    if page_numbers:
        options.update(
            display_header_footer=True,
            header_template="<span></span>",
            footer_template='<div style="width:100%;text-align:center;font-size:11px">'
                            '<span class="pageNumber"></span></div>',
        )
    return options


def _bundled_shell(playwright_package):
    if not getattr(sys, "frozen", False):
        return None
    registry = playwright_package / "driver" / "package" / "browsers.json"
    revision = next(
        item["revision"] for item in json.loads(registry.read_text(encoding="utf-8"))["browsers"]
        if item["name"] == "chromium-headless-shell"
    )
    base = Path(sys._MEIPASS)
    for root in (base, base.parent / "Resources", base.parent / "Frameworks"):
        folder = root / "ms-playwright" / f"chromium_headless_shell-{revision}"
        for executable in folder.glob("chrome-headless-shell-*/chrome-headless-shell*"):
            if executable.name in {"chrome-headless-shell", "chrome-headless-shell.exe"} and executable.is_file():
                return str(executable)
    return None


@contextmanager
def offline_page():
    import playwright
    from playwright.sync_api import Error, sync_playwright

    path = _bundled_shell(Path(playwright.__file__).parent)
    launch = {"executable_path": path} if path else {}
    with sync_playwright() as session:
        try:
            browser = session.chromium.launch(headless=True, **launch)
        except Error as error:
            if "Executable doesn't exist" in str(error):
                if getattr(sys, "frozen", False):
                    raise RuntimeError("应用包缺少匹配的 Chromium 渲染内核，请使用已内置内核的测试版。") from error
                raise RuntimeError("找不到 Chromium 渲染内核。源码环境可运行 playwright install chromium。") from error
            raise
        try:
            context = browser.new_context(java_script_enabled=False, service_workers="block", offline=True)
            yield context.new_page()
        finally:
            browser.close()
