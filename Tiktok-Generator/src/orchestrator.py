from __future__ import annotations

import argparse
import json
import logging
import random
import re
import shutil
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.comfyui_client import ComfyUIClient, ComfyUIError
from src.config import AppConfig, ConfigurationError, PROJECT_ROOT, load_config
from src.llm_generator import CopilotCLI, LLMGenerationError, SceneGenerator
from src.models import SceneDocument, WordTiming
from src.music_generator import MUSIC_STYLES, generate_music, select_music
from src.subtitle_generator import write_overlay_srt
from src.text_timeline import TextTimelineError, build_text_timeline, calculate_durations
from src.timeline_builder import TimelineError, probe_audio_duration
from src.video_renderer import FFmpegRenderer, VideoRenderError
from src.voice_generator import TTSProvider, VoiceGenerationError

LOGGER = logging.getLogger("tiktok_generator")


class PipelineError(RuntimeError):
    """Raised when a pipeline stage cannot produce its required artifact."""


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return slug or "tiktok_video"


def _write_scene_document(document: SceneDocument, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_name(f".{output_path.name}.partial")
    try:
        temporary_path.write_text(
            json.dumps(document.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary_path.replace(output_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _configure_logging(config: AppConfig) -> None:
    config.logging.file.parent.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, config.logging.level, None)
    if not isinstance(level, int):
        raise ConfigurationError(f"Unknown log level '{config.logging.level}'.")
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(config.logging.file, encoding="utf-8"),
        ],
        force=True,
    )


def _check_prerequisites(config: AppConfig, dry_run: bool) -> None:
    if shutil.which(config.llm.command) is None:
        raise PipelineError(f"Copilot CLI '{config.llm.command}' was not found on PATH.")
    if not dry_run:
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            raise PipelineError("FFmpeg and FFprobe must both be installed and available on PATH.")
        if not config.comfyui.workflow_path.is_file():
            raise PipelineError(
                f"ComfyUI workflow file does not exist: {config.comfyui.workflow_path}"
            )


def _generate_narration(
    generator: SceneGenerator,
    topic: str,
    voice_provider: TTSProvider,
    voices_dir: Path,
    scene_file: Path,
    duration_retries: int,
) -> tuple[SceneDocument, list[Path], list[tuple[WordTiming, ...]], float]:
    feedback = ""
    for attempt in range(duration_retries + 1):
        phase_start = time.perf_counter()
        try:
            document = generator.generate(topic, guidance=feedback)
        except LLMGenerationError as exc:
            raise PipelineError(str(exc)) from exc
        _write_scene_document(document, scene_file)
        LOGGER.info("Saved scene JSON: %s", scene_file.resolve())

        audio_paths: list[Path] = []
        word_timings: list[tuple[WordTiming, ...]] = []
        for scene in document.scenes:
            audio_path = voices_dir / f"scene_{scene.sequence}.mp3"
            LOGGER.info("Generating voice for scene %s", scene.sequence)
            voice_start = time.perf_counter()
            try:
                speech = voice_provider.generate(scene.voice, audio_path)
            except VoiceGenerationError as exc:
                raise PipelineError(str(exc)) from exc
            LOGGER.info(
                "Voice scene %s completed in %.2fs",
                scene.sequence,
                time.perf_counter() - voice_start,
            )
            audio_paths.append(speech.audio_path)
            word_timings.append(speech.word_timings)

        try:
            measured_duration = sum(probe_audio_duration(path) for path in audio_paths)
        except TimelineError as exc:
            raise PipelineError(str(exc)) from exc
        if 60 <= measured_duration <= 90:
            LOGGER.info(
                "Content and voice generation completed in %.2fs",
                time.perf_counter() - phase_start,
            )
            return document, audio_paths, word_timings, measured_duration

        feedback = (
            f"The last narration measured {measured_duration:.2f} seconds from the generated "
            "audio, outside the required 60-90 second range. Revise the combined spoken text "
            "to target about 75 seconds at a normal speaking pace. Do not rely on the duration "
            "field; make the narration itself longer or shorter."
        )
        if attempt < duration_retries:
            LOGGER.warning("%s Regenerating narration.", feedback)

    raise PipelineError(
        f"Generated narration is {measured_duration:.2f} seconds after "
        f"{duration_retries + 1} attempt(s); expected 60-90 seconds."
    )


def run_pipeline(
    config: AppConfig,
    content_path: Path | None = None,
    topic: str | None = None,
    dry_run: bool = False,
) -> Path | None:
    _configure_logging(config)
    _check_prerequisites(config, dry_run)

    if topic is None:
        topic_path = (content_path or config.paths.topic_file).expanduser().resolve()
        try:
            topic = topic_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise PipelineError(f"Unable to read topic file '{topic_path}': {exc}") from exc
    if not topic or not topic.strip():
        raise PipelineError("Topic text is empty.")

    LOGGER.info("Generating scene JSON from topic")
    generator = CopilotCLI(config.llm)
    document = None
    durations: list[float] = []
    guidance = ""
    for attempt in range(config.llm.duration_retries + 1):
        try:
            document = generator.generate(topic, guidance=guidance)
        except LLMGenerationError as exc:
            raise PipelineError(str(exc)) from exc
        try:
            durations = calculate_durations(document.scenes, config.text_timing, config.video.fps)
            break
        except TextTimelineError as exc:
            guidance = (
                f"The previous scene text did not meet the readability constraints: {exc} "
                "Rewrite the scenes as short readable on-screen text."
            )
            LOGGER.warning("%s (attempt %s/%s)", guidance, attempt + 1, config.llm.duration_retries + 1)
    else:
        raise PipelineError(f"Unable to generate a readable text timeline: {guidance}")
    if document is None:
        raise PipelineError("Scene generation did not return a document.")
    _write_scene_document(document, config.paths.scene_file)
    LOGGER.info("Saved scene JSON: %s", config.paths.scene_file.resolve())
    if dry_run:
        LOGGER.info("Dry run complete; media generation was skipped.")
        return None

    for path in (
        config.paths.images_dir,
        config.paths.subtitles_dir,
        config.paths.videos_dir,
        config.paths.music_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)

    comfyui = ComfyUIClient(config.comfyui)
    image_paths: list[Path] = []
    for scene in document.scenes:
        image_prompt = scene.image_prompt
        if scene.image_style:
            image_prompt = f"{image_prompt}, style: {scene.image_style}"
        LOGGER.info("Generating image for scene %s", scene.sequence)
        try:
            image_start = time.perf_counter()
            image_path = comfyui.generate_image(
                scene=scene.sequence,
                prompt=image_prompt,
                output_dir=config.paths.images_dir,
            )
        except ComfyUIError as exc:
            LOGGER.error("Image generation failed for scene %s", scene.sequence)
            raise PipelineError(f"Image generation failed for scene {scene.sequence}: {exc}") from exc
        LOGGER.info(
            "Image scene %s completed in %.2fs",
            scene.sequence,
            time.perf_counter() - image_start,
        )
        image_paths.append(image_path)

    LOGGER.info("Building text-reading timeline")
    timeline_start = time.perf_counter()
    try:
        timeline = build_text_timeline(document.scenes, image_paths, durations)
    except TextTimelineError as exc:
        raise PipelineError(str(exc)) from exc
    total_duration = timeline[-1].end
    LOGGER.info("Text timeline completed in %.2fs", time.perf_counter() - timeline_start)

    overlay_path = config.paths.subtitles_dir / "overlay.srt"
    try:
        write_overlay_srt(timeline, overlay_path)
    except (OSError, ValueError) as exc:
        raise PipelineError(f"Overlay text generation failed: {exc}") from exc
    LOGGER.info("Saved scene text timings: %s", overlay_path.resolve())

    try:
        music_path = select_music(config.paths.music_library_dir)
        if music_path is None:
            style = random.choice(MUSIC_STYLES)
            LOGGER.info(
                "No supported music in %s; generating the %s instrumental",
                config.paths.music_library_dir, style,
            )
            music_path = generate_music(
                total_duration, config.paths.music_dir / "background.wav", style=style
            )
        else:
            LOGGER.info("Selected background music: %s", music_path.resolve())
    except (OSError, ValueError) as exc:
        raise PipelineError(f"Unable to select or generate background music: {exc}") from exc

    video_path = config.paths.videos_dir / f"tiktok_{_slugify(document.title)}.mp4"
    renderer = FFmpegRenderer(config.video)
    render_start = time.perf_counter()
    try:
        renderer.render_music_video(timeline, music_path, overlay_path, video_path)
    except VideoRenderError as exc:
        raise PipelineError(str(exc)) from exc
    LOGGER.info("Video rendering completed in %.2fs", time.perf_counter() - render_start)

    LOGGER.info(
        "Generation complete: %s (%.2fs, %s scenes)",
        video_path,
        total_duration,
        len(timeline),
    )
    print(f"Video ready for human review: {video_path.resolve()}")
    print(f"Duration: {total_duration:.2f} seconds")
    print("Publishing is not automated; review and upload manually.")
    return video_path.resolve()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a music-backed text-and-image TikTok video from a technical topic."
    )
    parser.add_argument("--content", type=Path, help="Path to a plain-text topic file.")
    parser.add_argument("--topic", help="Topic text (alternative to --content).")
    parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "config.yaml")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate and validate scene JSON without generating media.",
    )
    args = parser.parse_args(argv)
    if args.content and args.topic:
        parser.error("--content and --topic cannot be used together.")
    return args


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        config = load_config(args.config)
        run_pipeline(config, content_path=args.content, topic=args.topic, dry_run=args.dry_run)
    except (ConfigurationError, PipelineError) as exc:
        LOGGER.error("%s", exc)
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        LOGGER.exception("Unexpected pipeline failure")
        print(f"Unexpected error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
