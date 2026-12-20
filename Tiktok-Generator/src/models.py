from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class SceneValidationError(ValueError):
    """Raised when generated scene data does not match the project schema."""


@dataclass(frozen=True)
class Scene:
    sequence: int
    voice: str
    overlay_text: str
    image_prompt: str
    image_style: str = ""

    @classmethod
    def from_dict(cls, value: Any) -> Scene:
        if not isinstance(value, dict):
            raise SceneValidationError("Each scene must be a JSON object.")

        sequence = value.get("sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1:
            raise SceneValidationError("Scene sequence must be a positive integer.")

        required = ("overlay_text", "image_prompt")
        fields: dict[str, str] = {}
        for field in required:
            field_value = value.get(field)
            if not isinstance(field_value, str) or not field_value.strip():
                raise SceneValidationError(f"Scene {sequence} requires non-empty '{field}'.")
            fields[field] = field_value.strip()

        style = value.get("image_style", "")
        if not isinstance(style, str):
            raise SceneValidationError(f"Scene {sequence} image_style must be a string.")

        voice = value.get("voice", "")
        if not isinstance(voice, str) or ("voice" in value and not voice.strip()):
            raise SceneValidationError(f"Scene {sequence} voice must be a non-empty string when present.")

        return cls(
            sequence=sequence,
            voice=voice.strip(),
            overlay_text=fields["overlay_text"],
            image_prompt=fields["image_prompt"],
            image_style=style.strip(),
        )


@dataclass(frozen=True)
class SceneDocument:
    title: str
    hook: str
    duration: float
    scenes: tuple[Scene, ...]

    @classmethod
    def from_dict(cls, value: Any) -> SceneDocument:
        if not isinstance(value, dict):
            raise SceneValidationError("Scene document must be a JSON object.")

        title = value.get("title")
        hook = value.get("hook")
        duration = value.get("duration")
        raw_scenes = value.get("scenes")

        if not isinstance(title, str) or not title.strip():
            raise SceneValidationError("Scene document requires a non-empty title.")
        if not isinstance(hook, str) or not hook.strip():
            raise SceneValidationError("Scene document requires a non-empty hook.")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            raise SceneValidationError("Scene document duration must be a number.")
        if not math.isfinite(float(duration)) or float(duration) <= 0:
            raise SceneValidationError("Scene document duration must be greater than zero.")
        if not isinstance(raw_scenes, list) or not raw_scenes:
            raise SceneValidationError("Scene document requires at least one scene.")

        scenes = tuple(Scene.from_dict(item) for item in raw_scenes)
        sequences = [scene.sequence for scene in scenes]
        if sequences != list(range(1, len(scenes) + 1)):
            raise SceneValidationError("Scene sequences must be unique and ordered from 1.")

        return cls(
            title=title.strip(),
            hook=hook.strip(),
            duration=float(duration),
            scenes=scenes,
        )

    @classmethod
    def from_json(cls, text: str) -> SceneDocument:
        candidate = text.strip()
        fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", candidate, re.IGNORECASE | re.DOTALL)
        if fenced:
            candidate = fenced.group(1)
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise SceneValidationError(f"LLM response is not valid JSON: {exc}") from exc
        return cls.from_dict(payload)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "hook": self.hook,
            "duration": self.duration,
            "scenes": [
                {
                    "sequence": scene.sequence,
                    "overlay_text": scene.overlay_text,
                    "image_prompt": scene.image_prompt,
                    "image_style": scene.image_style,
                    **({"voice": scene.voice} if scene.voice else {}),
                }
                for scene in self.scenes
            ],
        }


@dataclass(frozen=True)
class WordTiming:
    start: float
    end: float
    text: str

    def __post_init__(self) -> None:
        if not math.isfinite(self.start) or not math.isfinite(self.end):
            raise ValueError("Word timing values must be finite.")
        if self.start < 0 or self.end <= self.start:
            raise ValueError("Word timing must have a non-negative start and a later end.")
        if not self.text.strip():
            raise ValueError("Word timing text must not be empty.")


@dataclass(frozen=True)
class SpeechResult:
    audio_path: Path
    word_timings: tuple[WordTiming, ...]


@dataclass(frozen=True)
class TimelineEntry:
    scene: int
    start: float
    end: float
    image_path: str
    audio_path: str
    voice_text: str
    overlay_text: str
    word_timings: tuple[WordTiming, ...]

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class TextTimelineEntry:
    scene: int
    start: float
    end: float
    image_path: str
    overlay_text: str

    @property
    def duration(self) -> float:
        return self.end - self.start
