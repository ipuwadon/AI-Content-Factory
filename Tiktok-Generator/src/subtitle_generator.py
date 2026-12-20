from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from .models import TextTimelineEntry, TimelineEntry, WordTiming


@dataclass(frozen=True)
class SubtitleCue:
    start: float
    end: float
    text: str


def _wrap_words(words: Sequence[str], max_chars: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > max_chars:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _ends_sentence(word: str) -> bool:
    return word.rstrip("\"')]}").endswith((".", "!", "?"))


def build_scene_cues(
    timings: Sequence[WordTiming],
    scene_start: float,
    scene_duration: float,
    max_chars_per_line: int = 38,
    max_lines_per_cue: int = 2,
) -> list[SubtitleCue]:
    if max_chars_per_line < 1 or max_lines_per_cue < 1:
        raise ValueError("Subtitle line and cue limits must be positive.")
    valid: list[WordTiming] = []
    for timing in timings:
        start = min(max(timing.start, 0.0), scene_duration)
        end = min(max(timing.end, start), scene_duration)
        if end > start:
            valid.append(WordTiming(start=start, end=end, text=timing.text))

    cues: list[SubtitleCue] = []
    group: list[WordTiming] = []

    def flush() -> None:
        if not group:
            return
        lines = _wrap_words([item.text for item in group], max_chars_per_line)
        cues.append(
            SubtitleCue(
                start=scene_start + group[0].start,
                end=scene_start + group[-1].end,
                text="\n".join(lines),
            )
        )
        group.clear()

    for timing in valid:
        candidate = [*group, timing]
        candidate_lines = _wrap_words([item.text for item in candidate], max_chars_per_line)
        if group and len(candidate_lines) > max_lines_per_cue:
            flush()
        group.append(timing)
        if _ends_sentence(timing.text):
            flush()
    flush()
    return cues


def _srt_timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02},{milliseconds:03}"


def build_subtitle_cues(
    timeline: Sequence[TimelineEntry],
    max_chars_per_line: int = 38,
    max_lines_per_cue: int = 2,
) -> list[SubtitleCue]:
    cues: list[SubtitleCue] = []
    for entry in timeline:
        cues.extend(
            build_scene_cues(
                entry.word_timings,
                scene_start=entry.start,
                scene_duration=entry.duration,
                max_chars_per_line=max_chars_per_line,
                max_lines_per_cue=max_lines_per_cue,
            )
        )
    return cues


def build_overlay_cues(timeline: Sequence[TimelineEntry | TextTimelineEntry]) -> list[SubtitleCue]:
    cues = []
    for entry in timeline:
        text = entry.overlay_text.strip()
        if text and entry.end > entry.start:
            cues.append(SubtitleCue(start=entry.start, end=entry.end, text=text))
    return cues


def render_srt(cues: Iterable[SubtitleCue]) -> str:
    blocks = []
    for index, cue in enumerate(cues, start=1):
        if cue.end <= cue.start:
            continue
        blocks.append(
            f"{index}\n{_srt_timestamp(cue.start)} --> {_srt_timestamp(cue.end)}\n{cue.text}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def write_srt(
    timeline: Sequence[TimelineEntry],
    output_path: Path,
    max_chars_per_line: int = 38,
    max_lines_per_cue: int = 2,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cues = build_subtitle_cues(
        timeline,
        max_chars_per_line=max_chars_per_line,
        max_lines_per_cue=max_lines_per_cue,
    )
    if not cues:
        raise ValueError("No subtitle cues were generated from speech timestamps.")
    output_path.write_text(render_srt(cues), encoding="utf-8")
    return output_path.resolve()


def write_overlay_srt(
    timeline: Sequence[TimelineEntry | TextTimelineEntry], output_path: Path
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cues = build_overlay_cues(timeline)
    if not cues:
        raise ValueError("No overlay text was found in the video timeline.")
    output_path.write_text(render_srt(cues), encoding="utf-8")
    return output_path.resolve()
