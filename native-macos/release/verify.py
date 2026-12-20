"""Exercise a mounted beta with synthetic inputs only. Use an empty output path."""
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import wave

from PIL import Image
import pymupdf


def check_layout(folder):
    layouts = []
    for stem in ("网页片段", "本地网页"):
        with pymupdf.open(folder / (stem + ".pdf")) as pdf:
            assert len(pdf) == 1
            page = pdf[0]
            assert len(page.get_images()) == 1 and not page.get_links()
            assert not {"脚本改写", "隐藏信息"}.intersection(page.get_text().splitlines())
            assert page.search_for("查看详情")
            assert page.get_text().strip().endswith("1") == (stem == "网页片段")
            pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=pymupdf.Rect(0, 0, 596, 340))
            pix.save(folder / (stem + "-布局.png"))
            layouts.append(pix.samples)
            colors = Counter(zip(*(iter(pix.samples),) * 3))
            assert colors[23, 105, 202] > 90000 and colors[36, 184, 153] > 2800
            assert colors[249, 115, 22] > 1000
            a, b, c = (page.search_for(t)[0] for t in ("甲列", "乙列", "丙列"))
            assert max(a.y0, b.y0, c.y0) - min(a.y0, b.y0, c.y0) < 2
            assert min(b.x0 - a.x0, c.x0 - b.x0) > 150
    assert layouts[0] == layouts[1]
    print("PASS identical embedded/local CSS layouts, color, line, image, columns and page number")
    with pymupdf.open(folder / "动画验收.pdf") as pdf:
        links = pdf[0].get_links()
        numbers = pdf[0].get_text().splitlines()[2:-1:2]
        assert len(links) == len(numbers) == 17
        assert [int(number) for number in numbers] == [link["page"] + 1 for link in links]
        assert all(p.get_text().splitlines()[-1] == str(p.number + 1) for p in pdf)
        print(f"PASS Markdown {len(pdf)} pages, 17 destinations and footers")
    with Image.open(folder / "示意图.jpg") as photo:
        assert photo.format == "JPEG" and photo.size == (40, 40)
        photo.load()
    assert json.loads((folder / "表格.json").read_text()) == [{"名称": "图片", "大小": "42"}]
    print("PASS JPEG decoding and CSV to JSON values")


def verify(app, folder):
    if not __debug__:
        raise RuntimeError("Run without -O")
    folder.mkdir(parents=True, exist_ok=False)
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
           "HOME": str(folder / "home"), "TMPDIR": "/private/tmp"}
    (folder / "home").mkdir()
    photo = folder / "示意图.png"
    md = folder / "动画验收.md"
    Image.new("RGB", (40, 40), "#f97316").save(photo)
    md.write_text("# 原生转换动画验收\n\n![示意图](示意图.png)\n\n" + "".join(
        f"## 第{i}节\n\n" + "这是本地生成的多页转换样例。" * 24 + "\n\n" for i in range(1, 17)))
    hashes = [sha256(p.read_bytes()).digest() for p in (photo, md)]
    for mode in ("verify", "verify-gif"):
        dest = folder / mode
        dest.mkdir()
        subprocess.run([app / "Contents/MacOS/MikaRoll", "--" + mode, md, dest],
                       env=env, cwd=folder, check=True, timeout=180)
    assert [sha256(p.read_bytes()).digest() for p in (photo, md)] == hashes
    check_layout(folder / "verify")

    def convert(path, target):
        data = dict(operation="convert", path=str(path), folder=str(folder), target=target)
        result = subprocess.run([app / "Contents/Resources/worker/MikaRollWorker"], env=env,
                                cwd=folder, input=json.dumps(data), text=True, stdout=subprocess.PIPE,
                                check=True, timeout=60)
        response = json.loads(result.stdout)
        assert "output" in response, response
        return Path(response["output"])

    source = folder / "tone.wav"
    samples = b"".join(struct.pack("<h", int(15000 * math.sin(math.tau * 440 * i / 44100)))
                       for i in range(44100))
    with wave.open(str(source), "wb") as audio:
        audio.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
        audio.writeframes(samples)
    flac = convert(source, ".flac")
    decoded = folder / "decoded.wav"
    subprocess.run(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16", flac, decoded], check=True)
    with wave.open(str(decoded)) as audio:
        assert audio.getframerate() == 44100 and audio.readframes(audio.getnframes()) == samples
    print("PASS WAV to FLAC, identical decoded PCM")
    heic = convert(photo, ".heic")
    assert heic.read_bytes()[4:8] == b"ftyp"
    with Image.open(convert(heic, ".jpg")) as photo_back:
        assert photo_back.format == "JPEG" and photo_back.size == (40, 40)
        photo_back.load()
    print("PASS static PNG to HEIC to JPEG")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve())
