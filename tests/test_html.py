from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from engines.converter import convert_file
from engines.detection import detect_format
from engines.pdf_options import PdfOptions


_WORKER = Path(__file__).resolve().parents[1] / "native-macos" / "engine_worker.py"
_DOCUMENT = """<!doctype html>
<html><head><title>隐藏标题</title>
<base href="file:///never-read/"><meta http-equiv="refresh" content="0; url=hidden.html">
<link rel="stylesheet" href="theme.css"><style>@import "https://example.invalid/theme";</style>
</head><body>
<h1 onclick="alert(1)">本地网页</h1><p>中文 &amp; <strong>正文</strong>。</p>
<div hidden><div>隐藏 子树</div>同样隐藏</div><p style="display: none !important">隐藏样式</p>
<script>隐藏脚本</script><template><p>隐藏模板</p></template>
<form action="https://example.invalid/send"><button>隐藏表单</button></form>
<iframe src="../secret.html">隐藏框架</iframe><object data="linked.html">隐藏对象</object>
<img src="https://example.invalid/pixel" srcset="sub/photo.png 2x">
<svg><script>隐藏 SVG</script><text>嵌入矢量</text></svg>
<p><a href="file:///never-read/private.txt">链接文字</a><br>下一行</p>
<p>&lt;img src="not-a-tag.png"&gt;</p>
</body></html>"""


class HTMLTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "out"
        self.output.mkdir()

    def worker(self, **request):
        result = subprocess.run(
            [sys.executable, str(_WORKER)], input=json.dumps(request), text=True,
            encoding="utf-8", capture_output=True, check=True,
        )
        return json.loads(result.stdout)

    def source(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8-sig")
        return path

    def test_worker_scans_both_html_extensions_and_deduplicates(self):
        html = self.source("页面.HTML", _DOCUMENT)
        fragment = self.source("片段.HtM", "<section><b>中文片段</b></section>")
        bad = self.root / "坏.html"
        bad.write_bytes(b"\xff\x00<HTML>")
        plain = self.source("伪装.htm", "Just a piece of ordinary text")
        report = self.worker(operation="scan", paths=list(map(str, [html, fragment, html, bad, plain])))
        self.assertEqual([row["source"] for row in report["rows"]], [".html", ".htm"])
        for row in report["rows"]:
            self.assertEqual(row["target"], ".pdf")
            self.assertIn("静态正文", row["note"])
            self.assertTrue(all(not choice["controls"] for choice in row["formats"]))
            self.assertEqual([choice["id"] for choice in row["formats"]], [".pdf", ".txt"])
            self.assertTrue(row["contentsReason"])
            self.assertEqual(row["pageNumbersReason"], "")
        self.assertEqual(report["warnings"]["duplicates"], 1)
        self.assertEqual(report["warnings"]["unsupported"], 2)
        again = self.worker(operation="scan", paths=[str(fragment)], existing=[report["rows"][1]["id"]])
        self.assertEqual(again["rows"], [])
        self.assertEqual(again["warnings"]["duplicates"], 1)

    def test_recursive_import_utf8_boundary_and_invalid_preset(self):
        folder = self.root / "目录" / "子目录"
        folder.mkdir(parents=True)
        source = folder / "测试.html"
        source.write_bytes(b"<p>" + b"a" * (8192 - 4) + "中文</p>".encode())
        report = self.worker(operation="scan", paths=[str(folder.parent), str(source)])
        self.assertEqual([row["source"] for row in report["rows"]], [".html"])
        self.assertEqual(report["warnings"]["duplicates"], 1)
        reply = self.worker(operation="convert", path=str(source), folder=str(self.output),
                            source=".html", target=".pdf", advanced={"quality": 2})
        self.assertIn("不适用", reply["error"])
        self.assertFalse(list(self.output.iterdir()))

    def test_binary_signature_still_wins(self):
        source = self.root / "图片.html"
        with Image.new("RGB", (8, 8), "green") as image:
            image.save(source, format="PNG")
        self.assertEqual(detect_format(source).extension, ".png")
        row = self.worker(operation="scan", paths=[str(source)])["rows"][0]
        self.assertEqual(row["source"], ".png")
        self.assertNotIn(".pdf", [choice["id"] for choice in row["formats"]])

    def test_pdf_reference_in_fragment_and_real_pdf_disguised_as_htm(self):
        import pymupdf

        source = self.source("说明.htm", "%PDF-1.7\n<p>只是示例</p>")
        self.assertEqual(detect_format(source).extension, ".htm")
        with pymupdf.open() as pdf:
            pdf.new_page()
            source.write_bytes(pdf.tobytes())
        self.assertEqual(detect_format(source).extension, ".pdf")
        rejected = self.worker(operation="convert", path=str(source), folder=str(self.output),
                               source=".htm", target=".txt")
        self.assertIn("格式已变化", rejected["error"])
        self.assertFalse(list(self.output.iterdir()))

    def test_optional_end_tags_do_not_swallow_body_or_reveal_controls(self):
        source = self.source("省略结束标签.htm", """
            <head><title>标题栏</title><h1>正文</h1><p hidden>隐藏<p>第一段
            <form><select><option>甲<option>乙</select></form>
            <p>第二段</p><details open><summary>详情</summary>正文末尾</details>""")
        result = self.worker(operation="convert", path=str(source), folder=str(self.output),
                             source=".htm", target=".txt", advanced={})
        self.assertEqual(Path(result["output"]).read_text(encoding="utf-8"),
                         "正文\n\n第一段\n\n第二段\n\n详情\n\n正文末尾\n")

    @unittest.skipUnless(os.environ.get("PLAYWRIGHT_BROWSERS_PATH"), "requires local Chromium")
    def test_offline_chromium_no_requests_or_navigation_and_readable_pdf(self):
        import pymupdf
        from engines.browser_engine import offline_page

        linked = self.root / "linked.html"
        linked.symlink_to(self.source("private.html", "<p>其他文件</p>"))
        source = self.source("离线.HTM", _DOCUMENT + """
            <script>document.body.textContent='脚本改写'</script>
            <details open><summary>详情</summary>正文末尾</details>""")
        original = source.read_bytes()
        requests = []

        @contextmanager
        def observe():
            with offline_page() as page:
                page.on("request", lambda request: requests.append(request.url))
                yield page
                self.assertEqual(page.url, "about:blank")
                self.assertEqual(len(page.frames), 1)

        with patch("engines.browser_engine.offline_page", observe):
            output = convert_file(source, ".pdf", self.output, pdf_options=PdfOptions(page_numbers=True))
        self.assertEqual(requests, [])
        self.assertEqual(source.read_bytes(), original)
        with pymupdf.open(output) as pdf:
            self.assertEqual(pdf.page_count, 1)
            page = pdf[0]
            text = page.get_text()
            for expected in ("本地网页", "中文", "链接文字", "正文末尾"):
                self.assertIn(expected, text)
            for forbidden in ("其他文件", "隐藏", "脚本改写", "嵌入矢量"):
                self.assertNotIn(forbidden, text)
            self.assertEqual(text.strip().splitlines()[-1], "1")
            self.assertEqual(page.get_links(), [])
            self.assertEqual(page.get_images(), [])

    def test_worker_extracts_visible_chinese_text_and_preserves_source(self):
        source = self.source("文档.html", _DOCUMENT)
        original = source.read_bytes()
        result = self.worker(
            operation="convert", path=str(source), folder=str(self.output),
            source=".html", target=".txt",
        )
        self.assertIn("output", result, result)
        self.assertEqual(Path(result["output"]).read_text(encoding="utf-8"),
                         '本地网页\n\n中文 & 正文。\n\n链接文字\n下一行\n\n<img src="not-a-tag.png">\n')
        self.assertEqual(source.read_bytes(), original)

    def test_pdf_receives_only_static_markup_and_no_source_paths(self):
        source = self.source("文档.htm", _DOCUMENT)
        outside = self.root / "outside.html"
        outside.write_text("<p>禁止加载</p>", encoding="utf-8")
        images = self.root / "sub"
        images.mkdir()
        (images / "escape.svg").symlink_to(outside)
        with source.open("a", encoding="utf-8") as stream:
            stream.write('<img src="sub/escape.svg"><link rel="prefetch" href="../secret.html">')

        page = Mock()
        page.evaluate.return_value = {"text": True, "images": []}
        def write_pdf(path, **options):
            import pymupdf
            with pymupdf.open() as pdf:
                pdf.new_page()
                pdf.save(path)

        page.pdf.side_effect = write_pdf
        with patch("engines.browser_engine.offline_page", return_value=nullcontext(page)):
            convert_file(source, ".pdf", self.output, pdf_options=PdfOptions(page_numbers=True))
        page.goto.assert_not_called()
        page.emulate_media.assert_called_once_with(media="screen")
        self.assertTrue(page.pdf.call_args.kwargs["print_background"])
        guard, intercept = page.route.call_args.args
        self.assertEqual(guard, "**/*")
        route = Mock()
        intercept(route)
        route.abort.assert_called_once()
        markup = page.set_content.call_args.args[0]
        self.assertIn("<h1>本地网页</h1>", markup)
        self.assertIn("&lt;img src=", markup)
        self.assertIn("default-src 'none'", markup)
        for value in ("onclick", "<a ", "<img", "<svg", "<iframe", "<form", "<script", "<link", "<base",
                      "http-equiv=\"refresh\"", "file://", "example.invalid", "secret.html", "escape.svg",
                      "隐藏", "禁止加载"):
            self.assertNotIn(value, markup)
        self.assertTrue(page.pdf.call_args.kwargs["display_header_footer"])
        self.assertIn("pageNumber", page.pdf.call_args.kwargs["footer_template"])

    def test_invalid_html_and_unsupported_contents_publish_nothing(self):
        source = self.source("正文.htm", "<p>中文正文</p>")
        blank = self.source("空白.html", "<script>没有可见正文</script>")
        with self.assertRaisesRegex(ValueError, "未接入可见目录"):
            convert_file(source, ".pdf", self.output, pdf_options=PdfOptions(contents=True))
        with self.assertRaisesRegex(RuntimeError, "没有可转换的静态正文"):
            convert_file(blank, ".txt", self.output)
        source.write_bytes(b"<p>" + b"a" * 8192 + b"\xff</p>")
        with self.assertRaisesRegex(RuntimeError, "UTF-8"):
            convert_file(source, ".txt", self.output)
        self.assertEqual(list(self.output.iterdir()), [])
