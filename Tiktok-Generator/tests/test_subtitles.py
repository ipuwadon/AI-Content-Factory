import unittest

from src.models import TimelineEntry, WordTiming
from src.subtitle_generator import (
    build_overlay_cues,
    build_scene_cues,
    build_subtitle_cues,
    render_srt,
)


class SubtitleTests(unittest.TestCase):
    def test_builds_punctuated_cues_and_wraps_long_lines(self):
        timings = [
            WordTiming(0.0, 0.2, "EXISTS"),
            WordTiming(0.2, 0.4, "checks"),
            WordTiming(0.4, 0.6, "for"),
            WordTiming(0.6, 0.9, "matching"),
            WordTiming(0.9, 1.2, "rows."),
            WordTiming(1.3, 1.6, "IN"),
            WordTiming(1.6, 2.0, "compares"),
            WordTiming(2.0, 2.2, "values."),
        ]
        cues = build_scene_cues(
            timings,
            scene_start=4.0,
            scene_duration=2.5,
            max_chars_per_line=13,
            max_lines_per_cue=2,
        )
        self.assertEqual(len(cues), 3)
        self.assertEqual(cues[0].start, 4.0)
        self.assertEqual(cues[-1].end, 6.2)
        self.assertTrue(all(len(line) <= 13 for cue in cues for line in cue.text.splitlines()))

    def test_global_srt_shifts_cues_by_scene_start(self):
        entry = TimelineEntry(
            scene=2,
            start=5.0,
            end=7.0,
            image_path="image.png",
            audio_path="audio.mp3",
            voice_text="Hello world.",
            overlay_text="Hello",
            word_timings=(WordTiming(0.1, 0.4, "Hello"), WordTiming(0.4, 0.8, "world.")),
        )
        cues = build_subtitle_cues([entry])
        srt = render_srt(cues)
        self.assertIn("00:00:05,100 --> 00:00:05,800", srt)
        self.assertIn("Hello world.", srt)

    def test_clamps_word_timings_to_measured_duration(self):
        timings = [WordTiming(0.8, 1.2, "late")]
        cues = build_scene_cues(timings, scene_start=0, scene_duration=1.0)
        self.assertEqual(cues[0].end, 1.0)

    def test_overlay_cue_spans_scene_duration(self):
        entry = TimelineEntry(
            scene=1,
            start=2.0,
            end=5.0,
            image_path="image.png",
            audio_path="audio.mp3",
            voice_text="Hello.",
            overlay_text="SQL result",
            word_timings=(WordTiming(0.0, 0.5, "Hello."),),
        )
        self.assertEqual(
            build_overlay_cues([entry])[0].text,
            "SQL result",
        )
        self.assertEqual(build_overlay_cues([entry])[0].end, 5.0)


if __name__ == "__main__":
    unittest.main()
