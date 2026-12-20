import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.config import VideoConfig
from src.models import TimelineEntry, WordTiming
from src.timeline_builder import probe_audio_duration
from src.video_renderer import FFmpegRenderer, _motion_filter


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools are required")
class FFmpegRendererIntegrationTests(unittest.TestCase):
    def test_renders_portrait_h264_aac_with_subtitles(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            image_path = root / "source.png"
            audio_path = root / "voice.mp3"
            subtitle_path = root / "captions.srt"
            overlay_path = root / "overlay.srt"
            output_path = root / "video.mp4"

            subprocess.run(
                [
                    shutil.which("ffmpeg"),
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=320x320:d=1",
                    "-frames:v",
                    "1",
                    str(image_path),
                ],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                [
                    shutil.which("ffmpeg"),
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=1",
                    "-codec:a",
                    "libmp3lame",
                    str(audio_path),
                ],
                check=True,
                capture_output=True,
            )
            subtitle_path.write_text(
                "1\n00:00:00,000 --> 00:00:00,800\nTest caption\n",
                encoding="utf-8",
            )
            overlay_path.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\nScene label\n",
                encoding="utf-8",
            )
            audio_duration = probe_audio_duration(audio_path)
            self.assertGreater(audio_duration, 0)
            entry = TimelineEntry(
                scene=1,
                start=0.0,
                end=audio_duration,
                image_path=str(image_path),
                audio_path=str(audio_path),
                voice_text="Test caption",
                overlay_text="Test",
                word_timings=(WordTiming(0.0, 0.8, "caption"),),
            )
            renderer = FFmpegRenderer(
                VideoConfig(1080, 1920, 30, "zoom_in", 28)
            )
            renderer.render([entry], subtitle_path, overlay_path, output_path)
            self.assertTrue(output_path.is_file())
            renderer.verify_output(output_path, expected_duration=audio_duration)


class MotionFilterTests(unittest.TestCase):
    def test_pan_motion_uses_scene_frame_count(self):
        _, left_x, _ = _motion_filter("pan_left", 90)
        self.assertIn("90", left_x)


if __name__ == "__main__":
    unittest.main()
