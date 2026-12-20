"""Exercise the Mac worker protocol with local, generated PDF fixtures."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pymupdf
from PIL import Image

NATIVE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NATIVE))
import pdf_actions


class PDFToolsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "测试 输出"
        self.out.mkdir()
        self.a = self.make("A", 10)
        self.b = self.make("B", 3)
        self.originals = {p: p.read_bytes() for p in (self.a, self.b)}

    def tearDown(self):
        for path, contents in self.originals.items():
            self.assertEqual(path.read_bytes(), contents)
        self.assertFalse(list(self.out.glob(".mikaroll-*")))

    def make(self, name, count, *, flag=False, **options):
        path = self.root / f"{name}.pdf"
        with pymupdf.open() as doc:
            for n in range(1, count+1):
                doc.new_page().insert_text((50, 125), f"{name}{n}", fontsize=60)
            if flag:
                doc.xref_set_key(doc.pdf_catalog(), "AcroForm", "<</SigFlags 3 /Fields []>>")
            doc.save(path, **options)
        return path

    def call(self, tool, *files, **fields):
        request = dict(operation="pdf", pdfTool=tool, paths=list(map(str, files)),
                       folder=str(self.out), **fields)
        process = subprocess.run([sys.executable, "-B", str(NATIVE / "engine_worker.py")],
                                 input=json.dumps(request), text=True, capture_output=True,
                                 check=True, timeout=30)
        return json.loads(process.stdout)

    def check_pages(self, path, labels, turns=None):
        with pymupdf.open(path) as doc:
            self.assertFalse(doc.is_repaired)
            self.assertEqual([page.get_text().strip() for page in doc], labels)
            self.assertEqual([page.rotation for page in doc], turns or [0]*len(labels))
            for page, label in zip(doc, labels):
                self.assertTrue(page.search_for(label))

    def test_merge_order_count_and_collision(self):
        for paths in [(self.a,), (self.a, self.a)]:
            self.assertIn("error", self.call("merge", *paths))
        self.assertFalse(list(self.out.iterdir()))
        occupied = self.out / "B_合并.pdf"
        occupied.write_bytes(b"existing")
        reply = self.call("merge", self.b, self.a)
        self.assertEqual(reply["pageCount"], 13)
        self.assertEqual(occupied.read_bytes(), b"existing")
        self.check_pages(reply["output"], ["B1", "B2", "B3"] + [f"A{i}" for i in range(1,11)])

    def test_extract_order_and_plan(self):
        fields = dict(selection="9，2-5, 2")
        plan = self.call("extract", self.a, plan=True, **fields)
        self.assertEqual(plan["pageCount"], 10)
        self.assertIn("5 页", plan["detail"])
        self.assertIn("9、2–5", plan["detail"])
        self.assertFalse(list(self.out.iterdir()))
        self.check_pages(self.call("extract", self.a, **fields)["output"],
                         ["A9", "A2", "A3", "A4", "A5"])

    def test_invalid_pages_no_partial_output(self):
        for tool, fields in [
            ("extract", dict(selection="2-5,11")), ("extract", dict(selection="0")),
            ("extract", dict(selection="")), ("split", dict(selection="2-3,5-4")),
            ("split", dict(every=0)), ("rotate", dict(selection="2,,4", angle=90)),
            ("rotate", dict(allPages=True, angle=180)),
        ]:
            with self.subTest(tool=tool, fields=fields):
                self.assertIn("error", self.call(tool, self.a, **fields))
        self.assertFalse(list(self.out.iterdir()))

    def test_split_plan_lists_exact_names_without_writing(self):
        for fields in (dict(every=4), dict(selection="5, 1-3, 8-10")):
            before = set(self.out.iterdir())
            plan = self.call("split", self.a, plan=True, **fields)
            self.assertEqual(set(self.out.iterdir()), before)
            self.assertEqual(len(plan["partNames"]), 3)
            saved = Path(self.call("split", self.a, **fields)["output"])
            self.assertEqual(plan["partNames"], sorted(p.name for p in saved.iterdir()))

    def test_split_ranges_remainder_and_collision(self):
        first = Path(self.call("split", self.a, every=3)["output"])
        second = Path(self.call("split", self.a, selection="9-10, 1, 4-5")["output"])
        self.assertNotEqual(first, second)
        for folder, parts in [(first, [[1,2,3], [4,5,6], [7,8,9], [10]]),
                              (second, [[9,10], [1], [4,5]])]:
            files = sorted(folder.glob("*.pdf"))
            self.assertEqual(len(files), len(parts))
            for i, (file, part) in enumerate(zip(files, parts), 1):
                self.assertTrue(file.name.startswith(f"{i:03d}_"))
                self.check_pages(file, [f"A{n}" for n in part])

    def test_split_late_failure_removes_staged_parts(self):
        with patch.object(pdf_actions, "_verify", side_effect=[None, ValueError("late error")]):
            with self.assertRaisesRegex(ValueError, "late error"):
                pdf_actions.pdf_action(dict(pdfTool="split", paths=[str(self.b)],
                                            folder=str(self.out), every=1), None)
        self.assertFalse(list(self.out.iterdir()))

    def test_rotation_preserves_text_and_respects_existing_rotation(self):
        labels = ["B1", "B2", "B3"]
        first = self.call("rotate", self.b, selection="1,3", angle=-90)["output"]
        self.check_pages(first, labels, [270, 0, 270])
        self.check_pages(self.call("rotate", first, allPages=True, angle=90)["output"],
                         labels, [0, 90, 0])

    def test_compression_modes_keep_searchable_text(self):
        source = self.root / "照片 加文字.pdf"
        img = Image.effect_noise((1200, 900), 40)
        pix = pymupdf.Pixmap(pymupdf.csGRAY, img.width, img.height, img.tobytes(), False)
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 60), "Text layer")
            page.insert_image((50, 110, 250, 260), pixmap=pix)
            doc.save(source)
        original = source.read_bytes()
        for smaller in [False, True]:
            reply = self.call("compress", source, smaller=smaller)
            self.assertEqual(reply["beforeBytes"], len(original))
            self.assertLess(reply["afterBytes"], reply["beforeBytes"])
            self.assertEqual(Path(reply["output"]).stat().st_size, reply["afterBytes"])
            self.check_pages(reply["output"], ["Text layer"])
            with pymupdf.open(reply["output"]) as doc:
                width = doc[0].get_images()[0][2]
                if smaller:
                    self.assertLess(width, img.width)
                else:
                    self.assertEqual(width, img.width)
        self.assertEqual(source.read_bytes(), original)

    def test_no_gain_does_not_publish(self):
        source = self.make("C", 1, garbage=4, deflate=True, use_objstms=1)
        reply = self.call("compress", source)
        self.assertGreaterEqual(reply["afterBytes"], reply["beforeBytes"])
        self.assertIn("没有变小", reply["detail"])
        self.assertNotIn("output", reply)
        self.assertFalse(list(self.out.iterdir()))

    def test_password_damage_and_unsupported(self):
        protected = self.make("P", 1, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                              user_pw="test-only", owner_pw="owner")
        damaged = self.root / "破损.pdf"
        damaged.write_bytes(self.a.read_bytes().split(b"startxref")[0])
        other = self.root / "其他.png"
        Image.new("RGB", (10, 10)).save(other)
        for file, reason in [(protected, "加密"), (damaged, "损坏"), (other, "不是 PDF")]:
            self.assertIn(reason, self.call("merge", self.b, file)["error"])
        self.assertFalse(list(self.out.iterdir()))

    def test_signature_flag_requires_acknowledgement(self):
        flagged = self.make("S", 1, flag=True)
        self.assertTrue(self.call("merge", self.b, flagged, plan=True)["signed"])
        self.assertIn("数字签名", self.call("merge", self.b, flagged)["error"])
        self.assertFalse(list(self.out.iterdir()))
        reply = self.call("merge", self.b, flagged, acceptSignatureLoss=True)
        self.check_pages(reply["output"], ["B1", "B2", "B3", "S1"])
