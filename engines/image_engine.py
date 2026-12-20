from pathlib import Path
import sys
import tempfile
from contextlib import contextmanager
from xml.etree import ElementTree

from PIL import Image, ImageOps, ImageSequence

from engines.settings import ImageSettings
from utils.helpers import check_cancelled, require_command_success, run_command


def _register_codecs(source, target):
    if {source, target} & {".heic", ".heif"}:
        try:
            from pillow_heif import register_heif_opener
        except ImportError as error:
            raise RuntimeError("此转换需要 pillow-heif。") from error
        register_heif_opener()
    if ".avif" in (source, target) and ".avif" not in Image.registered_extensions():
        try:
            import pillow_avif  # noqa: F401  (registers a Pillow codec)
        except ImportError as error:
            raise RuntimeError("此转换需要支持 AVIF 的 Pillow 或 pillow-avif-plugin。") from error


def _prepare_frame(frame, target, settings):
    image = ImageOps.exif_transpose(frame)
    if settings.max_width is not None and image.width > settings.max_width:
        size = (settings.max_width, max(1, round(image.height * settings.max_width / image.width)))
        image = image.resize(size, Image.Resampling.LANCZOS)
    if settings.strip_exif:
        for key in ("exif", "Raw profile type exif"):
            image.info.pop(key, None)
    if target in {".jpg", ".bmp"}:
        if "A" in image.getbands() or "transparency" in image.info:
            rgba = image.convert("RGBA")
            background = Image.new("RGB", image.size, settings.matte)
            background.paste(rgba, mask=rgba.getchannel("A"))
            return background
        if image.mode not in {"RGB", "L"}:
            return image.convert("RGB")
    elif target in {".avif", ".heic", ".gif", ".webp"} and image.mode not in {"RGB", "RGBA"}:
        return image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
    return image


@contextmanager
def _open_source(path, source):
    if source != ".svg":
        with Image.open(path) as image:
            yield image
        return
    import pymupdf

    data = path.read_bytes()
    for element in ElementTree.fromstring(data).iter():
        for name, value in element.attrib.items():
            if name.rsplit("}", 1)[-1] == "href" and not value.startswith(("#", "data:")):
                if element.tag.rsplit("}", 1)[-1] in {"image", "use"}:
                    raise ValueError("请先将 SVG 引用的图片或图形嵌入 SVG 文件。")
    with pymupdf.open(stream=data, filetype="svg") as document:
        page = document[0]
        if page.rect.irect.get_area() > 60_000_000:
            raise ValueError("SVG 的画布过大，请先减少画布尺寸。")
        bitmap = page.get_pixmap(alpha=True)
        with Image.frombytes("RGBa", (bitmap.width, bitmap.height), bitmap.samples).convert("RGBA") as image:
            yield image


def _system_heic(source, dest, source_type, settings, stop_event):
    """Use ImageIO via sips in the macOS bundle without shipping an x265 wheel."""
    with tempfile.TemporaryDirectory() as directory:
        if source_type in {".heic", ".heif"}:
            decoded = Path(directory) / "decoded.png"
            require_command_success(run_command(
                ["/usr/bin/sips", "-s", "format", "png", str(source), "--out", str(decoded)], stop_event
            ), "HEIC")
            source, source_type = decoded, ".png"
        if dest.suffix.lower() != ".heic":
            return convert_image(source, dest, stop_event, source_type=source_type, settings=settings)
        with _open_source(source, source_type) as image:
            if getattr(image, "n_frames", 1) > 1:
                raise ValueError("系统 HEIC 导出只支持静态图片。")
            prepared = Path(directory) / "prepared.png"
            _prepare_frame(image, ".heic", settings).save(prepared)
        require_command_success(run_command([
            "/usr/bin/sips", "-s", "format", "heic", "-s", "formatOptions", str(settings.quality),
            str(prepared), "--out", str(dest),
        ], stop_event), "HEIC")
        if not dest.is_file() or not dest.stat().st_size:
            raise ValueError("系统未生成 HEIC 图片。")
        return True, None


def convert_image(input_path, output_path, stop_event=None, *, source_type=None, settings=None):
    try:
        input_path, output_path = Path(input_path), Path(output_path)
        target = output_path.suffix.lower()
        if input_path.resolve() == output_path.resolve():
            raise ValueError("输出路径与源文件相同。")
        source_type = source_type or input_path.suffix.lower()
        settings = settings or ImageSettings()
        if (sys.platform == "darwin" and getattr(sys, "frozen", False)
                and {source_type, target} & {".heic", ".heif"}):
            return _system_heic(input_path, output_path, source_type, settings, stop_event)
        _register_codecs(source_type, target)
        check_cancelled(stop_event)

        with _open_source(input_path, source_type) as source:
            image = _prepare_frame(source, target, settings)
            if target == ".ico":
                icon = ImageOps.contain(image.convert("RGBA"), (256, 256), Image.Resampling.LANCZOS)
                canvas = Image.new("RGBA", (256, 256))
                canvas.paste(icon, ((256 - icon.width) // 2, (256 - icon.height) // 2))
                canvas.save(output_path, sizes=[(side, side) for side in (16, 32, 48, 64, 128, 256)])
                return True, None

            options = {}
            profile = source.info.get("icc_profile")
            if profile and (image.mode == source.mode or {image.mode, source.mode} <= {"RGB", "RGBA"}):
                options["icc_profile"] = profile
            if target in {".jpg", ".webp", ".avif", ".heic"}:
                options["quality"] = settings.quality
            if target == ".webp" and settings.lossless:
                options.update(lossless=True, exact=True)
            if getattr(source, "n_frames", 1) > 1:
                if target in {".gif", ".webp", ".png", ".tiff", ".avif", ".heic"}:
                    frames, durations = [], []
                    first = 1 if source.info.get("default_image") and target != ".png" else 0
                    for index, frame in enumerate(ImageSequence.Iterator(source)):
                        check_cancelled(stop_event)
                        if index >= first:
                            prepared = _prepare_frame(frame, target, settings)
                            frames.append(prepared.convert("RGBA") if target == ".png" else prepared)
                            durations.append(round(frame.info.get("duration", 100)))
                    image = frames[0]
                    options.update(save_all=True, append_images=frames[1:])
                    if target in {".gif", ".webp", ".png", ".avif"}:
                        options.update(duration=durations, loop=source.info.get("loop", 0))
                    if source.info.get("default_image") and target == ".png":
                        options.update(default_image=True, duration=durations[1:])
            check_cancelled(stop_event)
            image.save(output_path, **options)
        return True, None
    except Exception as error:
        return False, str(error)
