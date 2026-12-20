from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from PIL import Image
from openpyxl import Workbook

from engines.converter import convert_file
from engines.settings import ImageSettings, VideoSettings
from engines.strategies import ConversionContext
from utils.helpers import ConversionCancelled


class GrayscalePNGToJPEG:
    """An in-process strategy used to demonstrate replacing the default."""

    def supports(self, source_type: str, target: str) -> bool:
        return (source_type, target) == (".png", ".jpg")

    def convert(self, context: ConversionContext) -> tuple[bool, str | None]:
        with Image.open(context.source) as source, source.convert("L") as gray:
            gray.save(context.staged, format="JPEG")
        return True, None


class StrategyTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "output"
        self.output.mkdir()
        self.png = self.root / "颜色.png"
        with Image.new("RGB", (32, 16), (220, 40, 20)) as image:
            image.save(self.png)

    def test_gif_routes_by_detected_format_and_target(self):
        gif = self.root / "动图.unknown"
        with Image.new("RGB", (16, 16), "red") as image:
            image.save(gif, format="GIF")
        with Image.open(convert_file(gif, ".png", self.output)) as output:
            self.assertEqual(output.format, "PNG")

        # Match an MP4 header so we can test dispatch without invoking FFmpeg.
        mp4 = self.root / "视频.unknown"
        mp4.write_bytes(b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00")
        settings = VideoSettings(max_width=320, gif_fps=8)

        def save_marker(source, staged, stop, *, source_type, settings):
            staged.write_bytes(b"fake engine output")
            return True, None

        with patch("engines.audio_engine.convert_audio_video", side_effect=save_marker) as media:
            for source, detected, target in [(gif, ".gif", ".mp4"), (mp4, ".mp4", ".gif")]:
                with self.subTest(detected=detected, target=target):
                    result = convert_file(source, target, self.output, video_settings=settings)
                    self.assertEqual(result.read_bytes(), b"fake engine output")
                    arguments, options = media.call_args
                    self.assertEqual(arguments[0], source)
                    self.assertEqual(arguments[1].suffix, target)
                    self.assertEqual(options, {"source_type": detected, "settings": settings})
            self.assertEqual(media.call_count, 2)

    def test_table_route_for_csv_and_json(self):
        csv = self.root / "输入.csv"
        csv.write_text("名称;数量\n甲;2\n", encoding="utf-8")
        with patch("engines.doc_engine.convert_document") as document:
            json = convert_file(csv, ".json", self.output, advanced={"delimiter": 1})
            restored = convert_file(json, ".csv", self.output, advanced={"delimiter": 2})
        document.assert_not_called()
        self.assertEqual(restored.read_text(encoding="utf-8-sig"), "名称\t数量\n甲\t2\n")

    def test_xlsx_uses_document_route_and_copies_to_correct_suffix(self):
        source = self.root / "表格.xlsx"
        workbook = Workbook()
        workbook.active.append(["月份", "一月"])
        workbook.save(source)
        workbook.close()
        wrong_suffix = source.rename(source.with_suffix(".csv"))
        original = wrong_suffix.read_bytes()
        from engines.doc_engine import convert_document

        with patch("engines.doc_engine.convert_document", wraps=convert_document) as document:
            result = convert_file(wrong_suffix, ".csv", self.output)
        document.assert_called_once()
        engine_input = document.call_args.args[0]
        self.assertEqual(engine_input.suffix, ".xlsx")
        self.assertNotEqual(engine_input, wrong_suffix)
        self.assertFalse(engine_input.parent.exists())
        self.assertEqual(result.read_text(encoding="utf-8-sig"), "月份,一月\n")
        self.assertEqual(wrong_suffix.read_bytes(), original)

    def test_injected_strategy_cannot_enable_an_invalid_request(self):
        strategy = Mock()
        strategy.supports.return_value = True
        with self.assertRaisesRegex(ValueError, "不支持"):
            convert_file(self.png, ".pdf", self.output, _strategies=(strategy,))
        with self.assertRaisesRegex(ValueError, "格式已变化"):
            convert_file(self.png, ".jpg", self.output, expected_source=".gif", _strategies=(strategy,))
        strategy.supports.assert_not_called()
        strategy.convert.assert_not_called()
        self.assertEqual(list(self.output.iterdir()), [])

    def test_cancellation_cleans_staged_result_and_preserves_existing_output(self):
        strategy = Mock()
        strategy.supports.return_value = True
        stop = Event()
        stop.set()
        with self.assertRaises(ConversionCancelled):
            convert_file(self.png, ".jpg", self.output, stop_event=stop, _strategies=(strategy,))
        strategy.supports.assert_not_called()
        stop.clear()
        existing = self.output / "颜色.jpg"
        existing.write_bytes(b"existing output")
        original = self.png.read_bytes()

        def cancel_after_write(context):
            self.assertIs(context.stop_event, stop)
            context.staged.write_bytes(b"unfinished result")
            stop.set()
            return True, None

        strategy.convert.side_effect = cancel_after_write
        with self.assertRaises(ConversionCancelled):
            convert_file(self.png, ".jpg", self.output, stop_event=stop, _strategies=(strategy,))
        self.assertEqual(list(self.output.iterdir()), [existing])
        self.assertEqual(existing.read_bytes(), b"existing output")
        self.assertEqual(self.png.read_bytes(), original)

    def test_strategy_without_output_leaves_nothing_published(self):
        strategy = Mock()
        strategy.supports.return_value = True

        def write_temporary_only(context):
            (context.staged.parent / "intermediate").write_bytes(b"temp")
            return True, None

        strategy.convert.side_effect = write_temporary_only
        with self.assertRaisesRegex(RuntimeError, "没有生成可用的输出"):
            convert_file(self.png, ".jpg", self.output, _strategies=(strategy,))
        self.assertEqual(list(self.output.iterdir()), [])

    def test_grayscale_can_be_injected_for_a_single_request(self):
        original = self.png.read_bytes()
        options = ImageSettings(max_width=16)
        default = convert_file(self.png, ".jpg", self.output, image_settings=options)
        gray = convert_file(self.png, ".jpg", self.output, _strategies=(GrayscalePNGToJPEG(),))
        again = convert_file(self.png, ".jpg", self.output, image_settings=options)
        self.assertEqual([path.name for path in (default, gray, again)], ["颜色.jpg", "颜色_1.jpg", "颜色_2.jpg"])
        self.assertEqual(default.read_bytes(), again.read_bytes())
        self.assertEqual(original, self.png.read_bytes())
        with Image.open(default) as color, Image.open(gray) as grayscale:
            self.assertEqual((color.format, color.mode, color.size), ("JPEG", "RGB", (16, 8)))
            self.assertEqual((grayscale.format, grayscale.mode, grayscale.size), ("JPEG", "L", (32, 16)))
            self.assertGreater(color.getpixel((0, 0))[0], color.getpixel((0, 0))[1])
