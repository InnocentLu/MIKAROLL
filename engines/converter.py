from pathlib import Path
import os
import tempfile
import shutil

from engines.detection import detect_format
from engines.formats import (
    AUDIO_INPUTS, IMAGE_INPUTS, MARKDOWN, PAGE_IMAGES, PRESENTATIONS, QMC_INPUTS,
    SPREADSHEETS, VIDEO_INPUTS, VIDEO_TARGETS, WORD_DOCUMENTS, is_package, target_formats,
)
from engines.pdf_options import pdf_capabilities
from utils.helpers import check_cancelled


def _publish_output(staged, destination):
    """Choose a free name and publish a complete result without overwriting another file."""
    for index in range(10000):
        candidate = destination
        if index:
            candidate = destination.with_name(f"{destination.stem}_{index}{destination.suffix}")
        if staged.is_file():
            try:
                os.link(staged, candidate)
            except FileExistsError:
                continue
            except OSError:
                # Some removable and network volumes do not support hard links.
                try:
                    candidate.touch(exist_ok=False)
                except FileExistsError:
                    continue
                try:
                    staged.replace(candidate)
                except OSError:
                    candidate.unlink()
                    raise
            return candidate
        if os.name == "nt":
            try:
                staged.rename(candidate)
            except FileExistsError:
                continue
            return candidate
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        try:
            staged.replace(candidate)
        except OSError:
            candidate.rmdir()
            raise
        return candidate
    raise ValueError("输出目录中有太多同名文件。")


def convert_file(
    source, target, output_dir, *, custom_name="", format_enhance=False, stop_event=None,
    add_toc=None, page_numbers=None, image_settings=None, video_settings=None, pdf_options=None,
    advanced=None, expected_source=None,
):
    source = Path(source).absolute()
    if not (source.is_file() or is_package(source)):
        raise ValueError("源文件不存在或无法读取。")
    source_ext = detect_format(source).extension
    if expected_source is not None and expected_source != source_ext:
        raise ValueError("文件格式已变化，请重新导入。")
    if target not in target_formats(source_ext):
        raise ValueError(f"不支持从识别出的格式 {source_ext or '未知'} 转为 {target}。")
    check_cancelled(stop_event)

    extra = {}
    if advanced is not None:
        from engines.advanced import conversion_settings
        extra = conversion_settings(source_ext, target, advanced)
        image_settings = extra.pop("image_settings", image_settings)
        video_settings = extra.pop("video_settings", video_settings)

    require_contents = False
    if pdf_options is not None:
        if pdf_options.contents or pdf_options.page_numbers:
            structure = None
            if pdf_options.contents and source_ext in MARKDOWN and target == ".pdf":
                from engines.markdown_engine import inspect_markdown

                structure = inspect_markdown(source)
            caps = pdf_capabilities(source_ext, target, structure)
            if pdf_options.contents and caps.contents_reason:
                raise ValueError(caps.contents_reason + "。请检查原文，或取消该行的添加目录。")
            if pdf_options.page_numbers and caps.page_numbers_reason:
                raise ValueError(caps.page_numbers_reason + "。")
        add_toc = True if pdf_options.contents else None
        page_numbers = True if pdf_options.page_numbers else None
        require_contents = pdf_options.contents

    stem = custom_name or source.stem
    invalid = '/\\\x00' + (':*?"<>|' if os.name == "nt" else "")
    if custom_name and (stem in {".", ".."} or any(char in stem for char in invalid)):
        raise ValueError("自定义文件名包含不允许的字符。")
    check_cancelled(stop_event)

    output_dir = Path(output_dir).absolute()
    with tempfile.TemporaryDirectory(prefix=".mikaroll-", dir=output_dir) as directory:
        staged = Path(directory) / (stem + target)
        if source_ext in IMAGE_INPUTS and target not in VIDEO_TARGETS:
            from engines.image_engine import convert_image

            success, error = convert_image(source, staged, stop_event, source_type=source_ext, settings=image_settings)
        elif source_ext in AUDIO_INPUTS | VIDEO_INPUTS | QMC_INPUTS or target in VIDEO_TARGETS:
            from engines.audio_engine import convert_audio_video

            success, error = convert_audio_video(source, staged, stop_event, source_type=source_ext, settings=video_settings)
        elif source_ext in {".csv", ".json"}:
            from engines.table_engine import convert_table

            success, error = convert_table(source, staged, stop_event, **extra)
        else:
            from engines.doc_engine import convert_document

            input_file = source
            if source_ext in (WORD_DOCUMENTS | PRESENTATIONS | SPREADSHEETS) and source_ext != source.suffix.lower():
                input_directory = Path(directory) / "input"
                input_directory.mkdir()
                input_file = input_directory / (source.stem + source_ext)
                shutil.copyfile(source, input_file)
            pdf_arguments = {}
            if target == ".pdf":
                if source_ext in MARKDOWN:
                    pdf_arguments.update(add_toc=add_toc, page_numbers=page_numbers, require_contents=require_contents)
                elif source_ext == ".epub":
                    pdf_arguments["page_numbers"] = page_numbers
            success, error = convert_document(
                input_file, staged, format_enhance, stop_event, target_format=target, source_type=source_ext,
                **pdf_arguments, **extra,
            )

        check_cancelled(stop_event)
        if not success:
            raise RuntimeError(error or "转换引擎未返回错误详情。")
        if staged.is_file():
            if staged.stat().st_size == 0 and target != ".txt":
                raise RuntimeError("转换引擎生成了空文件。")
            destination = output_dir / (stem + ("_长图.png" if target == ".long.png" else target))
        elif staged.is_dir() and any(staged.iterdir()):
            destination = output_dir / staged.name
            if target in PAGE_IMAGES and source_ext in PRESENTATIONS | {".pdf"}:
                destination = output_dir / f"{stem}_分页{target[1:].upper()}"
            elif target == ".csv":
                destination = output_dir / f"{stem}_CSV"
            elif target == ".md":
                destination = output_dir / f"{stem}_Markdown"
        else:
            raise RuntimeError("转换引擎没有生成可用的输出。")
        return _publish_output(staged, destination)


def convert_pdf_pages(sources, output_dir, *, selection="", stop_event=None):
    from engines.pdf_tools import assemble_pdf

    sources = tuple(Path(source) for source in sources)
    if selection and len(sources) == 1:
        name = f"{sources[0].stem}_提取.pdf"
    elif not selection and len(sources) >= 2:
        name = f"{sources[0].stem}_合并.pdf"
    else:
        raise ValueError("提取需要一个 PDF 和页码，合并需要至少两个 PDF。")
    destination = Path(output_dir) / name
    with tempfile.TemporaryDirectory(prefix=".mikaroll-", dir=output_dir) as temp:
        staged = Path(temp) / name
        assemble_pdf(sources, staged, selection, stop_event)
        check_cancelled(stop_event)
        return _publish_output(staged, destination)
