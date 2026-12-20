import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pymupdf
from PIL import Image

from engines.browser_engine import offline_page
from engines.converter import convert_file
from engines.html_pdf import PrintAssets, _print_markup


_WORKER = Path(__file__).resolve().parents[1] / "native-macos" / "engine_worker.py"
_CHROMIUM = unittest.skipUnless(os.environ.get("PLAYWRIGHT_BROWSERS_PATH"), "requires local Chromium")


class PrintHTMLTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.web = self.root / "网页"
        self.assets = self.web / "页面_files"
        self.assets.mkdir(parents=True)
        self.photo = self.assets / "标记.png"
        with Image.new("RGB", (24, 24), "#f97316") as image:
            image.save(self.photo)

    def test_resource_scope_and_type_checks(self):
        outside = self.root / "private.png"
        outside.write_bytes(self.photo.read_bytes())
        (self.web / "file.png").symlink_to(outside)
        (self.web / "directory").symlink_to(self.root, target_is_directory=True)
        (self.web / "fake.png").write_bytes(b"<svg></svg>")
        (self.web / "redirect.css").symlink_to(self.root / "private.css")
        (self.root / "private.css").write_text("body{color:red}")
        assets = PrintAssets(self.web)
        for url in ("../private.png", "%2e%2e/private.png", "..%2fprivate.png", "file.png",
                    "directory/private.png", str(outside), outside.as_uri(), "fake.png",
                    "/private.png", "//example.invalid/a.png", "http://127.0.0.1/a.png",
                    "data:image/svg+xml;base64,PHN2Zy8+", "data:image/png;base64,PHN2Zy8+"):
            with self.subTest(url=url):
                self.assertEqual(assets.register(url, Path()), "")
        self.assertFalse(assets.register("redirect.css", Path(), css=True))
        self.assertFalse(assets.entries)

    def test_css_imports_and_backgrounds_are_scoped_to_each_stylesheet(self):
        (self.assets / "base.css").write_text(
            '@import "theme.css"; .icon { background: url("标记.png?v=1") }')
        (self.assets / "theme.css").write_text(
            '@import "base.css"; .x { background-image: url("../../outside.png") }')
        assets = PrintAssets(self.web)
        html, _ = _print_markup('<link rel="stylesheet" href="页面_files/base.css">', assets)
        self.assertIn("https://mikaroll.invalid/", html)
        self.assertEqual(sorted(e[0] for e in assets.entries.values()), ["image", "stylesheet", "stylesheet"])
        for _, _, data in assets.entries.values():
            self.assertNotIn(b"outside.png", data)
        self.assertTrue(assets.warnings)

    @_CHROMIUM
    def test_screen_layout_colors_lines_columns_buttons_and_images(self):
        css = """
            body { margin:0 }
            .banner { background:#1769ca; height:100px; color:white }
            .line::before { content:""; display:block; background:#24b899; height:8px; width:75% }
            .grid { display:grid; grid-template-columns:repeat(3,1fr) }
            @media print { .banner { display:none } }
        """
        style = self.assets / "样式.css"
        style.write_text(css, encoding="utf-8")
        for embedded in (False, True):
            with self.subTest(embedded=embedded):
                if embedded:
                    header = f"<style>{css}</style>"
                    photo = "data:image/png;base64," + base64.b64encode(self.photo.read_bytes()).decode()
                else:
                    header = '<link rel="stylesheet" href="页面_files/样式.css">'
                    photo = "页面_files/标记.png"
                source = self.web / ("页面.HTM" if embedded else "页面.html")
                source.write_text(f"""<!doctype html>{header}
                    <header class="banner"><img src="{photo}">蓝色横栏</header>
                    <div class="line"></div><form class="grid">
                    <label>甲列</label><label>乙列</label><label>丙列</label></form>
                    <button style="background:#7052ba;padding:18px">查看详情</button>""", encoding="utf-8-sig")
                originals = {f: f.read_bytes() for f in (source, self.photo, style)}
                notes = []
                output = convert_file(source, ".pdf", self.root, on_notice=notes.append)
                self.assertFalse(notes)
                self.assertTrue(all(f.read_bytes() == original for f, original in originals.items()))
                with pymupdf.open(output) as doc:
                    page = doc[0]
                    self.assertEqual(len(page.get_images()), 1)
                    self.assertIn("查看详情", page.get_text())
                    a, b, c = [page.search_for(t)[0] for t in ("甲列", "乙列", "丙列")]
                    self.assertGreater(min(b.x0 - a.x0, c.x0 - b.x0), 100)
                    self.assertLess(max(a.y0, b.y0, c.y0) - min(a.y0, b.y0, c.y0), 2)
                    pixels = page.get_pixmap(matrix=pymupdf.Matrix(2, 2))
                    counts = pixels.color_count(colors=True)
                    for rgb, minimum in [((23, 105, 202), 40000), ((36, 184, 153), 1500),
                                         ((249, 115, 22), 200), ((112, 82, 186), 500)]:
                        area = sum(n for color, n in counts.items()
                                   if all(abs(a - b) <= 2 for a, b in zip(color, rgb)))
                        self.assertGreater(area, minimum, rgb)

    @_CHROMIUM
    def test_local_imported_css_background_relative_to_css_file(self):
        (self.assets / "entry.css").write_text('@import "icons.css";')
        (self.assets / "icons.css").write_text(
            '.icon { width:80px; height:80px; background:url("标记.png") center/cover }')
        source = self.web / "图标.html"
        source.write_text('<link rel="stylesheet" href="页面_files/entry.css"><div class="icon"></div><p>图标</p>')
        notes = []
        result = convert_file(source, ".pdf", self.root, on_notice=notes.append)
        self.assertFalse(notes)
        with pymupdf.open(result) as doc:
            counts = doc[0].get_pixmap().color_count(colors=True)
            self.assertGreater(counts.get(bytes((249, 115, 22)), 0), 700)

    @_CHROMIUM
    def test_no_remote_or_file_requests_and_no_navigation(self):
        source = self.web / "隔离.html"
        source.write_text('''<meta http-equiv="refresh" content="0;url=https://example.invalid">
            <base href="file:///"><style>@import "https://example.invalid/remote.css";
            .a{background:url(//example.invalid/image.png)}</style>
            <script>document.body.textContent='脚本改写'</script>
            <div class="a" onclick="alert(1)">中文</div>
            <iframe src="file:///private.html"></iframe>
            <img src="http://127.0.0.1/photo.png"><img src="页面_files/标记.png">''')
        requests = []

        @contextmanager
        def inspect():
            with offline_page() as page:
                page.on("request", lambda request: requests.append(request.url))
                yield page
                self.assertEqual(page.url, "about:blank")
                self.assertEqual(len(page.frames), 1)

        notes = []
        with patch("engines.browser_engine.offline_page", inspect):
            result = convert_file(source, ".pdf", self.root, on_notice=notes.append)
        self.assertEqual(len(requests), 1)
        self.assertRegex(requests[0], r"^https://mikaroll\.invalid/[0-9a-f]{32}$")
        self.assertIn("样式", notes[0])
        self.assertIn("图片", notes[0])
        with pymupdf.open(result) as doc:
            self.assertEqual(doc[0].get_text().strip(), "中文")

    @_CHROMIUM
    def test_worker_warns_about_missing_assets_and_rejects_empty_dynamic_page(self):
        source = self.web / "静态.html"
        source.write_text('<link href="missing.css" rel="stylesheet"><p>内容</p><img src="missing.jpg">')
        request = dict(operation="convert", path=str(source), folder=str(self.root), source=".html", target=".pdf")
        result = subprocess.run([sys.executable, str(_WORKER)], input=json.dumps(request),
                                text=True, capture_output=True, check=True)
        reply = json.loads(result.stdout)
        self.assertIn("样式未加载", reply["detail"])
        self.assertIn("图片", reply["detail"])
        self.assertTrue(Path(reply["output"]).is_file())
        dynamic = self.web / "动态.html"
        dynamic.write_text("<script>document.write('dynamic')</script>")
        with self.assertRaisesRegex(RuntimeError, "没有可打印的静态内容"):
            convert_file(dynamic, ".pdf", self.root)
        self.assertFalse((self.root / "动态.pdf").exists())
