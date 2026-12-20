from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path
from typing import Sequence

from .models import Scene, TimelineEntry, WordTiming


class TimelineError(RuntimeError):
    """Raised when generated assets cannot be placed on a valid timeline."""


def probe_audio_duration(audio_path: Path, ffprobe: str = "ffprobe") -> float:
    executable = shutil.which(ffprobe)
    if executable is None:
        raise TimelineError(f"FFprobe executable '{ffprobe}' was not found on PATH.")
    if not audio_path.is_file():
        raise TimelineError(f"Audio file does not exist: {audio_path}")

    try:
        result = subprocess.run(
            [
                executable,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TimelineError(f"Unable to probe audio file '{audio_path}': {exc}") from exc
    if result.returncode != 0:
        raise TimelineError(
            f"FFprobe failed for '{audio_path}': {result.stderr.strip() or 'unknown error'}"
        )

    try:
        duration = float(json.loads(result.stdout)["format"]["duration"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise TimelineError(f"FFprobe returned invalid duration for '{audio_path}'.") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise TimelineError(f"Audio duration must be positive for '{audio_path}'.")
    return duration


def build_timeline(
    scenes: Sequence[Scene],
    audio_paths: Sequence[Path],
    image_paths: Sequence[Path],
    word_timings: Sequence[Sequence[WordTiming]],
    ffprobe: str = "ffprobe",
) -> list[TimelineEntry]:
    expected_count = len(scenes)
    if not expected_count or not (
        len(audio_paths) == len(image_paths) == len(word_timings) == expected_count
    ):
        raise TimelineError("Every scene must have exactly one audio, image, and timing result.")

    timeline: list[TimelineEntry] = []
    current_time = 0.0
    for index, scene in enumerate(scenes):
        audio_path = audio_paths[index].resolve()
        image_path = image_paths[index].resolve()
        if not image_path.is_file():
            raise TimelineError(f"Image file does not exist for scene {scene.sequence}: {image_path}")
        if not word_timings[index]:
            raise TimelineError(f"No subtitle word timings were generated for scene {scene.sequence}.")

        duration = probe_audio_duration(audio_path, ffprobe=ffprobe)
        timeline.append(
            TimelineEntry(
                scene=scene.sequence,
                start=current_time,
                end=current_time + duration,
                image_path=str(image_path),
                audio_path=str(audio_path),
                voice_text=scene.voice,
                overlay_text=scene.overlay_text,
                word_timings=tuple(word_timings[index]),
            )
        )
        current_time += duration
    return timeline
