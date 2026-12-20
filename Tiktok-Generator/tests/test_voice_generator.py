import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from src.config import TTSConfig
from src.models import WordTiming
from src.voice_generator import (
    AzureSpeechProvider,
    EdgeTTSProvider,
    OpenAITTSProvider,
    create_tts_provider,
)


class VoiceGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.config = TTSConfig(
            provider="edge",
            voice="en-US-AriaNeural",
            rate="+0%",
            model="gpt-4o-mini-tts",
            whisper_model="tiny",
            timeout_seconds=10,
            retries=0,
        )

    def test_edge_stream_saves_audio_and_returns_word_boundaries(self):
        class FakeCommunicate:
            async def stream(self):
                yield {"type": "audio", "data": b"audio-bytes"}
                yield {
                    "type": "WordBoundary",
                    "offset": 1_000_000,
                    "duration": 2_000_000,
                    "text": "hello",
                }

        fake_edge_tts = SimpleNamespace(Communicate=lambda **kwargs: FakeCommunicate())
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "scene.mp3"
            provider = EdgeTTSProvider(self.config)
            with patch.dict("sys.modules", {"edge_tts": fake_edge_tts}):
                result = provider.generate("hello", output_path)

            self.assertEqual(output_path.read_bytes(), b"audio-bytes")
            self.assertEqual(result.audio_path, output_path.resolve())
            self.assertEqual(result.word_timings, (WordTiming(0.1, 0.3, "hello"),))

    def test_factory_exposes_all_configured_providers(self):
        self.assertIsInstance(create_tts_provider(self.config), EdgeTTSProvider)
        azure = TTSConfig(**{**self.config.__dict__, "provider": "azure"})
        openai = TTSConfig(**{**self.config.__dict__, "provider": "openai"})
        self.assertIsInstance(create_tts_provider(azure), AzureSpeechProvider)
        self.assertIsInstance(create_tts_provider(openai), OpenAITTSProvider)

    def test_azure_boundary_duration_accepts_timedelta(self):
        self.assertEqual(AzureSpeechProvider._seconds(timedelta(milliseconds=250)), 0.25)

    def test_azure_uses_word_boundaries_and_returns_audio_path(self):
        class FakeSignal:
            def connect(self, callback):
                self.callback = callback

        class FakeSpeechConfig:
            def __init__(self, subscription, region):
                self.subscription = subscription
                self.region = region

            def set_speech_synthesis_output_format(self, output_format):
                self.output_format = output_format

            def set_property(self, property_id, value):
                self.word_timestamps_requested = (property_id, value)

        class FakeSpeechSynthesizer:
            def __init__(self, speech_config, audio_config):
                self.audio_config = audio_config
                self.synthesis_word_boundary = FakeSignal()

            def speak_text_async(self, text):
                def get_result():
                    Path(self.audio_config.filename).write_bytes(b"azure audio")
                    self.synthesis_word_boundary.callback(
                        SimpleNamespace(
                            audio_offset=0,
                            duration=timedelta(milliseconds=500),
                            text="Azure",
                        )
                    )
                    return SimpleNamespace(reason="completed")

                return SimpleNamespace(get=get_result)

        azure_module = ModuleType("azure")
        azure_module.__path__ = []
        cognitive_module = ModuleType("azure.cognitiveservices")
        cognitive_module.__path__ = []
        speech_module = ModuleType("azure.cognitiveservices.speech")
        speech_module.SpeechConfig = FakeSpeechConfig
        speech_module.SpeechSynthesisOutputFormat = SimpleNamespace(
            Audio24Khz48KBitRateMonoMp3="mp3"
        )
        speech_module.PropertyId = SimpleNamespace(
            SpeechServiceResponse_RequestWordBoundary="word-boundary"
        )
        speech_module.audio = SimpleNamespace(
            AudioOutputConfig=lambda filename: SimpleNamespace(filename=filename)
        )
        speech_module.SpeechSynthesizer = FakeSpeechSynthesizer
        speech_module.ResultReason = SimpleNamespace(SynthesizingAudioCompleted="completed")

        config = TTSConfig(**{**self.config.__dict__, "provider": "azure"})
        provider = AzureSpeechProvider(config)
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "scene.mp3"
            with (
                patch.dict(
                    "sys.modules",
                    {
                        "azure": azure_module,
                        "azure.cognitiveservices": cognitive_module,
                        "azure.cognitiveservices.speech": speech_module,
                    },
                ),
                patch.dict(
                    "os.environ",
                    {"AZURE_SPEECH_KEY": "test-key", "AZURE_SPEECH_REGION": "test-region"},
                ),
            ):
                result = provider.generate("Azure narration.", output_path)

        self.assertEqual(result.audio_path, output_path.resolve())
        self.assertEqual(result.word_timings, (WordTiming(0.0, 0.5, "Azure"),))

    def test_openai_requires_key_before_network_request(self):
        config = TTSConfig(**{**self.config.__dict__, "provider": "openai"})
        provider = OpenAITTSProvider(config)
        with tempfile.TemporaryDirectory() as temporary_directory:
            with patch.dict("os.environ", {}, clear=True):
                with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
                    provider.generate("Hello.", Path(temporary_directory) / "scene.mp3")


if __name__ == "__main__":
    unittest.main()
