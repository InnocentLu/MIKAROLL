import os
import sys
from pathlib import Path
import tempfile
from shutil import copyfile

from engines.formats import AUDIO_TARGETS, QMC_INPUTS
from engines.settings import VideoSettings
from utils.helpers import check_cancelled, find_tool, require_command_success, run_command


_AUDIO_OPTIONS = {
    ".mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
    ".wav": ["-c:a", "pcm_s16le"],
    ".flac": ["-c:a", "flac"],
    ".aac": ["-c:a", "aac", "-b:a", "192k", "-f", "adts"],
    ".m4a": ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"],
    ".ogg": ["-c:a", "libvorbis", "-q:a", "5"],
    ".opus": ["-c:a", "libopus", "-b:a", "128k"],
}


def _ffmpeg_options(target, settings, subtitle_file):
    if target in AUDIO_TARGETS:
        audio = _AUDIO_OPTIONS[target].copy()
        if settings.audio_bitrate:
            flag = "-q:a" if target == ".mp3" else "-b:a"
            index = audio.index(flag)
            audio[index:index+2] = ["-b:a", f"{settings.audio_bitrate}k"]
        if settings.channels:
            audio += ["-ac", str(settings.channels)]
        if settings.sample_rate:
            audio += ["-ar", str(settings.sample_rate)]
        return ["-map", "0:a:0", "-vn", *audio]

    video = ["-map", "0:V:0"]
    if target == ".gif":
        width = settings.max_width or 640
        palette = f"fps={settings.gif_fps},scale=w='min({width},iw)':h=-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse"
        return [*video, "-an", "-filter_complex_threads", "1", "-vf", palette, "-loop", "0"]

    filters = []
    if settings.max_width:
        filters.append(f"scale=w='min({settings.max_width},iw)':h=-2")
    if subtitle_file:
        filters.append(f"subtitles={subtitle_file}")
    filters.append("pad=ceil(iw/2)*2:ceil(ih/2)*2")
    video += ["-an"] if settings.mute else ["-map", "0:a:0?"]
    video += ["-vf", ",".join(filters), "-pix_fmt", "yuv420p"]
    if target == ".webm":
        return [*video, "-c:v", "libvpx-vp9", "-crf", str(31 if settings.crf is None else settings.crf), "-b:v", "0", "-c:a", "libopus"]
    if target == ".avi":
        return [*video, "-c:v", "mpeg4", "-q:v", "4", "-c:a", "libmp3lame"]
    video += ["-c:v", "libx264", "-preset", "medium", "-crf", str(23 if settings.crf is None else settings.crf), "-c:a", "aac", "-b:a", "192k"]
    if target in {".mp4", ".mov"}:
        video += ["-movflags", "+faststart"]
    return video


def convert_audio_video(input_path, output_path, stop_event=None, *, source_type=None, settings=None):
    """Convert the first applicable media streams with explicit container-compatible codecs."""
    try:
        input_path = Path(input_path).absolute()
        output_path = Path(output_path).absolute()
        target = output_path.suffix.lower()
        settings = settings or VideoSettings()
        if not input_path.is_file():
            raise ValueError("找不到输入文件。")
        if target not in {*AUDIO_TARGETS, ".mp4", ".mkv", ".mov", ".webm", ".avi", ".flv", ".ts", ".gif"}:
            raise ValueError(f"不支持输出格式 {target}。")
        if os.path.normcase(str(input_path)) == os.path.normcase(str(output_path)):
            raise ValueError("输出路径与源文件相同。")

        with tempfile.TemporaryDirectory() as temp:
            source = source_type or input_path.suffix.lower()
            if source in QMC_INPUTS:
                from engines.qmc_decrypt import decrypt_qmc_file

                check_cancelled(stop_event)
                try:
                    data, decrypted, _ = decrypt_qmc_file(
                        input_path.read_bytes(), ext_hint=source[1:],
                    )
                except Exception as error:
                    raise RuntimeError(f"DRM 解密失败：{error}") from error
                check_cancelled(stop_event)
                if f".{decrypted.lower()}" == target:
                    output_path.write_bytes(data)
                    return True, None
                input_path = Path(temp) / f"decrypted.{decrypted}"
                input_path.write_bytes(data)

            ffmpeg = find_tool("ffmpeg")
            if ffmpeg is None and sys.platform == "darwin" and source == ".wav" and target == ".flac":
                # Core Audio is available on a clean Mac without a separate FFmpeg binary.
                codec = f"flac@{settings.sample_rate}" if settings.sample_rate else "flac"
                channels = ["-c", str(settings.channels)] if settings.channels else []
                result = run_command(["/usr/bin/afconvert", "-f", "flac", "-d", codec, *channels,
                                      str(input_path), str(output_path)], stop_event, cwd=temp)
                require_command_success(result, "Core Audio")
                with output_path.open("rb") as stream:
                    if stream.read(4) != b"fLaC":
                        raise ValueError("未生成有效的 FLAC 文件。")
                return True, None
            if ffmpeg is None:
                raise RuntimeError("找不到 FFmpeg。请安装 FFmpeg，或将可执行文件放入程序的 bin 目录。")
            seek = ["-ss", str(settings.gif_start)] if target == ".gif" and settings.gif_start is not None else []
            length = ["-t", str(settings.gif_duration)] if target == ".gif" and settings.gif_duration is not None else []
            subtitle = None
            if settings.subtitles and target not in AUDIO_TARGETS + (".gif",):
                suffix = settings.subtitles.suffix.lower()
                if suffix not in {".srt", ".ass", ".ssa"}:
                    raise ValueError("请选择 SRT、ASS 或 SSA 字幕。")
                subtitle = f"subtitles{suffix}"
                copyfile(settings.subtitles, Path(temp) / subtitle)
            result = run_command([
                ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *seek,
                "-protocol_whitelist", "file,pipe,crypto,data", "-i", str(input_path), *length,
                *_ffmpeg_options(target, settings, subtitle), str(output_path),
            ], stop_event, cwd=temp)
            require_command_success(result, "FFmpeg")
            if target == ".gif":
                from PIL import Image
                try:
                    with Image.open(output_path) as gif:
                        gif.load()
                except OSError as error:
                    raise ValueError("没有生成有效的 GIF，请检查截取起点是否超过视频时长。") from error
        return True, None
    except Exception as error:
        return False, str(error)
