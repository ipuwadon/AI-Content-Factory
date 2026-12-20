from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


class ConfigurationError(ValueError):
    """Raised when application configuration is missing or invalid."""


PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class PathsConfig:
    topic_file: Path
    scene_file: Path
    images_dir: Path
    voices_dir: Path
    subtitles_dir: Path
    videos_dir: Path
    music_dir: Path
    music_library_dir: Path


@dataclass(frozen=True)
class LLMConfig:
    command: str
    model: str
    timeout_seconds: int
    retries: int
    duration_retries: int
    available_tools: tuple[str, ...]
    extra_args: tuple[str, ...]


@dataclass(frozen=True)
class TTSConfig:
    provider: str
    voice: str
    rate: str
    model: str
    whisper_model: str
    timeout_seconds: int
    retries: int


@dataclass(frozen=True)
class ComfyUIConfig:
    base_url: str
    workflow_path: Path
    positive_prompt_node: str
    negative_prompt_node: str
    save_image_node: str
    seed_node: str
    seed_input: str
    randomize_seed: bool
    latent_size_node: str
    width_input: str
    height_input: str
    image_width: int
    image_height: int
    negative_prompt: str
    timeout_seconds: int
    poll_interval_seconds: float
    retries: int


@dataclass(frozen=True)
class VideoConfig:
    width: int
    height: int
    fps: int
    motion: str
    crf: int


@dataclass(frozen=True)
class TextTimingConfig:
    words_per_minute: int
    minimum_scene_seconds: int
    target_seconds: int


@dataclass(frozen=True)
class SubtitleConfig:
    max_chars_per_line: int
    max_lines_per_cue: int


@dataclass(frozen=True)
class LoggingConfig:
    level: str
    file: Path


@dataclass(frozen=True)
class AppConfig:
    paths: PathsConfig
    llm: LLMConfig
    tts: TTSConfig
    comfyui: ComfyUIConfig
    video: VideoConfig
    text_timing: TextTimingConfig
    subtitles: SubtitleConfig
    logging: LoggingConfig


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ConfigurationError(f"Configuration section '{name}' must be an object.")
    return value


def _path(value: Any, name: str, root: Path) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"Configuration value '{name}' must be a non-empty path.")
    expanded = Path(os.path.expandvars(value.strip())).expanduser()
    return expanded if expanded.is_absolute() else (root / expanded).resolve()


def _integer(section: dict[str, Any], key: str, default: int, minimum: int = 1) -> int:
    value = section.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigurationError(f"Configuration value '{key}' must be an integer >= {minimum}.")
    return value


def _text(section: dict[str, Any], key: str, default: str) -> str:
    value = section.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"Configuration value '{key}' must be a non-empty string.")
    return value.strip()


def _optional_text(section: dict[str, Any], key: str, default: str) -> str:
    value = section.get(key, default)
    if not isinstance(value, str):
        raise ConfigurationError(f"Configuration value '{key}' must be a string.")
    return value.strip()


def load_config(config_path: Path) -> AppConfig:
    config_path = config_path.expanduser().resolve()
    try:
        with config_path.open("r", encoding="utf-8") as stream:
            raw = yaml.safe_load(stream) or {}
    except OSError as exc:
        raise ConfigurationError(f"Unable to read config file '{config_path}': {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"Invalid YAML in '{config_path}': {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigurationError("Configuration root must be a YAML mapping.")

    root = config_path.parent if config_path.parent != PROJECT_ROOT else PROJECT_ROOT
    paths = _section(raw, "paths")
    llm = _section(raw, "llm")
    tts = _section(raw, "tts")
    comfyui = _section(raw, "comfyui")
    video = _section(raw, "video")
    text_timing = _section(raw, "text_timing")
    subtitles = _section(raw, "subtitles")
    logging = _section(raw, "logging")

    motion = _text(video, "motion", "zoom_in")
    if motion not in {"zoom_in", "zoom_out", "pan_left", "pan_right"}:
        raise ConfigurationError(
            "Video motion must be one of zoom_in, zoom_out, pan_left, or pan_right."
        )
    provider = _text(tts, "provider", "edge").lower()
    if provider not in {"edge", "azure", "openai"}:
        raise ConfigurationError("TTS provider must be one of edge, azure, or openai.")
    default_voice = "alloy" if provider == "openai" else "en-US-AriaNeural"
    poll_interval = comfyui.get("poll_interval_seconds", 2.0)
    if (
        isinstance(poll_interval, bool)
        or not isinstance(poll_interval, (int, float))
        or not math.isfinite(float(poll_interval))
        or poll_interval <= 0
    ):
        raise ConfigurationError("ComfyUI poll_interval_seconds must be a positive number.")

    base_url = _text(comfyui, "base_url", "http://127.0.0.1:8188").rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise ConfigurationError("ComfyUI base_url must use http:// or https://.")

    raw_extra_args = llm.get("extra_args", [])
    if not isinstance(raw_extra_args, list) or not all(
        isinstance(argument, str) and argument.strip() for argument in raw_extra_args
    ):
        raise ConfigurationError("Configuration value 'llm.extra_args' must be a list of strings.")
    raw_available_tools = llm.get("available_tools", ["view"])
    if not isinstance(raw_available_tools, list) or not all(
        isinstance(tool, str) and tool.strip() for tool in raw_available_tools
    ):
        raise ConfigurationError(
            "Configuration value 'llm.available_tools' must be a list of tool names."
        )
    if not raw_available_tools:
        raise ConfigurationError(
            "Configuration value 'llm.available_tools' must contain at least one tool."
        )
    randomize_seed = comfyui.get("randomize_seed", True)
    if not isinstance(randomize_seed, bool):
        raise ConfigurationError("Configuration value 'comfyui.randomize_seed' must be a boolean.")
    target_seconds = _integer(text_timing, "target_seconds", 75)
    if not 60 <= target_seconds <= 90:
        raise ConfigurationError("text_timing.target_seconds must be between 60 and 90.")

    return AppConfig(
        paths=PathsConfig(
            topic_file=_path(paths.get("topic_file", "content/topic.txt"), "paths.topic_file", root),
            scene_file=_path(paths.get("scene_file", "content/scene.json"), "paths.scene_file", root),
            images_dir=_path(paths.get("images_dir", "generated/images"), "paths.images_dir", root),
            voices_dir=_path(paths.get("voices_dir", "generated/voices"), "paths.voices_dir", root),
            subtitles_dir=_path(
                paths.get("subtitles_dir", "generated/subtitles"), "paths.subtitles_dir", root
            ),
            videos_dir=_path(paths.get("videos_dir", "generated/videos"), "paths.videos_dir", root),
            music_dir=_path(paths.get("music_dir", "generated/music"), "paths.music_dir", root),
            music_library_dir=_path(
                paths.get("music_library_dir", "content/music"), "paths.music_library_dir", root
            ),
        ),
        llm=LLMConfig(
            command=_text(llm, "command", "copilot"),
            model=_text(llm, "model", "auto"),
            timeout_seconds=_integer(llm, "timeout_seconds", 240),
            retries=_integer(llm, "retries", 2, minimum=0),
            duration_retries=_integer(llm, "duration_retries", 1, minimum=0),
            available_tools=tuple(raw_available_tools),
            extra_args=tuple(raw_extra_args),
        ),
        tts=TTSConfig(
            provider=provider,
            voice=_text(tts, "voice", default_voice),
            rate=_text(tts, "rate", "+0%"),
            model=_text(tts, "model", "gpt-4o-mini-tts"),
            whisper_model=_text(tts, "whisper_model", "tiny"),
            timeout_seconds=_integer(tts, "timeout_seconds", 90),
            retries=_integer(tts, "retries", 2, minimum=0),
        ),
        comfyui=ComfyUIConfig(
            base_url=base_url,
            workflow_path=_path(
                comfyui.get("workflow_path", r"C:\Users\LEGION\AI-Content-Factory\workflows\Generate-Image-from-Prompt.json"),
                "comfyui.workflow_path",
                root,
            ),
            positive_prompt_node=_text(comfyui, "positive_prompt_node", "2"),
            negative_prompt_node=_text(comfyui, "negative_prompt_node", "7"),
            save_image_node=_text(comfyui, "save_image_node", "6"),
            seed_node=_optional_text(comfyui, "seed_node", "4"),
            seed_input=_optional_text(comfyui, "seed_input", "seed"),
            randomize_seed=randomize_seed,
            latent_size_node=_optional_text(comfyui, "latent_size_node", "3"),
            width_input=_optional_text(comfyui, "width_input", "width"),
            height_input=_optional_text(comfyui, "height_input", "height"),
            image_width=_integer(comfyui, "image_width", 512),
            image_height=_integer(comfyui, "image_height", 512),
            negative_prompt=_text(
                comfyui,
                "negative_prompt",
                "low quality, blurry, bad anatomy, text, watermark",
            ),
            timeout_seconds=_integer(comfyui, "timeout_seconds", 600),
            poll_interval_seconds=float(poll_interval),
            retries=_integer(comfyui, "retries", 2, minimum=0),
        ),
        video=VideoConfig(
            width=_integer(video, "width", 1080),
            height=_integer(video, "height", 1920),
            fps=_integer(video, "fps", 30),
            motion=motion,
            crf=_integer(video, "crf", 20, minimum=0),
        ),
        text_timing=TextTimingConfig(
            words_per_minute=_integer(text_timing, "words_per_minute", 120),
            minimum_scene_seconds=_integer(text_timing, "minimum_scene_seconds", 4),
            target_seconds=target_seconds,
        ),
        subtitles=SubtitleConfig(
            max_chars_per_line=_integer(subtitles, "max_chars_per_line", 38),
            max_lines_per_cue=_integer(subtitles, "max_lines_per_cue", 2),
        ),
        logging=LoggingConfig(
            level=_text(logging, "level", "INFO").upper(),
            file=_path(logging.get("file", "generated/logs/run.log"), "logging.file", root),
        ),
    )
