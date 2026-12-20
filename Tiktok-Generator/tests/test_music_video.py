import shutil
import subprocess
import tempfile
import unittest
import wave
from array import array
from dataclasses import replace
from pathlib import Path
from unittest.mock import call, patch

from src.config import PROJECT_ROOT, TextTimingConfig, VideoConfig, load_config
from src.models import Scene, SceneDocument
from src.music_generator import MUSIC_STYLES, generate_music, select_music
from src.orchestrator import run_pipeline
from src.subtitle_generator import write_overlay_srt
from src.text_timeline import TextTimelineError, build_text_timeline, calculate_durations
from src.video_renderer import FFmpegRenderer


class TextTimingTests(unittest.TestCase):
    def setUp(self):
        self.config = TextTimingConfig(120, 4, 75)
        self.scenes = [
            Scene(1, "", "EXISTS checks whether a matching row exists.", "database"),
            Scene(2, "", "IN compares values against a list.", "list"),
        ]

    def test_scales_short_scenes_without_speeding_up_reading(self):
        durations = calculate_durations(self.scenes, self.config)
        self.assertAlmostEqual(sum(durations), 75)
        self.assertTrue(all(d >= 4 for d in durations))

    def test_rejects_long_overlay(self):
        with self.assertRaisesRegex(TextTimelineError, "at most 120"):
            calculate_durations([Scene(1, "", "word " * 25, "image")], self.config)

    def test_fails_when_reading_time_exceeds_90_seconds(self):
        scenes = [Scene(i + 1, "", "short text", "image") for i in range(23)]
        with self.assertRaisesRegex(TextTimelineError, "at least 92.0"):
            calculate_durations(scenes, self.config)

    def test_timeline_preserves_text_and_scene_boundaries(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "image.png"
            image.write_bytes(b"image")
            timeline = build_text_timeline(self.scenes, [image, image], [4.0, 5.0])
            self.assertEqual(timeline[1].start, 4.0)
            self.assertEqual(timeline[-1].end, 9.0)
            overlay = write_overlay_srt(timeline, Path(folder) / "overlay.srt")
            self.assertIn("IN compares values", overlay.read_text(encoding="utf-8"))


class MusicTests(unittest.TestCase):
    def test_selects_from_supported_files_and_handles_empty_library(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertIsNone(select_music(root / "missing"))
            (root / "notes.txt").write_text("not music", encoding="utf-8")
            self.assertIsNone(select_music(root))
            first = root / "background1.mp3"
            second = root / "background2.WAV"
            first.touch()
            second.touch()
            (root / "directory.flac").mkdir()
            with patch("src.music_generator.random.choice", return_value=second) as choose:
                self.assertEqual(select_music(root), second)
            self.assertEqual(choose.call_args.args[0], [first, second])

    def test_invalid_library_is_not_treated_as_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            library = Path(folder) / "not_a_directory"
            library.touch()
            with self.assertRaises(NotADirectoryError):
                select_music(library)

    def test_music_is_non_silent_and_correct_duration(self):
        with tempfile.TemporaryDirectory() as folder:
            samples = {}
            for style in MUSIC_STYLES:
                music = generate_music(1.25, Path(folder) / f"{style}.wav", style=style)
                with wave.open(str(music), "rb") as audio:
                    self.assertAlmostEqual(
                        audio.getnframes() / audio.getframerate(),
                        1.25,
                        delta=1 / audio.getframerate(),
                    )
                    samples[style] = audio.readframes(audio.getnframes())
                    self.assertNotEqual(set(samples[style]), {0})
            self.assertEqual(len(set(samples.values())), 3)
            default = generate_music(1.25, Path(folder) / "default.wav")
            with wave.open(str(default), "rb") as audio:
                self.assertEqual(audio.readframes(audio.getnframes()), samples["original"])
            with self.assertRaisesRegex(ValueError, "Unknown music style"):
                generate_music(1.25, Path(folder) / "invalid.wav", style="invalid")


class MusicPipelineTests(unittest.TestCase):
    def test_pipeline_generates_text_images_music_and_calls_music_renderer(self):
        document = SceneDocument.from_dict({
            "title": "Test",
            "hook": "A test hook.",
            "duration": 75,
            "scenes": [
                {
                    "sequence": 1,
                    "overlay_text": "The first fact.",
                    "image_prompt": "first scene visual",
                    "image_style": "blue illustration",
                },
                {
                    "sequence": 2,
                    "overlay_text": "The second fact.",
                    "image_prompt": "second scene visual",
                },
            ],
        })
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = load_config(PROJECT_ROOT / "config.yaml")
            config = replace(
                config,
                paths=replace(
                    config.paths,
                    scene_file=root / "scene.json",
                    images_dir=root / "images",
                    music_dir=root / "music",
                    music_library_dir=root / "library",
                    subtitles_dir=root / "subtitles",
                    videos_dir=root / "videos",
                ),
                logging=replace(config.logging, file=root / "logs" / "run.log"),
            )

            def image_for_scene(scene, prompt, output_dir):
                image = output_dir / f"scene_{scene}.png"
                image.write_bytes(b"image")
                return image

            def render_video(timeline, music_path, overlay_path, output_path):
                self.assertEqual(len(timeline), 2)
                self.assertEqual(timeline[-1].end, 75.0)
                self.assertTrue(music_path.is_file())
                self.assertIn("The second fact.", overlay_path.read_text(encoding="utf-8"))
                output_path.write_bytes(b"video")
                return output_path

            with (
                patch("src.orchestrator._check_prerequisites"),
                patch("src.orchestrator._configure_logging"),
                patch("src.orchestrator.CopilotCLI") as generator,
                patch("src.orchestrator.ComfyUIClient") as comfyui,
                patch("src.orchestrator.FFmpegRenderer") as renderer,
                patch("src.orchestrator.random.choice", return_value="calm") as choose_style,
                patch("src.orchestrator.generate_music", wraps=generate_music) as synthesize,
            ):
                generator.return_value.generate.return_value = document
                comfyui.return_value.generate_image.side_effect = image_for_scene
                renderer.return_value.render_music_video.side_effect = render_video
                result = run_pipeline(config, topic="SQL topic")

            self.assertTrue(result.is_file())
            choose_style.assert_called_once_with(MUSIC_STYLES)
            synthesize.assert_called_once_with(
                75.0, root / "music" / "background.wav", style="calm"
            )
            self.assertEqual(
                comfyui.return_value.generate_image.call_args_list,
                [
                    call(
                        scene=1,
                        prompt="first scene visual, style: blue illustration",
                        output_dir=root / "images",
                    ),
                    call(
                        scene=2,
                        prompt="second scene visual",
                        output_dir=root / "images",
                    ),
                ],
            )
            self.assertTrue((root / "music" / "background.wav").is_file())
            self.assertNotIn('"voice"', (root / "scene.json").read_text(encoding="utf-8"))

    def test_pipeline_uses_selected_library_music_instead_of_generating(self):
        document = SceneDocument.from_dict({
            "title": "Test",
            "hook": "A test hook.",
            "duration": 75,
            "scenes": [
                {"sequence": 1, "overlay_text": "The first fact.", "image_prompt": "first"},
            ],
        })
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            library = root / "library"
            library.mkdir()
            track = library / "background1.mp3"
            track.write_bytes(b"music")
            config = load_config(PROJECT_ROOT / "config.yaml")
            config = replace(
                config,
                paths=replace(
                    config.paths,
                    scene_file=root / "scene.json",
                    images_dir=root / "images",
                    music_dir=root / "music",
                    music_library_dir=library,
                    subtitles_dir=root / "subtitles",
                    videos_dir=root / "videos",
                ),
                logging=replace(config.logging, file=root / "logs" / "run.log"),
            )
            image = root / "image.png"
            image.write_bytes(b"image")
            with (
                patch("src.orchestrator._check_prerequisites"),
                patch("src.orchestrator._configure_logging"),
                patch("src.orchestrator.CopilotCLI") as generator,
                patch("src.orchestrator.ComfyUIClient") as comfyui,
                patch("src.orchestrator.FFmpegRenderer") as renderer,
                patch("src.orchestrator.generate_music") as synthesize,
            ):
                generator.return_value.generate.return_value = document
                comfyui.return_value.generate_image.return_value = image
                run_pipeline(config, topic="SQL topic")

            synthesize.assert_not_called()
            self.assertEqual(renderer.return_value.render_music_video.call_args.args[1], track)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
class MusicRenderTests(unittest.TestCase):
    def test_renders_multiple_text_scenes_with_generated_music(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = root / "image.png"
            subprocess.run(
                [shutil.which("ffmpeg"), "-y", "-v", "error", "-f", "lavfi",
                 "-i", "color=c=blue:s=320x320", "-frames:v", "1", str(image)],
                check=True, capture_output=True,
            )
            scenes = [
                Scene(1, "", "First fact appears on screen.", "first"),
                Scene(2, "", "Second fact appears on screen.", "second"),
            ]
            timeline = build_text_timeline(scenes, [image, image], [1.0, 1.0])
            overlay = write_overlay_srt(timeline, root / "overlay.srt")
            source = generate_music(0.25, root / "music.wav")
            music = root / "music.mp3"
            subprocess.run(
                [shutil.which("ffmpeg"), "-y", "-v", "error", "-i", str(source), str(music)],
                check=True, capture_output=True,
            )
            output = root / "video.mp4"
            renderer = FFmpegRenderer(VideoConfig(1080, 1920, 30, "zoom_in", 28))
            renderer.render_music_video(timeline, music, overlay, output)
            renderer.verify_output(output, 2.0)
            self.assertTrue(output.is_file())
            audio = subprocess.run(
                [shutil.which("ffmpeg"), "-v", "error", "-ss", "1.1", "-i", str(output),
                 "-t", "0.2", "-map", "0:a:0", "-f", "s16le", "-ac", "1", "-"],
                check=True, capture_output=True,
            ).stdout
            samples = array("h", audio)
            self.assertGreater(len(samples), 0)
            self.assertGreater(max(abs(sample) for sample in samples), 100)

    def test_long_scene_text_fits_within_lower_video_safe_area(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = root / "black.png"
            subprocess.run(
                [shutil.which("ffmpeg"), "-y", "-v", "error", "-f", "lavfi",
                 "-i", "color=c=black:s=320x320", "-frames:v", "1", str(image)],
                check=True, capture_output=True,
            )
            text = (
                "Example: WHERE EXISTS (SELECT 1 FROM orders o WHERE "
                "o.customer_id = c.customer_id). The selected value is ignored."
            )
            timeline = build_text_timeline(
                [Scene(1, "", text, "database")], [image], [1.0]
            )
            overlay = write_overlay_srt(timeline, root / "overlay.srt")
            music = generate_music(1.0, root / "music.wav")
            output = root / "video.mp4"
            FFmpegRenderer(VideoConfig(1080, 1920, 30, "zoom_in", 28)).render_music_video(
                timeline, music, overlay, output
            )
            frame = subprocess.run(
                [shutil.which("ffmpeg"), "-v", "error", "-ss", "0.5", "-i", str(output),
                 "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                check=True, capture_output=True,
            ).stdout
            bright_pixels = [
                offset // 3
                for offset in range(0, len(frame), 3)
                if frame[offset] > 200 and frame[offset + 1] > 200 and frame[offset + 2] > 200
            ]
            self.assertGreater(len(bright_pixels), 100)
            xs = [pixel % 1080 for pixel in bright_pixels]
            ys = [pixel // 1080 for pixel in bright_pixels]
            self.assertGreaterEqual(min(xs), 40)
            self.assertLessEqual(max(xs), 1040)
            self.assertGreaterEqual(min(ys), 1300)
            self.assertLessEqual(max(ys), 1800)
            self.assertLessEqual(max(ys) - min(ys), 400)


if __name__ == "__main__":
    unittest.main()
