from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import csv
import json
import subprocess
import unittest
import wave

from PIL import Image
import pymupdf

from engines.advanced import controls, conversion_settings
from engines.converter import convert_file
from engines.repair import repair_copy
from utils.helpers import ConversionCancelled, find_tool


class AdvancedTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "输出"
        self.out.mkdir()

    def png(self):
        source = self.root / "透明.png"
        image = Image.new("RGBA", (1600, 80), (25, 50, 80, 255))
        image.paste((0, 0, 0, 0), (0, 0, 120, 80))
        exif = Image.Exif()
        exif[271] = "sample"
        image.save(source, exif=exif)
        return source

    def wav(self):
        source = self.root / "测试.wav"
        with wave.open(str(source), "wb") as w:
            w.setparams((2, 2, 44100, 0, "NONE", ""))
            w.writeframes(b"\x00\x04\x00\x04" * 44100)
        return source

    def pdf(self, *, encrypted=False, blank=False):
        source = self.root / "样本.pdf"
        with pymupdf.open() as pdf:
            for i in (1, 2):
                page = pdf.new_page(width=144, height=72)
                if not blank:
                    page.insert_text((20, 40), f"Example {i}")
            if encrypted:
                pdf.save(source, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="test", owner_pw="owner")
            else:
                pdf.save(source)
        return source

    def test_options_are_specific_and_checked_again(self):
        for src, dst, key in [(".jpg", ".png", "quality"), (".mp4", ".avi", "crf"),
                              (".wav", ".flac", "bitrate"), (".gif", ".gif", "fps"),
                              (".mp3", ".opus", "rate")]:
            self.assertNotIn(key, {c.key for c in controls(src, dst)})
            with self.assertRaises(ValueError):
                conversion_settings(src, dst, {key: 1})
        for bad in (-1, 4, True, "1", 1.0):
            with self.assertRaises(ValueError):
                conversion_settings(".png", ".jpg", {"quality": bad})
        with self.assertRaisesRegex(ValueError, "格式已变化"):
            convert_file(self.png(), ".jpg", self.out, expected_source=".gif")

    def test_matte_resize_lossless_and_metadata(self):
        src = self.png()
        custom = convert_file(src, ".jpg", self.out, advanced=dict(width=1, quality=2, matte=1))
        default = convert_file(src, ".jpg", self.out, advanced={})
        with Image.open(custom) as im, Image.open(default) as other:
            self.assertEqual(im.size, (1280, 64))
            self.assertLess(max(im.getpixel((2, 2))), 5)
            self.assertEqual(other.size, (1600, 80))
            self.assertGreater(min(other.getpixel((2, 2))), 250)
            self.assertNotEqual(im.quantization, other.quantization)
        with Image.open(convert_file(src, ".webp", self.out, advanced={"quality": 3})) as image:
            with Image.open(src) as original:
                self.assertEqual(image.tobytes(), original.tobytes())
        with Image.open(convert_file(src, ".png", self.out, advanced={"strip": 1})) as image:
            self.assertFalse(image.getexif())

    def test_delimited_text(self):
        src = self.root / "表.csv"
        src.write_bytes('姓名;备注\n示例;"一;二"\n'.encode("gb18030"))
        with self.assertRaisesRegex(RuntimeError, "编码"):
            convert_file(src, ".json", self.out)
        result = convert_file(src, ".json", self.out, advanced={"encoding": 1, "delimiter": 1})
        self.assertEqual(json.loads(result.read_text()), [{"姓名": "示例", "备注": "一;二"}])
        tab = convert_file(result, ".csv", self.out, advanced={"delimiter": 2})
        self.assertIn("姓名\t备注", tab.read_text(encoding="utf-8-sig"))
        sheet = convert_file(src, ".xlsx", self.out, advanced={"encoding": 1, "delimiter": 1})
        out = convert_file(sheet, ".csv", self.out, advanced={"delimiter": 1})
        with out.open(encoding="utf-8-sig") as f:
            self.assertEqual(list(csv.reader(f, delimiter=";"))[1], ["示例", "一;二"])

    def test_pdf_resolutions(self):
        src = self.pdf()
        pages = convert_file(src, ".jpg", self.out, advanced={"dpi": 0})
        with Image.open(next(pages.iterdir())) as im:
            self.assertEqual(im.size, (192, 96))
        with Image.open(convert_file(src, ".long.png", self.out, advanced={"dpi": 2})) as im:
            self.assertEqual(im.size, (600, 600))

    def test_png_tail_repair_no_overwrite(self):
        src = self.png()
        original = src.read_bytes()
        for n in (12, 5):
            src.write_bytes(original[:-n])
            result, _ = repair_copy(src, self.out)
            self.assertEqual(result.read_bytes(), original)
            self.assertEqual(src.read_bytes(), original[:-n])
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_png_bad_pixels_invalid_crc_and_healthy_rejected(self):
        src = self.png()
        data = src.read_bytes()
        damaged = bytearray(data[:-12])
        damaged[damaged.index(b"IDAT")+5] ^= 1
        for value in (data, data[:-20], damaged, b"not a PNG"):
            src.write_bytes(value)
            with self.assertRaises(ValueError):
                repair_copy(src, self.out)
        self.assertFalse(list(self.out.iterdir()))

    def test_wav_repair_retains_only_available_frames(self):
        src = self.wav()
        data = src.read_bytes()
        src.write_bytes(data[:-7])
        result, message = repair_copy(src, self.out)
        self.assertIn("44098", message)
        with wave.open(str(result)) as audio:
            self.assertEqual(audio.getnframes(), 44098)
            self.assertEqual(audio.readframes(44100), data[44:-8])
        self.assertEqual(src.read_bytes(), data[:-7])

    def test_wav_rejects_ambiguous_or_empty_audio(self):
        src = self.wav()
        data = src.read_bytes()
        for value in (data, data + b"LIST", data[:44], data[:14]):
            src.write_bytes(value)
            with self.assertRaises(ValueError):
                repair_copy(src, self.out)
        self.assertFalse(list(self.out.iterdir()))

    def test_rebuild_pdf_index_and_verify_text(self):
        src = self.pdf()
        broken = src.read_bytes().split(b"xref")[0]
        src.write_bytes(broken)
        result, _ = repair_copy(src, self.out)
        with pymupdf.open(result) as pdf:
            self.assertFalse(pdf.is_repaired)
            self.assertEqual([p.get_text().strip() for p in pdf], ["Example 1", "Example 2"])
        self.assertEqual(src.read_bytes(), broken)

    def test_reject_healthy_encrypted_blank_and_cancelled(self):
        for kwargs in ({}, {"encrypted": True}, {"blank": True}):
            src = self.pdf(**kwargs)
            if kwargs.get("blank"):
                src.write_bytes(src.read_bytes().split(b"xref")[0])
            with self.assertRaises(ValueError):
                repair_copy(src, self.out)
        event = Event()
        event.set()
        with self.assertRaises(ConversionCancelled):
            repair_copy(src, self.out, event)
        self.assertFalse(list(self.out.iterdir()))

    @unittest.skipUnless(find_tool("ffmpeg"), "requires FFmpeg")
    def test_media_presets(self):
        ffmpeg = find_tool("ffmpeg")
        src = self.wav()
        audio = convert_file(src, ".wav", self.out, advanced={"channels": 1, "rate": 2})
        with wave.open(str(audio)) as w:
            self.assertEqual((w.getnchannels(), w.getframerate()), (1, 48000))
        mp3 = convert_file(src, ".mp3", self.out, advanced={"bitrate": 1, "channels": 1})
        self.assertTrue(11000 < mp3.stat().st_size < 15000)
        movie = self.root / "片段.mp4"
        def run(*args):
            return subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", *args],
                                  check=True, capture_output=True).stdout
        run("-f", "lavfi", "-i", "testsrc2=size=1440x180:rate=12:duration=5",
            "-i", str(src), "-c:v", "libx264", "-c:a", "aac", str(movie))
        muted = convert_file(movie, ".mp4", self.out, advanced={"width": 1, "crf": 0, "mute": 1})
        frame = self.root / "frame.png"
        run("-i", str(muted), "-frames:v", "1", str(frame))
        with Image.open(frame) as im:
            self.assertEqual(im.size, (1280, 160))
        with self.assertRaises(subprocess.CalledProcessError):
            run("-i", str(muted), "-map", "0:a:0", "-f", "null", "-")
        gif = convert_file(movie, ".gif", self.out, advanced={"width": 0, "start": 1, "duration": 1, "fps": 0})
        with Image.open(gif) as im:
            self.assertEqual((im.size, im.n_frames), ((320, 40), 24))
