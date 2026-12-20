from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Sequence

from .config import VideoConfig
from .models import TextTimelineEntry, TimelineEntry

LOGGER = logging.getLogger(__name__)


class VideoRenderError(RuntimeError):
    """Raised when FFmpeg cannot render or verify the final video."""


def _escape_filter_path(path: Path) -> str:
    value = path.resolve().as_posix().replace("'", r"\'")
    return value.replace(":", r"\:")


def _motion_filter(motion: str, frame_count: int) -> tuple[str, str, str]:
    if motion == "zoom_in":
        return "min(zoom+0.0007,1.08)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if motion == "zoom_out":
        return "if(eq(on,0),1.08,max(1.0,zoom-0.0007))", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if motion == "pan_left":
        return "1.08", f"(iw-iw/zoom)*on/max(1,{frame_count})", "ih/2-(ih/zoom/2)"
    if motion == "pan_right":
        return "1.08", f"(iw-iw/zoom)*(1-on/max(1,{frame_count}))", "ih/2-(ih/zoom/2)"
    raise VideoRenderError(f"Unsupported Ken Burns motion: {motion}")


class FFmpegRenderer:
    def __init__(
        self,
        config: VideoConfig,
        ffmpeg: str = "ffmpeg",
        ffprobe: str = "ffprobe",
    ) -> None:
        self.config = config
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe

    def _build_filtergraph(
        self,
        timeline: Sequence[TimelineEntry],
        subtitle_path: Path,
        overlay_path: Path,
    ) -> str:
        width, height, fps = self.config.width, self.config.height, self.config.fps
        filters: list[str] = []
        concat_inputs: list[str] = []
        for index, entry in enumerate(timeline):
            image_index = index * 2
            audio_index = image_index + 1
            duration = f"{entry.duration:.6f}"
            zoom, x_expr, y_expr = _motion_filter(
                self.config.motion, max(1, math.ceil(entry.duration * fps))
            )
            filters.extend(
                [
                    f"[{image_index}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},boxblur=20:10[bg{index}]",
                    f"[{image_index}:v]scale={width}:{height}:force_original_aspect_ratio=decrease[fg{index}]",
                    f"[bg{index}][fg{index}]overlay=(W-w)/2:(H-h)/2,"
                    f"zoompan=z='{zoom}':x='{x_expr}':y='{y_expr}':d=1:"
                    f"s={width}x{height}:fps={fps},setsar=1,format=yuv420p[v{index}]",
                    f"[{audio_index}:a]aresample=48000,"
                    "aformat=sample_fmts=fltp:channel_layouts=stereo,"
                    f"asetpts=PTS-STARTPTS,atrim=duration={duration}[a{index}]",
                ]
            )
            concat_inputs.extend([f"[v{index}]", f"[a{index}]"])

        filters.append(
            f"{''.join(concat_inputs)}concat=n={len(timeline)}:v=1:a=1[vcat][acat]"
        )
        subtitle_filter = (
            f"[vcat]subtitles=filename='{_escape_filter_path(subtitle_path)}':"
            "force_style='FontName=Arial,FontSize=26,Outline=2,Shadow=1,"
            "Alignment=2,MarginV=160'[captioned]"
        )
        overlay_filter = (
            f"[captioned]subtitles=filename='{_escape_filter_path(overlay_path)}':"
            "force_style='FontName=Arial,FontSize=44,Outline=3,Shadow=1,"
            "Alignment=8,MarginV=260'[vout]"
        )
        filters.append(subtitle_filter)
        filters.append(overlay_filter)
        return ";".join(filters)

    def _run(self, args: list[str], description: str, timeout: int = 1800) -> str:
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise VideoRenderError(f"{description} failed to run: {exc}") from exc
        if result.returncode != 0:
            diagnostic = result.stderr.strip() or result.stdout.strip() or "unknown error"
            raise VideoRenderError(f"{description} failed: {diagnostic}")
        return result.stdout

    def render_music_video(
        self,
        timeline: Sequence[TextTimelineEntry],
        music_path: Path,
        overlay_path: Path,
        output_path: Path,
    ) -> Path:
        if not timeline:
            raise VideoRenderError("Cannot render a video with an empty timeline.")
        if not music_path.is_file() or not overlay_path.is_file():
            raise VideoRenderError("The background music or overlay file is missing.")
        if any(not Path(entry.image_path).is_file() for entry in timeline):
            raise VideoRenderError("A scene image is missing.")
        ffmpeg = shutil.which(self.ffmpeg)
        if ffmpeg is None:
            raise VideoRenderError(f"FFmpeg executable '{self.ffmpeg}' was not found on PATH.")
        width, height, fps = self.config.width, self.config.height, self.config.fps
        args = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-filter_complex_threads", "1"]
        filters = []
        video_inputs = []
        for index, entry in enumerate(timeline):
            args.extend([
                "-loop", "1", "-framerate", str(fps), "-t", f"{entry.duration:.6f}",
                "-i", entry.image_path,
            ])
            zoom, x_expr, y_expr = _motion_filter(
                self.config.motion, max(1, math.ceil(entry.duration * fps))
            )
            filters.extend([
                f"[{index}:v]split=2[bgsrc{index}][fgsrc{index}]",
                f"[bgsrc{index}]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},boxblur=20:10[bg{index}]",
                f"[fgsrc{index}]scale={width}:{height}:force_original_aspect_ratio=decrease[fg{index}]",
                f"[bg{index}][fg{index}]overlay=(W-w)/2:(H-h)/2,"
                f"zoompan=z='{zoom}':x='{x_expr}':y='{y_expr}':d=1:"
                f"s={width}x{height}:fps={fps},setsar=1,format=yuv420p[v{index}]",
            ])
            video_inputs.append(f"[v{index}]")
        args.extend(["-stream_loop", "-1", "-i", str(music_path)])
        total_duration = sum(entry.duration for entry in timeline)
        # SRT styles use libass's virtual script coordinates, not video pixels.
        filters.extend([
            f"{''.join(video_inputs)}concat=n={len(timeline)}:v=1:a=0[vcat]",
            f"[vcat]subtitles=filename='{_escape_filter_path(overlay_path)}':"
            "force_style='FontName=Arial,FontSize=8,Bold=1,Outline=0.7,Shadow=0.4,"
            "Alignment=2,MarginV=28,MarginL=16,MarginR=16'[vout]",
            f"[{len(timeline)}:a]aresample=48000,afade=t=in:st=0:d=1,"
            f"afade=t=out:st={max(0, total_duration - 2):.6f}:d=2,"
            f"atrim=duration={total_duration:.6f},asetpts=PTS-STARTPTS[aout]",
        ])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = output_path.with_name(f".{output_path.stem}.partial{output_path.suffix}")
        args.extend([
            "-filter_complex", ";".join(filters),
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", str(self.config.crf),
            "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            "-t", f"{total_duration:.6f}", str(temporary_path),
        ])
        try:
            self._run(args, "FFmpeg music-video rendering")
            self.verify_output(temporary_path, total_duration)
            os.replace(temporary_path, output_path)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()
        return output_path.resolve()

    def verify_output(self, video_path: Path, expected_duration: float) -> None:
        ffprobe = shutil.which(self.ffprobe)
        if ffprobe is None:
            raise VideoRenderError(f"FFprobe executable '{self.ffprobe}' was not found on PATH.")
        output = self._run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,width,height,pix_fmt,avg_frame_rate",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(video_path),
            ],
            "FFprobe output validation",
            timeout=60,
        )
        try:
            payload = json.loads(output)
            streams = payload["streams"]
            duration = float(payload["format"]["duration"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise VideoRenderError("FFprobe returned invalid final video metadata.") from exc
        video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
        audio_stream = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
        if video_stream is None or audio_stream is None:
            raise VideoRenderError("Final video must contain both video and audio streams.")
        if (
            video_stream.get("codec_name") != "h264"
            or video_stream.get("width") != self.config.width
            or video_stream.get("height") != self.config.height
            or video_stream.get("pix_fmt") != "yuv420p"
        ):
            raise VideoRenderError(
                f"Final video format is invalid: expected H.264 "
                f"{self.config.width}x{self.config.height} yuv420p, got {video_stream}."
            )
        try:
            frame_rate = float(Fraction(video_stream["avg_frame_rate"]))
        except (KeyError, ValueError, ZeroDivisionError) as exc:
            raise VideoRenderError("FFprobe returned an invalid video frame rate.") from exc
        if not math.isclose(frame_rate, self.config.fps, rel_tol=0, abs_tol=0.01):
            raise VideoRenderError(
                f"Final video frame rate is {frame_rate:g} fps; expected {self.config.fps} fps."
            )
        if audio_stream.get("codec_name") != "aac":
            raise VideoRenderError(
                f"Final audio codec must be AAC, got {audio_stream.get('codec_name')}."
            )
        if not math.isclose(duration, expected_duration, rel_tol=0.03, abs_tol=0.25):
            raise VideoRenderError(
                f"Rendered duration {duration:.3f}s does not match timeline "
                f"{expected_duration:.3f}s."
            )

    def render(
        self,
        timeline: Sequence[TimelineEntry],
        subtitle_path: Path,
        overlay_path: Path,
        output_path: Path,
    ) -> Path:
        if not timeline:
            raise VideoRenderError("Cannot render a video with an empty timeline.")
        if not subtitle_path.is_file():
            raise VideoRenderError(f"Subtitle file does not exist: {subtitle_path}")
        if not overlay_path.is_file():
            raise VideoRenderError(f"Overlay text file does not exist: {overlay_path}")
        for entry in timeline:
            if not Path(entry.image_path).is_file() or not Path(entry.audio_path).is_file():
                raise VideoRenderError(f"Missing media asset for scene {entry.scene}.")

        ffmpeg = shutil.which(self.ffmpeg)
        if ffmpeg is None:
            raise VideoRenderError(f"FFmpeg executable '{self.ffmpeg}' was not found on PATH.")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = output_path.with_name(f".{output_path.stem}.partial{output_path.suffix}")
        args = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-filter_complex_threads", "1"]
        expected_duration = sum(entry.duration for entry in timeline)
        for entry in timeline:
            args.extend(
                [
                    "-loop",
                    "1",
                    "-framerate",
                    str(self.config.fps),
                    "-t",
                    f"{entry.duration:.6f}",
                    "-i",
                    entry.image_path,
                    "-i",
                    entry.audio_path,
                ]
            )
        args.extend(
            [
                "-filter_complex",
                self._build_filtergraph(timeline, subtitle_path, overlay_path),
                "-map",
                "[vout]",
                "-map",
                "[acat]",
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                str(self.config.crf),
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(self.config.fps),
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                "-t",
                f"{expected_duration:.6f}",
                str(temporary_path),
            ]
        )

        try:
            self._run(args, "FFmpeg rendering")
            self.verify_output(temporary_path, expected_duration)
            os.replace(temporary_path, output_path)
        except Exception:
            if temporary_path.exists():
                temporary_path.unlink()
            raise
        LOGGER.info("Rendered and verified video: %s", output_path.resolve())
        return output_path.resolve()
