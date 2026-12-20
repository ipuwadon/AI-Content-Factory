import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.models import Scene, WordTiming
from src.timeline_builder import build_timeline


class TimelineTests(unittest.TestCase):
    def test_builds_timeline_from_audio_probe_results(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            audio_paths = [root / "one.mp3", root / "two.mp3"]
            image_paths = [root / "one.png", root / "two.png"]
            for path in [*audio_paths, *image_paths]:
                path.write_bytes(b"test")
            scenes = [
                Scene(index, f"voice {index}", f"overlay {index}", f"prompt {index}")
                for index in (1, 2)
            ]
            timings = [
                [WordTiming(0.0, 0.5, "one.")],
                [WordTiming(0.0, 0.75, "two.")],
            ]
            with patch("src.timeline_builder.probe_audio_duration", side_effect=[2.5, 3.25]):
                timeline = build_timeline(scenes, audio_paths, image_paths, timings)
            self.assertEqual(timeline[0].start, 0)
            self.assertEqual(timeline[0].end, 2.5)
            self.assertEqual(timeline[1].start, 2.5)
            self.assertEqual(timeline[1].end, 5.75)


if __name__ == "__main__":
    unittest.main()
