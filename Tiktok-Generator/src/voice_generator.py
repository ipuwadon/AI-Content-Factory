from __future__ import annotations

import asyncio
import json
import logging
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Protocol

from .config import TTSConfig
from .models import SpeechResult, WordTiming

LOGGER = logging.getLogger(__name__)
_TICKS_PER_SECOND = 10_000_000


class VoiceGenerationError(RuntimeError):
    """Raised when speech synthesis fails or lacks usable timing metadata."""


class TTSProvider(Protocol):
    def generate(self, text: str, output_path: Path) -> SpeechResult:
        """Synthesize narration and return word-level timing offsets."""


class SpeechWordBoundaryEvent(Protocol):
    audio_offset: int
    duration: Any
    text: str


def _temporary_audio_path(output_path: Path) -> Path:
    return output_path.with_name(f".{output_path.stem}.partial.mp3")


def _publish_audio(temporary_path: Path, output_path: Path) -> None:
    if not temporary_path.is_file() or temporary_path.stat().st_size == 0:
        raise VoiceGenerationError("Speech provider returned no audio.")
    os.replace(temporary_path, output_path)


class EdgeTTSProvider:
    def __init__(self, config: TTSConfig) -> None:
        self.config = config

    async def _synthesize(self, text: str, output_path: Path) -> list[WordTiming]:
        try:
            import edge_tts
        except ImportError as exc:
            raise VoiceGenerationError(
                "Edge TTS is not installed. Run 'python -m pip install -r requirements.txt'."
            ) from exc

        communicate = edge_tts.Communicate(
            text=text,
            voice=self.config.voice,
            rate=self.config.rate,
        )
        timings: list[WordTiming] = []
        with output_path.open("wb") as audio_file:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio_file.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    start = chunk["offset"] / _TICKS_PER_SECOND
                    end = (chunk["offset"] + chunk["duration"]) / _TICKS_PER_SECOND
                    timings.append(WordTiming(start=start, end=end, text=chunk["text"]))

        if not timings:
            raise VoiceGenerationError(
                "Edge TTS returned no word-boundary timestamps; synchronized subtitles "
                "cannot be generated."
            )
        return timings

    def generate(self, text: str, output_path: Path) -> SpeechResult:
        if not text.strip():
            raise VoiceGenerationError("Cannot synthesize empty narration.")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = _temporary_audio_path(output_path)
        last_error: Exception | None = None

        for attempt in range(self.config.retries + 1):
            try:
                if temporary_path.exists():
                    temporary_path.unlink()
                timings = asyncio.run(
                    asyncio.wait_for(
                        self._synthesize(text, temporary_path),
                        timeout=self.config.timeout_seconds,
                    )
                )
                _publish_audio(temporary_path, output_path)
                return SpeechResult(output_path.resolve(), tuple(timings))
            except Exception as exc:
                last_error = exc
                if temporary_path.exists():
                    temporary_path.unlink()
                if attempt < self.config.retries:
                    LOGGER.warning(
                        "Edge TTS attempt %s/%s failed: %s",
                        attempt + 1,
                        self.config.retries + 1,
                        exc,
                    )

        raise VoiceGenerationError(
            f"Unable to synthesize voice file '{output_path}' after "
            f"{self.config.retries + 1} attempt(s): {last_error}"
        ) from last_error


class AzureSpeechProvider:
    def __init__(self, config: TTSConfig) -> None:
        self.config = config

    @staticmethod
    def _seconds(value: object) -> float:
        if hasattr(value, "total_seconds"):
            return float(value.total_seconds())
        return float(value) / _TICKS_PER_SECOND

    def _synthesize(self, text: str, output_path: Path) -> list[WordTiming]:
        try:
            import azure.cognitiveservices.speech as speechsdk
        except ImportError as exc:
            raise VoiceGenerationError(
                "Azure Speech support is not installed. Run "
                "'python -m pip install -r requirements-azure.txt'."
            ) from exc

        key = os.environ.get("AZURE_SPEECH_KEY")
        region = os.environ.get("AZURE_SPEECH_REGION")
        if not key or not region:
            raise VoiceGenerationError(
                "Azure Speech requires AZURE_SPEECH_KEY and AZURE_SPEECH_REGION environment variables."
            )

        speech_config = speechsdk.SpeechConfig(subscription=key, region=region)
        speech_config.speech_synthesis_voice_name = self.config.voice
        speech_config.set_speech_synthesis_output_format(
            speechsdk.SpeechSynthesisOutputFormat.Audio24Khz48KBitRateMonoMp3
        )
        speech_config.set_property(
            speechsdk.PropertyId.SpeechServiceResponse_RequestWordBoundary,
            "true",
        )
        temporary_path = _temporary_audio_path(output_path)
        audio_config = speechsdk.audio.AudioOutputConfig(filename=str(temporary_path))
        synthesizer = speechsdk.SpeechSynthesizer(
            speech_config=speech_config,
            audio_config=audio_config,
        )
        timings: list[WordTiming] = []

        def on_word_boundary(event: SpeechWordBoundaryEvent) -> None:
            start = self._seconds(event.audio_offset)
            end = start + self._seconds(event.duration)
            text_value = str(event.text).strip()
            if text_value and end > start:
                timings.append(WordTiming(start=start, end=end, text=text_value))

        synthesizer.synthesis_word_boundary.connect(on_word_boundary)
        try:
            result = synthesizer.speak_text_async(text).get()
            if result.reason != speechsdk.ResultReason.SynthesizingAudioCompleted:
                cancellation = speechsdk.SpeechSynthesisCancellationDetails.from_result(result)
                raise VoiceGenerationError(
                    f"Azure Speech synthesis failed: {cancellation.reason}; "
                    f"{cancellation.error_details or 'no further details'}"
                )
            if not timings:
                raise VoiceGenerationError("Azure Speech returned no word-boundary timestamps.")
            _publish_audio(temporary_path, output_path)
            return timings
        finally:
            if temporary_path.exists():
                temporary_path.unlink()

    def generate(self, text: str, output_path: Path) -> SpeechResult:
        if not text.strip():
            raise VoiceGenerationError("Cannot synthesize empty narration.")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        last_error: Exception | None = None
        for attempt in range(self.config.retries + 1):
            try:
                timings = self._synthesize(text, output_path)
                return SpeechResult(output_path.resolve(), tuple(timings))
            except Exception as exc:
                last_error = exc
                if attempt < self.config.retries:
                    LOGGER.warning(
                        "Azure Speech attempt %s/%s failed: %s",
                        attempt + 1,
                        self.config.retries + 1,
                        exc,
                    )
        raise VoiceGenerationError(
            f"Unable to synthesize voice file '{output_path}' with Azure Speech after "
            f"{self.config.retries + 1} attempt(s): {last_error}"
        ) from last_error


class OpenAITTSProvider:
    def __init__(self, config: TTSConfig) -> None:
        self.config = config
        self._whisper_model = None

    def _request_audio(self, text: str, output_path: Path) -> None:
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise VoiceGenerationError("OpenAI TTS requires the OPENAI_API_KEY environment variable.")
        payload = json.dumps(
            {
                "model": self.config.model,
                "input": text,
                "voice": self.config.voice,
                "response_format": "mp3",
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            "https://api.openai.com/v1/audio/speech",
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout_seconds) as response:
                output_path.write_bytes(response.read())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise VoiceGenerationError(
                f"OpenAI TTS returned HTTP {exc.code}: {detail[:1000] or exc.reason}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise VoiceGenerationError(f"OpenAI TTS request failed: {exc}") from exc

    def _transcribe_word_timings(self, audio_path: Path) -> list[WordTiming]:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise VoiceGenerationError(
                "OpenAI TTS needs local faster-whisper for synchronized subtitles. "
                "Run 'python -m pip install -r requirements-whisper.txt'."
            ) from exc

        if self._whisper_model is None:
            self._whisper_model = WhisperModel(
                self.config.whisper_model,
                device="cpu",
                compute_type="int8",
            )
        segments, _ = self._whisper_model.transcribe(
            str(audio_path),
            language="en",
            word_timestamps=True,
        )
        timings = []
        for segment in segments:
            for word in segment.words or []:
                text = word.word.strip()
                if text and word.end > word.start:
                    timings.append(WordTiming(start=word.start, end=word.end, text=text))
        if not timings:
            raise VoiceGenerationError("Whisper returned no word timestamps for generated audio.")
        return timings

    def generate(self, text: str, output_path: Path) -> SpeechResult:
        if not text.strip():
            raise VoiceGenerationError("Cannot synthesize empty narration.")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = _temporary_audio_path(output_path)
        last_error: Exception | None = None
        for attempt in range(self.config.retries + 1):
            try:
                if temporary_path.exists():
                    temporary_path.unlink()
                self._request_audio(text, temporary_path)
                timings = self._transcribe_word_timings(temporary_path)
                _publish_audio(temporary_path, output_path)
                return SpeechResult(output_path.resolve(), tuple(timings))
            except Exception as exc:
                last_error = exc
                if temporary_path.exists():
                    temporary_path.unlink()
                if attempt < self.config.retries:
                    LOGGER.warning(
                        "OpenAI TTS attempt %s/%s failed: %s",
                        attempt + 1,
                        self.config.retries + 1,
                        exc,
                    )
        raise VoiceGenerationError(
            f"Unable to synthesize voice file '{output_path}' with OpenAI TTS after "
            f"{self.config.retries + 1} attempt(s): {last_error}"
        ) from last_error


def create_tts_provider(config: TTSConfig) -> TTSProvider:
    providers: dict[str, type] = {
        "edge": EdgeTTSProvider,
        "azure": AzureSpeechProvider,
        "openai": OpenAITTSProvider,
    }
    try:
        provider = providers[config.provider]
    except KeyError as exc:
        raise VoiceGenerationError(f"Unsupported TTS provider: {config.provider}") from exc
    return provider(config)
