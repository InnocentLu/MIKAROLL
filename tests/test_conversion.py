import csv
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image
import pymupdf

from engines.converter import convert_file, convert_pdf_pages
from engines.detection import detect_format
from engines.formats import target_formats
from engines.doc_engine import _mac_word_pdf, _run_native_export
from engines.markdown_engine import embed_local_images, inspect_markdown, markdown_html
from engines.markdown_engine import render_document_pdf
from engines.markdown_pdf_contents import print_numbered_contents, read_contents_pages
from engines.pdf_options import PdfOptions, pdf_capabilities
from main import UniversalConverterApp
from ui.messages import failure_message
from ui.mascot import _breath_step, _reaction_pulse
from ui.row_actions import _hover_contains, _popup_position
from ui.workbench import FileRow
from utils.helpers import ConversionCancelled


def write_cached_workbook(path, *, multiple=False):
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "公式与中文"
    sheet.append(["示例", "=8+4", "=2-2", "=TRUE=FALSE", "=SUM(1,2)"])
    if multiple:
        workbook.create_sheet("备注").append(["保留,逗号", "保留\n换行"])
    with TemporaryDirectory() as directory:
        raw = Path(directory) / "no-cache.xlsx"
        workbook.save(raw)
        workbook.close()
        with ZipFile(raw) as source, ZipFile(path, "w") as output:
            for member in source.infolist():
                data = source.read(member)
                if member.filename == "xl/worksheets/sheet1.xml":
                    namespace = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                    xml = ET.fromstring(data)
                    for position, kind, value in (("B1", "n", "12"), ("C1", "n", "0"), ("D1", "b", "0")):
                        cell = xml.find(f".//s:c[@r='{position}']", namespace)
                        cell.set("t", kind)
                        cell.find("s:v", namespace).text = value
                    data = ET.tostring(xml)
                output.writestr(member, data)


class ConversionTests(unittest.TestCase):
    def test_row_failure_summarizes_renderer_and_keeps_paths_out_of_the_hint(self):
        self.assertIn("本地图片路径", failure_message("无法加载文档图片：file:///Users/example/photo.png。"))
        self.assertIn("PDF 渲染引擎", failure_message("BrowserType.launch: Executable doesn't exist at /tmp/browser"))
        self.assertNotIn("/Users/example", failure_message("Unknown error at /Users/example/input.md"))

    def test_shared_pdf_footer_prints_the_current_page_only(self):
        from contextlib import nullcontext

        page = Mock()
        page.evaluate.return_value = []
        with patch("engines.browser_engine.offline_page", return_value=nullcontext(page)):
            render_document_pdf(self.root / "draft.html", self.output / "test.pdf", True, None)
        footer = page.pdf.call_args.kwargs["footer_template"]
        self.assertIn('class="pageNumber"', footer)
        self.assertIn("text-align:center", footer)
        self.assertNotIn("totalPages", footer)

    def test_row_popover_flips_and_keeps_the_hover_gap_in_both_directions(self):
        root = (20, 20, 740, 530)
        for anchor, above in (((380, 140, 410, 165), False), ((380, 468, 410, 494), True)):
            with self.subTest(anchor=anchor):
                x, y = _popup_position(anchor, root, 286, 180)
                self.assertEqual(y < anchor[1], above)
                self.assertGreaterEqual(x, root[0] + 8)
                self.assertLessEqual(x + 286, root[2] - 8)
                popup = (x, y, x + 286, y + 180)
                middle = (anchor[0] + 3, anchor[1] - 3 if above else anchor[3] + 3)
                self.assertTrue(_hover_contains(anchor, popup, middle))
                self.assertFalse(_hover_contains(anchor, popup, (root[0], root[1])))

    def test_v3_artwork_retains_transparent_margins_and_separate_foreground(self):
        assets = Path(__file__).parents[1] / "image/mascot-v3"
        for name in ("character", "halo", "stars", "words"):
            with Image.open(assets / f"{name}.png") as layer:
                alpha = layer.getchannel("A")
                left, top, right, bottom = alpha.getbbox()
                self.assertGreater(min(left, top, layer.width - right, layer.height - bottom), 0)
                self.assertEqual(layer.size, (1173, 1173))
        with Image.open(assets / "character.png") as layer:
            self.assertEqual(layer.getpixel((515 + 72, 391 + 72))[3], 255)

    def test_receive_and_breath_curves_return_to_the_neutral_pose(self):
        self.assertEqual((_breath_step(0), _breath_step(.45), _breath_step(.9)), (0, 16, 0))
        self.assertEqual(_breath_step(1.35), 16)
        self.assertEqual(_reaction_pulse(.09, .09, .73), 0)
        self.assertAlmostEqual(_reaction_pulse(.41, .09, .73), 1)
        self.assertEqual(_reaction_pulse(.73, .09, .73), 0)

    def test_drop_feedback_requires_a_newly_queued_item(self):
        mascot = Mock()
        app = SimpleNamespace(
            activity=SimpleNamespace(mascot=mascot), import_panel=Mock(), is_running=False,
            root=SimpleNamespace(tk=SimpleNamespace(splitlist=lambda value: value)),
            handle_input_files=Mock(side_effect=[(), ("new",)]),
        )
        event = SimpleNamespace(data=("one.png", "two.png"), x_root=120, y_root=200)
        self.assertEqual(UniversalConverterApp.on_drop(app, event), "refuse_drop")
        mascot.show_file_drop.assert_not_called()
        self.assertEqual(UniversalConverterApp.on_drop(app, event), "copy")
        mascot.show_file_drop.assert_called_once_with((120, 200))
        app.is_running = True
        self.assertEqual(UniversalConverterApp.on_drop(app, event), "refuse_drop")
        self.assertEqual(app.handle_input_files.call_count, 2)

    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.output = self.root / "输出"
        self.output.mkdir()

    def test_image_names_and_palette_transparency(self):
        source = self.root / "照片@原图.PNG"
        with Image.new("P", (16, 12)) as image:
            image.putpalette([255, 0, 0] + [0, 0, 0] * 255)
            image.save(source, transparency=0)
        result = convert_file(source, ".jpg", self.output)
        self.assertEqual(result.name, "照片@原图.jpg")
        with Image.open(result) as image:
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(convert_file(source, ".jpg", self.output).name, "照片@原图_1.jpg")

    def test_animated_gif_to_png_preserves_frames(self):
        source = self.root / "动画.gif"
        with Image.new("RGB", (16, 16), "red") as first, Image.new("RGB", (16, 16), "blue") as second:
            first.save(source, save_all=True, append_images=[second], duration=[120, 300])
        with Image.open(convert_file(source, ".png", self.output)) as result:
            self.assertEqual(result.n_frames, 2)
            result.seek(1)
            self.assertEqual(result.getpixel((0, 0)), (0, 0, 255, 255))
            self.assertEqual(result.info["duration"], 300)

    def test_pdf_image_outputs_are_isolated_and_do_not_collide(self):
        source = self.root / '演示 "标题".pdf'
        with pymupdf.open() as pdf:
            pdf.new_page(width=80, height=50)
            pdf.new_page(width=60, height=60)
            pdf.save(source)
        pages = convert_file(source, ".png", self.output, custom_name="example.long")
        self.assertTrue(pages.is_dir())
        self.assertEqual(sorted(page.name for page in pages.iterdir()), ["第01页.png", "第02页.png"])
        self.assertNotEqual(pages, convert_file(source, ".png", self.output, custom_name="example.long"))
        with Image.open(convert_file(source, ".long.png", self.output)) as long_image:
            self.assertEqual(long_image.size, (160, 220))

    def test_unsupported_failed_and_cancelled_jobs_leave_no_outputs(self):
        source = self.root / "损坏.pdf"
        source.write_text("not a PDF", encoding="utf-8")
        with self.assertRaises(ValueError):
            convert_file(source, ".ogg", self.output)
        with self.assertRaises(RuntimeError):
            convert_file(source, ".png", self.output)
        stop = Event()
        stop.set()
        with self.assertRaises(ConversionCancelled):
            convert_file(source, ".png", self.output, stop_event=stop)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_engine_success_requires_an_output(self):
        source = self.root / "source.key"
        source.touch()
        with patch("engines.converter.target_formats", return_value=(".pdf",)):
            with patch("engines.doc_engine.convert_document", return_value=(True, None)) as engine:
                with self.assertRaisesRegex(RuntimeError, "没有生成"):
                    convert_file(source, ".pdf", self.output)
                engine.assert_called_once()
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertIn(".pdf", target_formats(".key", platform="darwin"))
        self.assertEqual(target_formats(".key", platform="win32"), ())

    def test_markdown_contents_keep_one_marker_and_distinct_headings(self):
        text = "[TOC]\n\n# 中文\n\n## 同名\n\n##\n\n### 子标题\n\n## 同名\n\n[TOC]\n"
        html = markdown_html(text, self.root, add_contents=True)
        self.assertEqual(html.count('<nav aria-label="目录"'), 1)
        self.assertIn('href="#同名"', html)
        self.assertIn('href="#同名_1"', html)
        self.assertIn('href="#子标题"', html)
        self.assertNotIn('href="#_1"', html)
        self.assertNotIn("[TOC]", html)
        self.assertNotIn('<nav aria-label="目录"', markdown_html("[TOC]\n\n#\n", self.root, add_contents=True))

    def test_missing_formula_dependency_shows_recovery_and_never_publishes_pdf(self):
        source = self.root / "公式.md"
        source.write_text("中文行内公式 $x^2$。", encoding="utf-8")
        with patch.dict(sys.modules, {"latex2mathml.converter": None}):
            self.assertIn("无公式", markdown_html("无公式的正文。", self.root))
            with self.assertRaisesRegex(RuntimeError, "latex2mathml.*启动 MikaRoll 源码验收") as error:
                convert_file(source, ".pdf", self.output)
        self.assertIn("请用源码启动脚本", failure_message(str(error.exception)))
        self.assertEqual(list(self.output.iterdir()), [])

    def test_markdown_renders_inline_and_display_mathml(self):
        output = markdown_html(r"行内 $x^2$。" "\n\n" r"$$\frac{17}{23}$$", self.root)
        self.assertIn('display="inline"', output)
        self.assertIn('display="block"', output)
        self.assertIn("<msup>", output)
        self.assertIn("<mfrac>", output)
        self.assertIn("行内", output)

    def test_contents_inspection_matches_rendering_for_setext_and_repeated_titles(self):
        source = self.root / "标题样例.md"
        text = "主标题\n======\n\n[TOC]\n\n## 同名\n\n## &nbsp;\n\n## 同名\n\n```md\n# 伪标题\n```\n"
        source.write_text(text, encoding="utf-8")
        structure = inspect_markdown(source)
        self.assertTrue(structure.has_headings and structure.has_toc_marker)
        result = markdown_html(text, self.root)
        self.assertEqual(result.count('<nav aria-label="目录"'), 1)
        self.assertIn('href="#主标题"', result)
        self.assertIn('href="#同名_1"', result)
        self.assertNotIn('href="#伪标题"', result)
        self.assertNotIn('href="#_1"', result)
        self.assertIn("[TOC]", pdf_capabilities(".md", ".pdf", structure).contents_reason)

    def test_print_contents_uses_flat_rows_unique_anchors_and_keeps_body_links(self):
        text = (
            "目录之前\n\n[TOC]\n\n# 章节\n\n## 重复\n\n### 三级\n\n"
            "#### 四级\n\n##### 五级\n\n###### 六级\n\n## 重复\n\n"
            "[正文链接](#重复)\n\n[TOC]"
        )
        html = markdown_html(text, self.root, print_contents_id="test-toc")
        self.assertEqual(html.count('class="toc toc-print"'), 1)
        self.assertLess(html.index("目录之前"), html.index('class="toc toc-print"'))
        self.assertEqual(html.count('class="toc-page">0</span>'), 7)
        self.assertEqual(html.count('class="toc-depth-3"'), 3)
        self.assertIn('<a href="#重复">正文链接</a>', html)
        for number in range(1, 8):
            self.assertEqual(html.count(f'href="#test-toc-{number}"'), 1)
            self.assertEqual(html.count(f'id="test-toc-{number}"'), 1)
        self.assertNotIn('class="toc toc-print"', markdown_html(text, self.root))
        no_headings = markdown_html("[TOC]\n\n```md\n# 假标题\n```", self.root, print_contents_id="test-toc")
        self.assertNotIn('class="toc toc-print"', no_headings)

    def test_print_contents_reprints_when_a_destination_moves(self):
        page = Mock()
        rows = page.locator.return_value
        rows.evaluate_all.side_effect = [["heading"], None, None]
        page.pdf.side_effect = [b"first", b"moved", b"verified"]
        output = self.output / "移动目录.pdf"
        with patch("engines.markdown_pdf_contents.read_contents_pages", side_effect=[
            {"heading": (9, None)}, {"heading": (10, 9)}, {"heading": (10, 10)},
        ]):
            print_numbered_contents(page, output, None, "test-toc", {"format": "A4"})
        self.assertEqual(output.read_bytes(), b"verified")
        self.assertEqual([call.args[1] for call in rows.evaluate_all.call_args_list[1:]], [[9], [10]])

    def test_print_contents_fails_without_reliable_pages_and_publishes_nothing(self):
        with pymupdf.open() as pdf:
            pdf.new_page()
            with self.assertRaisesRegex(ValueError, "无法确认目录第 1 项"):
                read_contents_pages(pdf.tobytes(), ("missing",))
        page = Mock()
        page.locator.return_value.evaluate_all.side_effect = [["heading"], None]
        page.pdf.side_effect = [b"first", b"incorrect"]
        output = self.output / "目录.pdf"
        with patch("engines.markdown_pdf_contents.read_contents_pages", side_effect=[
            {"heading": (2, None)}, {"heading": (2, 3)},
        ]):
            with self.assertRaisesRegex(ValueError, "目录页码未能"):
                print_numbered_contents(page, output, None, "test-toc", {"format": "A4"})
        self.assertFalse(output.exists())

    def test_changed_markdown_invalidates_cached_heading_inspection(self):
        source = self.root / "有变动.md"
        source.write_text("能识别的标题\n-----\n", encoding="utf-8")
        self.assertTrue(inspect_markdown(source).has_headings)
        source.write_text("普通正文\n\n```md\n# 围栏中\n```\n\n## &nbsp;\n", encoding="utf-8")
        structure = inspect_markdown(source)
        self.assertFalse(structure.has_headings)
        self.assertIn("没有可生成目录", pdf_capabilities(".md", ".pdf", structure).contents_reason)
        with self.assertRaisesRegex(ValueError, "没有可生成目录"):
            convert_file(source, ".pdf", self.output, pdf_options=PdfOptions(contents=True))
        self.assertEqual(list(self.output.iterdir()), [])

    def test_pdf_options_follow_the_rendering_path(self):
        for source, target in ((".md", ".html"), (".pdf", ".png"), (".docx", ".pdf")):
            with self.subTest(source=source, target=target):
                caps = pdf_capabilities(source, target)
                self.assertTrue(caps.contents_reason and caps.page_numbers_reason)
        self.assertEqual(pdf_capabilities(".epub", ".pdf").page_numbers_reason, "")
        self.assertIn("EPUB", pdf_capabilities(".epub", ".pdf").contents_reason)
        source = self.root / "文字.md"
        source.write_text("# 标题", encoding="utf-8")
        with patch("engines.doc_engine.convert_document", return_value=(False, "test")) as engine:
            with self.assertRaisesRegex(RuntimeError, "test"):
                convert_file(source, ".html", self.output)
            self.assertNotIn("add_toc", engine.call_args.kwargs)
            self.assertNotIn("page_numbers", engine.call_args.kwargs)

    def test_native_missing_install_and_automation_denial_are_actionable(self):
        with patch("engines.doc_engine._mac_app_id", return_value=""):
            with self.assertRaisesRegex(RuntimeError, "未找到 Microsoft Word"):
                _mac_word_pdf(self.root / "test.doc", self.output / "test.pdf", self.root)
        denied = subprocess.CompletedProcess([], 1, "", "Not authorized to send Apple events. (-1743)")
        with patch("engines.doc_engine.subprocess.run", return_value=denied):
            with self.assertRaisesRegex(RuntimeError, "隐私与安全性 → 自动化"):
                _run_native_export("Microsoft Word", "test", timeout=15)

    def test_signature_overrides_incorrect_or_missing_extension(self):
        source = self.root / "invalid.docx"
        with Image.new("RGB", (18, 10), "blue") as image:
            image.save(source, "PNG")
        actual = detect_format(source)
        self.assertEqual(actual.extension, ".png")
        self.assertIn("DOCX", actual.note)
        with Image.open(convert_file(source, ".jpg", self.output)) as result:
            self.assertEqual(result.format, "JPEG")
        with self.assertRaises(ValueError):
            convert_file(source, ".pdf", self.output)
        moved = source.rename(self.root / "without-extension")
        self.assertEqual(detect_format(moved).extension, ".png")

    def test_markdown_pdf_header_examples_remain_markdown(self):
        source = self.root / "PDF 格式说明.md"
        for text in ("开头是 %PDF-1.7\n", "%PDF-1.7\n\n这是文本。", "# 示例\n\n```\n%PDF-1.7\n1 0 obj\n```\n"):
            with self.subTest(text=text):
                source.write_text(text, encoding="utf-8")
                self.assertEqual(detect_format(source).extension, ".md")
                self.assertIn("%PDF-1.7", convert_file(source, ".txt", self.output).read_text(encoding="utf-8"))

    def test_real_pdf_mislabeled_as_markdown_checks_trailer_past_initial_read(self):
        source = self.root / "扫描件.md"
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 40), "PDF CONTENT")
            with Image.new("RGB", (90, 90), "red") as picture:
                pixmap = pymupdf.Pixmap(pymupdf.csRGB, 90, 90, picture.tobytes(), False)
                page.insert_image(pymupdf.Rect(40, 60, 130, 150), pixmap=pixmap)
            pdf.save(source)
        self.assertGreater(source.stat().st_size, 8192)
        self.assertEqual(detect_format(source).extension, ".pdf")
        self.assertIn("PDF CONTENT", convert_file(source, ".txt", self.output).read_text(encoding="utf-8"))

    def test_xlsx_single_sheet_uses_cached_values_and_literal_uncached_formula(self):
        source = self.root / "报价 名单.xlsx"
        write_cached_workbook(source)
        with patch("engines.doc_engine._office_convert", side_effect=AssertionError("Unexpected Office dependency")):
            result = convert_file(source, ".csv", self.output)
        self.assertEqual(result.name, "报价 名单.csv")
        self.assertTrue(result.read_bytes().startswith(b"\xef\xbb\xbf"))
        with result.open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.reader(stream)), [["示例", "12", "0", "False", "'=SUM(1,2)"]])

    def test_xlsx_multiple_sheets_preserve_names_and_csv_escaping(self):
        source = self.root / "多页.xlsx"
        write_cached_workbook(source, multiple=True)
        result = convert_file(source, ".csv", self.output)
        self.assertEqual(result.name, "多页_CSV")
        self.assertEqual(sorted(path.name for path in result.iterdir()), ["01_公式与中文.csv", "02_备注.csv"])
        with (result / "02_备注.csv").open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.reader(stream)), [["保留,逗号", "保留\n换行"]])

    def test_xlsx_ignores_chart_only_tabs_and_supports_empty_sheet(self):
        from openpyxl import Workbook
        from openpyxl.chart import BarChart

        source = self.root / "图表.xlsx"
        workbook = Workbook()
        workbook.create_chartsheet("图表").add_chart(BarChart())
        workbook.save(source)
        workbook.close()
        result = convert_file(source, ".csv", self.output)
        self.assertEqual(result.read_bytes(), b"\xef\xbb\xbf")

    def test_markdown_restores_raw_html_local_image(self):
        image = self.root / "测试 图片.png"
        Image.new("RGB", (8, 8)).save(image)
        text = f'<img src="{image.as_uri()}" alt="本地图片" width="54"/>'
        output = markdown_html(text, self.root)
        self.assertIn('src="data:image/png;base64,', output)
        self.assertIn('width="54"', output)

    def test_embedded_images_preserve_adjacent_text_with_crlf_and_unicode_separators(self):
        for name in ("a.png", "b.png"):
            with Image.new("RGB", (8, 8)) as image:
                image.save(self.root / name)
        text = '上文\u2028未换行\r\n<span>图前<img src="a.png">图后</span>\r\n<div>第二张<img\r\n src="b.png">结束</div>'
        output = embed_local_images(text, self.root)
        self.assertEqual(output.count('src="data:image/png;base64,'), 2)
        self.assertIn('上文\u2028未换行\r\n<span>图前<img ', output)
        self.assertIn('>图后</span>\r\n<div>第二张<img ', output)
        self.assertTrue(output.endswith(">结束</div>"))

    def test_batch_output_location_uses_only_a_single_result_or_a_shared_parent(self):
        app = SimpleNamespace(tool_output=None, tasks={})
        first = self.output / "test.pdf"
        second = self.output / "test_CSV"
        other = self.root / "另一个目录" / "test.jpg"
        locate = UniversalConverterApp._output_location
        self.assertIsNone(locate(app))
        app.tasks["first"] = SimpleNamespace(result=first)
        self.assertEqual(locate(app), first)
        app.tasks["second"] = SimpleNamespace(result=second)
        self.assertEqual(locate(app), self.output)
        app.tasks["third"] = SimpleNamespace(result=other)
        self.assertIsNone(locate(app))
        app.tool_output = other
        self.assertEqual(locate(app), other)

    def test_macos_output_reveals_files_and_opens_directories(self):
        app = SimpleNamespace()
        pdf = self.output / "test.pdf"
        pdf.touch()
        with patch("main.sys.platform", "darwin"), patch("main.subprocess.Popen") as launch:
            UniversalConverterApp._open_path(app, pdf, reveal=True)
            launch.assert_called_once_with(["open", "-R", str(pdf)])
            launch.reset_mock()
            UniversalConverterApp._open_path(app, self.output, reveal=True)
            launch.assert_called_once_with(["open", str(self.output)])

    def test_narrow_filename_shortens_the_stem_and_keeps_suffix(self):
        name = Path("报告年报长文件名称.末尾标记.xlsx")
        style = SimpleNamespace(measure=len)
        clipped = FileRow._shorten_filename(name, 11, style)
        self.assertTrue(clipped.endswith(".xlsx"))
        self.assertIn("…", clipped)
        self.assertLessEqual(len(clipped), 11)

    def test_pdf_tools_keep_order_and_do_not_publish_invalid_range(self):
        paths = [self.root / f"{index}.pdf" for index in range(2)]
        for index, path in enumerate(paths):
            with pymupdf.open() as doc:
                for page in range(2):
                    doc.new_page().insert_text((40, 40), f"{index}-{page}")
                doc.save(path)
        with pymupdf.open(convert_pdf_pages(paths, self.output)) as pdf:
            self.assertEqual([page.get_text().strip() for page in pdf], ["0-0", "0-1", "1-0", "1-1"])
        with pymupdf.open(convert_pdf_pages([paths[0]], self.output, selection="2,1")) as pdf:
            self.assertEqual([page.get_text().strip() for page in pdf], ["0-1", "0-0"])
        with self.assertRaises(ValueError):
            convert_pdf_pages([paths[0]], self.output, selection="3")
        self.assertEqual(len(list(self.output.iterdir())), 2)


if __name__ == "__main__":
    unittest.main()
