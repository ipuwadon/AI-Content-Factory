import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.comfyui_client import ComfyUIClient
from src.config import ComfyUIConfig


class ComfyUITests(unittest.TestCase):
    def test_uses_prompt_history_filename_and_view_api(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            workflow_path = root / "workflow.json"
            workflow_path.write_text(
                json.dumps(
                    {
                        "2": {"inputs": {"text": "old prompt"}},
                        "7": {"inputs": {"text": "old negative"}},
                        "3": {"inputs": {"width": 512, "height": 512, "batch_size": 1}},
                        "4": {"inputs": {"seed": 123}},
                        "6": {
                            "class_type": "SaveImage",
                            "inputs": {"filename_prefix": "ComfyUI", "images": ["5", 0]},
                        },
                    }
                ),
                encoding="utf-8",
            )
            config = ComfyUIConfig(
                base_url="http://127.0.0.1:8188",
                workflow_path=workflow_path,
                positive_prompt_node="2",
                negative_prompt_node="7",
                save_image_node="6",
                seed_node="4",
                seed_input="seed",
                randomize_seed=True,
                latent_size_node="3",
                width_input="width",
                height_input="height",
                image_width=512,
                image_height=512,
                negative_prompt="avoid text",
                timeout_seconds=2,
                poll_interval_seconds=0.1,
                retries=0,
            )
            client = ComfyUIClient(config)
            calls = []

            def fake_request(path, method="GET", payload=None):
                calls.append((path, method, payload))
                if path == "/prompt":
                    self.assertEqual(payload["prompt"]["2"]["inputs"]["text"], "new prompt")
                    self.assertEqual(payload["prompt"]["7"]["inputs"]["text"], "avoid text")
                    self.assertEqual(payload["prompt"]["3"]["inputs"]["width"], 512)
                    self.assertEqual(payload["prompt"]["3"]["inputs"]["height"], 512)
                    self.assertNotEqual(payload["prompt"]["4"]["inputs"]["seed"], 123)
                    return json.dumps({"prompt_id": "test-prompt"}).encode()
                if path == "/history/test-prompt":
                    return json.dumps(
                        {
                            "test-prompt": {
                                "status": {"status_str": "success"},
                                "outputs": {
                                    "6": {
                                        "images": [
                                            {
                                                "filename": "image_42.png",
                                                "subfolder": "batch",
                                                "type": "output",
                                            }
                                        ]
                                    }
                                },
                            }
                        }
                    ).encode()
                if path.startswith("/view?"):
                    self.assertIn("filename=image_42.png", path)
                    self.assertIn("subfolder=batch", path)
                    return b"PNG-IMAGE-DATA"
                raise AssertionError(f"Unexpected ComfyUI request: {path}")

            with patch.object(client, "_request", side_effect=fake_request):
                image_path = client.generate_image(3, "new prompt", root / "images")

            self.assertEqual(image_path.name, "scene_3_image_42.png")
            self.assertEqual(image_path.read_bytes(), b"PNG-IMAGE-DATA")
            self.assertEqual(
                [call[0] for call in calls],
                ["/prompt", "/history/test-prompt", calls[-1][0]],
            )
            self.assertTrue(calls[-1][0].startswith("/view?"))


if __name__ == "__main__":
    unittest.main()
