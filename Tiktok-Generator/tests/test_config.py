import tempfile
import unittest
from pathlib import Path

from src.config import ConfigurationError, PROJECT_ROOT, load_config


class ConfigurationTests(unittest.TestCase):
    def test_loads_repository_configuration(self):
        config = load_config(PROJECT_ROOT / "config.yaml")
        self.assertEqual(config.comfyui.positive_prompt_node, "2")
        self.assertTrue(config.comfyui.randomize_seed)
        self.assertEqual(config.comfyui.image_width, 512)
        self.assertEqual(config.tts.provider, "edge")
        self.assertEqual(config.video.width, 1080)

    def test_rejects_unsupported_motion(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "config.yaml"
            config_path.write_text("video:\n  motion: shake\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigurationError, "Video motion"):
                load_config(config_path)


if __name__ == "__main__":
    unittest.main()
