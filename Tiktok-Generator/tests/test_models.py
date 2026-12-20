import unittest

from src.models import SceneDocument, SceneValidationError, WordTiming


VALID_DOCUMENT = {
    "title": "Exists vs In",
    "hook": "These SQL operators are not always interchangeable.",
    "duration": 60,
    "scenes": [
        {
            "sequence": 1,
            "voice": "Let's compare EXISTS and IN.",
            "overlay_text": "EXISTS vs IN",
            "image_prompt": "A clear SQL comparison infographic",
        }
    ],
}


class SceneDocumentTests(unittest.TestCase):
    def test_parses_valid_json(self):
        document = SceneDocument.from_dict(VALID_DOCUMENT)
        self.assertEqual(document.scenes[0].sequence, 1)
        self.assertEqual(document.duration, 60.0)

    def test_parses_json_fence(self):
        import json

        document = SceneDocument.from_json(f"```json\n{json.dumps(VALID_DOCUMENT)}\n```")
        self.assertEqual(document.title, "Exists vs In")

    def test_rejects_prose_around_json(self):
        import json

        with self.assertRaises(SceneValidationError):
            SceneDocument.from_json(f"Here you go:\n{json.dumps(VALID_DOCUMENT)}")

    def test_rejects_non_sequential_scene_numbers(self):
        payload = dict(VALID_DOCUMENT)
        payload["scenes"] = [dict(VALID_DOCUMENT["scenes"][0], sequence=2)]
        with self.assertRaisesRegex(SceneValidationError, "ordered from 1"):
            SceneDocument.from_dict(payload)

    def test_rejects_empty_scene_voice(self):
        payload = dict(VALID_DOCUMENT)
        payload["scenes"] = [dict(VALID_DOCUMENT["scenes"][0], voice=" ")]
        with self.assertRaisesRegex(SceneValidationError, "voice"):
            SceneDocument.from_dict(payload)

    def test_word_timing_requires_positive_interval(self):
        with self.assertRaises(ValueError):
            WordTiming(start=1.0, end=1.0, text="word")


if __name__ == "__main__":
    unittest.main()
