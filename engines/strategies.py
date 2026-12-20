"""Internal strategies for writing a validated conversion to a temporary path."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from shutil import copyfile
from threading import Event
from typing import Protocol

from engines.formats import (
    AUDIO_INPUTS, HTML, IMAGE_INPUTS, MARKDOWN, PRESENTATIONS, QMC_INPUTS,
    SPREADSHEETS, VIDEO_INPUTS, VIDEO_TARGETS, WORD_DOCUMENTS,
)
from engines.settings import ImageSettings, VideoSettings


@dataclass(frozen=True, slots=True)
class ConversionContext:
    source: Path
    staged: Path
    source_type: str
    target: str
    extra: Mapping[str, object]
    stop_event: Event | None = None
    image_settings: ImageSettings | None = None
    video_settings: VideoSettings | None = None
    format_enhance: bool = False
    add_toc: bool | None = None
    page_numbers: bool | None = None
    require_contents: bool = False


class ConversionStrategy(Protocol):
    def supports(self, source_type: str, target: str) -> bool: ...

    def convert(self, context: ConversionContext) -> tuple[bool, str | None]:
        """Read the source and write the result at context.staged."""
        ...


class ImageStrategy:
    __slots__ = ()

    def supports(self, source_type: str, target: str) -> bool:
        return source_type in IMAGE_INPUTS and target not in VIDEO_TARGETS

    def convert(self, context: ConversionContext) -> tuple[bool, str | None]:
        from engines.image_engine import convert_image

        return convert_image(
            context.source, context.staged, context.stop_event,
            source_type=context.source_type, settings=context.image_settings,
        )


class MediaStrategy:
    __slots__ = ()

    def supports(self, source_type: str, target: str) -> bool:
        return source_type in AUDIO_INPUTS | VIDEO_INPUTS | QMC_INPUTS or (
            source_type == ".gif" and target in VIDEO_TARGETS
        )

    def convert(self, context: ConversionContext) -> tuple[bool, str | None]:
        from engines.audio_engine import convert_audio_video

        return convert_audio_video(
            context.source, context.staged, context.stop_event,
            source_type=context.source_type, settings=context.video_settings,
        )


class TableStrategy:
    __slots__ = ()

    def supports(self, source_type: str, target: str) -> bool:
        return source_type in {".csv", ".json"}

    def convert(self, context: ConversionContext) -> tuple[bool, str | None]:
        from engines.table_engine import convert_table

        return convert_table(context.source, context.staged, context.stop_event, **context.extra)


class DocumentStrategy:
    __slots__ = ()

    def supports(self, source_type: str, target: str) -> bool:
        return source_type in WORD_DOCUMENTS | PRESENTATIONS | SPREADSHEETS | MARKDOWN | HTML | {".pdf", ".epub"}

    def convert(self, context: ConversionContext) -> tuple[bool, str | None]:
        from engines.doc_engine import convert_document

        source = context.source
        source_type = context.source_type
        if source_type in WORD_DOCUMENTS | PRESENTATIONS | SPREADSHEETS and source.suffix.lower() != source_type:
            input_directory = context.staged.parent / "input"
            input_directory.mkdir()
            corrected_source = input_directory / (source.stem + source_type)
            copyfile(source, corrected_source)
            source = corrected_source

        pdf_arguments = {}
        if context.target == ".pdf":
            if source_type in MARKDOWN:
                pdf_arguments.update(
                    add_toc=context.add_toc, page_numbers=context.page_numbers,
                    require_contents=context.require_contents,
                )
            elif source_type in HTML | {".epub"}:
                pdf_arguments["page_numbers"] = context.page_numbers
        return convert_document(
            source, context.staged, context.format_enhance, context.stop_event,
            target_format=context.target, source_type=source_type, **pdf_arguments, **context.extra,
        )


DEFAULT_STRATEGIES: tuple[ConversionStrategy, ...] = (
    ImageStrategy(), MediaStrategy(), TableStrategy(), DocumentStrategy(),
)
