from __future__ import annotations

import textwrap
import math
from pathlib import Path
from typing import Sequence

from .config import TextTimingConfig
from .models import Scene, TextTimelineEntry


class TextTimelineError(ValueError):
    """Raised when scene text cannot be shown readably in the target duration."""


def calculate_durations(
    scenes: Sequence[Scene], config: TextTimingConfig, fps: int = 30
) -> list[float]:
    if not scenes:
        raise TextTimelineError("At least one text scene is required.")
    if fps <= 0:
        raise TextTimelineError("Video frame rate must be positive.")
    durations = []
    for scene in scenes:
        text = " ".join(scene.overlay_text.split())
        words = text.split()
        if not text or len(text) > 120 or len(words) > 24:
            raise TextTimelineError(
                f"Scene {scene.sequence} overlay must contain 1-24 words and at most 120 characters."
            )
        if len(textwrap.wrap(text, width=36)) > 4:
            raise TextTimelineError(
                f"Scene {scene.sequence} overlay exceeds four lines of 36 characters."
            )
        durations.append(max(float(config.minimum_scene_seconds), len(words) * 60 / config.words_per_minute))
    frames = [math.ceil(duration * fps) for duration in durations]
    total_frames = sum(frames)
    if total_frames > 90 * fps:
        raise TextTimelineError(
            f"Text needs at least {total_frames / fps:.1f} seconds at the configured reading speed; "
            "shorten the text or reduce the number of scenes."
        )
    extra_frames = max(0, config.target_seconds * fps - total_frames)
    if extra_frames:
        allocations = [extra_frames * value / total_frames for value in frames]
        whole = [math.floor(value) for value in allocations]
        remainder = extra_frames - sum(whole)
        order = sorted(range(len(frames)), key=lambda index: allocations[index] - whole[index], reverse=True)
        for index in order[:remainder]:
            whole[index] += 1
        frames = [base + extra for base, extra in zip(frames, whole)]
    return [count / fps for count in frames]


def build_text_timeline(
    scenes: Sequence[Scene], images: Sequence[Path], durations: Sequence[float]
) -> list[TextTimelineEntry]:
    if not scenes or len(scenes) != len(images) or len(scenes) != len(durations):
        raise TextTimelineError("Every scene requires exactly one image and duration.")
    timeline = []
    start = 0.0
    for scene, image, duration in zip(scenes, images, durations):
        if not image.is_file():
            raise TextTimelineError(f"Image for scene {scene.sequence} does not exist: {image}")
        if duration <= 0:
            raise TextTimelineError(f"Scene {scene.sequence} duration must be positive.")
        timeline.append(
            TextTimelineEntry(
                scene=scene.sequence,
                start=start,
                end=start + duration,
                image_path=str(image.resolve()),
                overlay_text="\n".join(textwrap.wrap(" ".join(scene.overlay_text.split()), width=36)),
            )
        )
        start += duration
    return timeline
