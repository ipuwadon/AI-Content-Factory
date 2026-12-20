from __future__ import annotations

import math
import os
import random
import wave
from array import array
from pathlib import Path


MUSIC_STYLES = ("original", "calm", "upbeat")


def select_music(library_dir: Path) -> Path | None:
    """Choose one supported audio file, or return None for an empty or missing library."""
    try:
        candidates = sorted(
            path for path in library_dir.iterdir()
            if path.suffix.lower() in {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
            and path.is_file()
        )
    except FileNotFoundError:
        return None
    return random.choice(candidates) if candidates else None


def generate_music(duration: float, output_path: Path, style: str = "original") -> Path:
    """Synthesize an original, repeating instrumental bed without external samples."""
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Music duration must be finite and positive.")
    if style not in MUSIC_STYLES:
        raise ValueError(f"Unknown music style '{style}'; expected one of {', '.join(MUSIC_STYLES)}.")
    sample_rate = 22050
    if style == "original":
        beat_samples = sample_rate // 2
        chords = (
            (261.63, 329.63, 392.00),
            (220.00, 261.63, 329.63),
            (174.61, 220.00, 261.63),
            (196.00, 246.94, 293.66),
        )
        pad_volume, pluck_volume, bass_volume, kick_volume = 0.12, 0.10, 0.12, 0.16
    elif style == "calm":
        beat_samples = sample_rate * 3 // 4
        chords = (
            (220.00, 261.63, 329.63),
            (174.61, 220.00, 261.63),
            (261.63, 329.63, 392.00),
            (196.00, 246.94, 293.66),
        )
        pad_volume, pluck_volume, bass_volume, kick_volume = 0.18, 0.06, 0.08, 0.04
    else:
        beat_samples = sample_rate * 5 // 12
        chords = (
            (261.63, 329.63, 392.00),
            (196.00, 246.94, 293.66),
            (220.00, 261.63, 329.63),
            (174.61, 220.00, 261.63),
        )
        pad_volume, pluck_volume, bass_volume, kick_volume = 0.08, 0.14, 0.12, 0.20
    loop = array("h")
    for i in range(beat_samples * 16):
        beat = i // beat_samples
        within_beat = (i % beat_samples) / sample_rate
        chord = chords[beat // 4]
        t = i / sample_rate
        pad = sum(math.sin(2 * math.pi * freq * t) for freq in chord) / 3
        note = chord[beat % 3] * 2
        pluck = math.sin(2 * math.pi * note * t) * math.exp(-within_beat * 5)
        bass = math.sin(2 * math.pi * chord[0] * t / 2)
        kick = math.sin(2 * math.pi * (55 * within_beat - 30 * within_beat**2)) * math.exp(-within_beat * 16)
        sample = pad_volume * pad + pluck_volume * pluck + bass_volume * bass + kick_volume * kick
        loop.append(int(max(-1.0, min(1.0, sample)) * 32767))

    if os.sys.byteorder != "little":
        loop.byteswap()
    loop_bytes = loop.tobytes()
    remaining = round(duration * sample_rate)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_name(f".{output_path.stem}.partial.wav")
    try:
        with wave.open(str(temporary_path), "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(sample_rate)
            while remaining:
                count = min(remaining, len(loop))
                stream.writeframesraw(loop_bytes[: count * 2])
                remaining -= count
        os.replace(temporary_path, output_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()
    return output_path.resolve()
