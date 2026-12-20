import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.config import LLMConfig
from src.llm_generator import CopilotCLI


class CopilotCLITests(unittest.TestCase):
    def setUp(self):
        self.config = LLMConfig(
            command="copilot",
            model="auto",
            timeout_seconds=10,
            retries=1,
            duration_retries=1,
            available_tools=("view",),
            extra_args=(),
        )

    def test_invokes_cli_without_shell_and_parses_scene_json(self):
        response = {
            "title": "EXISTS vs IN",
            "hook": "These SQL operators are not always interchangeable.",
            "duration": 75,
            "scenes": [
                {
                    "sequence": 1,
                    "voice": "Let's compare these operators.",
                    "overlay_text": "EXISTS vs IN",
                    "image_prompt": "A SQL comparison infographic",
                }
            ],
        }
        generator = CopilotCLI(self.config)
        with (
            patch.object(generator, "_command_prefix", return_value=["node", "copilot.js"]),
            patch(
                "src.llm_generator.subprocess.run",
                return_value=SimpleNamespace(
                    returncode=0,
                    stdout=json.dumps(response),
                    stderr="",
                ),
            ) as run,
        ):
            document = generator.generate("Explain EXISTS and IN")

        args = run.call_args.args[0]
        self.assertEqual(args[:2], ["node", "copilot.js"])
        self.assertIn("--allow-all-tools", args)
        self.assertIn("--available-tools=view", args)
        self.assertFalse(run.call_args.kwargs.get("shell", False))
        self.assertEqual(document.scenes[0].sequence, 1)

    def test_retries_invalid_json_and_includes_validation_feedback(self):
        response = {
            "title": "Topic",
            "hook": "A clear hook.",
            "duration": 70,
            "scenes": [
                {
                    "sequence": 1,
                    "voice": "Narration.",
                    "overlay_text": "Topic",
                    "image_prompt": "A simple image.",
                }
            ],
        }
        generator = CopilotCLI(self.config)
        with (
            patch.object(generator, "_command_prefix", return_value=["copilot"]),
            patch(
                "src.llm_generator.subprocess.run",
                side_effect=[
                    SimpleNamespace(returncode=0, stdout="not JSON", stderr=""),
                    SimpleNamespace(returncode=0, stdout=json.dumps(response), stderr=""),
                ],
            ) as run,
        ):
            document = generator.generate("A topic")

        self.assertEqual(document.title, "Topic")
        self.assertEqual(run.call_count, 2)
        second_prompt = run.call_args_list[1].args[0][2]
        self.assertIn("failed validation", second_prompt)

    def test_passes_duration_revision_guidance(self):
        generator = CopilotCLI(self.config)
        prompt = generator._build_prompt("SQL topic", guidance="Target about 75 seconds")
        self.assertIn("Target about 75 seconds", prompt)

    def test_includes_scene_specific_visual_guidance(self):
        generator = CopilotCLI(self.config)
        prompt = generator._build_prompt("SQL topic")
        self.assertIn("specific idea in\n  this scene's overlay_text", prompt)
        self.assertIn("In every scene include a recognizable object", prompt)
        self.assertIn("Do not\n  request labels, letters, code", prompt)


if __name__ == "__main__":
    unittest.main()
