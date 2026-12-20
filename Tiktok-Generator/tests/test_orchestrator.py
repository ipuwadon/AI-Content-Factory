import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.models import SceneDocument, SpeechResult, WordTiming
from src.orchestrator import PipelineError, _generate_narration, _slugify


DOCUMENT = SceneDocument.from_dict(
    {
        "title": "Topic",
        "hook": "A clear hook.",
        "duration": 75,
        "scenes": [
            {
                "sequence": 1,
                "voice": "A narrated scene.",
                "overlay_text": "Topic",
                "image_prompt": "A technical illustration.",
            }
        ],
    }
)


class FakeSceneGenerator:
    def __init__(self):
        self.guidance = []

    def generate(self, topic, guidance=""):
        self.guidance.append(guidance)
        return DOCUMENT


class FakeVoiceProvider:
    def __init__(self):
        self.calls = 0

    def generate(self, text, output_path):
        self.calls += 1
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"mock audio")
        return SpeechResult(output_path.resolve(), (WordTiming(0.0, 0.5, "spoken."),))


class NarrationDurationTests(unittest.TestCase):
    def test_title_slug_is_safe_for_output_filename(self):
        self.assertEqual(_slugify("../EXISTS vs IN!"), "exists_vs_in")
        self.assertEqual(_slugify("???"), "tiktok_video")

    def test_regenerates_out_of_range_audio_and_accepts_measured_target(self):
        generator = FakeSceneGenerator()
        voice_provider = FakeVoiceProvider()
        with tempfile.TemporaryDirectory() as temporary_directory:
            with patch(
                "src.orchestrator.probe_audio_duration",
                side_effect=[45.0, 75.0],
            ):
                document, audio_paths, timings, duration = _generate_narration(
                    generator,
                    "Test topic",
                    voice_provider,
                    Path(temporary_directory),
                    Path(temporary_directory) / "scene.json",
                    duration_retries=1,
                )

        self.assertIs(document, DOCUMENT)
        self.assertEqual(duration, 75.0)
        self.assertEqual(len(audio_paths), 1)
        self.assertTrue(audio_paths[0].is_absolute())
        self.assertEqual(timings[0][0].text, "spoken.")
        self.assertIn("45.00 seconds", generator.guidance[1])
        self.assertEqual(voice_provider.calls, 2)

    def test_fails_explicitly_when_retry_is_still_outside_target(self):
        generator = FakeSceneGenerator()
        with tempfile.TemporaryDirectory() as temporary_directory:
            with patch(
                "src.orchestrator.probe_audio_duration",
                side_effect=[45.0, 45.0],
            ):
                with self.assertRaisesRegex(PipelineError, "expected 60-90 seconds"):
                    _generate_narration(
                        generator,
                        "Test topic",
                        FakeVoiceProvider(),
                        Path(temporary_directory),
                        Path(temporary_directory) / "scene.json",
                        duration_retries=1,
                    )


if __name__ == "__main__":
    unittest.main()
