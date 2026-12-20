import io
import sys
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.comfyui_client import ComfyUIClient, ComfyUIError
from app.config import Settings
from app.image_service import ImageGenerationService
from app.schemas import GenerateImageRequest


def make_settings(tmp_path: Path) -> Settings:
    settings = Settings.load()
    output_dir = tmp_path / "images"
    output_dir.mkdir(parents=True)
    return replace(settings, project_root=tmp_path, output_dir=output_dir)


def png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color=(20, 40, 60)).save(buffer, "PNG")
    return buffer.getvalue()


class FakeComfyUI:
    def __init__(
        self,
        prompt_id="test-prompt-id",
        history=None,
        submit_error=None,
        download_error=None,
        timeout_error=False,
    ):
        self.prompt_id = prompt_id
        self.history = history or {
            "outputs": {
                "6": {
                    "images": [
                        {"filename": "ComfyUI_00001_.png", "subfolder": "", "type": "output"}
                    ]
                }
            },
            "status": {"status_str": "success", "completed": True},
        }
        self.submit_error = submit_error
        self.download_error = download_error
        self.timeout_error = timeout_error

    def submit(self, workflow):
        if self.submit_error:
            raise self.submit_error
        return self.prompt_id

    def wait_for_completion(self, prompt_id):
        if self.timeout_error:
            raise TimeoutError("ComfyUI job timed out after 1 seconds (last state: running).")
        return self.history

    def download_image(self, metadata):
        if self.download_error:
            raise self.download_error
        return png_bytes()


def test_successful_generation_saves_one_unique_image(tmp_path):
    service = ImageGenerationService(make_settings(tmp_path), FakeComfyUI())

    result = service.generate(
        GenerateImageRequest(prompt="A developer workstation", seed=123, width=768, height=512)
    )

    saved = tmp_path / "images" / result["filename"]
    assert result["status"] == "completed"
    assert result["prompt_id"] == "test-prompt-id"
    assert result["seed"] == 123
    assert saved.is_file()
    assert result["relative_path"].startswith("images/")


def test_two_successful_requests_save_unique_names(tmp_path):
    service = ImageGenerationService(make_settings(tmp_path), FakeComfyUI())

    first = service.generate(GenerateImageRequest(prompt="First"))
    second = service.generate(GenerateImageRequest(prompt="Second"))

    assert first["filename"] != second["filename"]
    assert (tmp_path / "images" / first["filename"]).is_file()
    assert (tmp_path / "images" / second["filename"]).is_file()


def test_submission_rejection_returns_bad_gateway(tmp_path):
    from fastapi import HTTPException

    service = ImageGenerationService(
        make_settings(tmp_path),
        FakeComfyUI(submit_error=ComfyUIError("ComfyUI rejected the workflow: invalid prompt")),
    )

    with pytest.raises(HTTPException) as exc:
        service.generate(GenerateImageRequest(prompt="Test"))

    assert exc.value.status_code == 502
    assert "rejected" in str(exc.value.detail)


def test_timeout_returns_gateway_timeout(tmp_path):
    from fastapi import HTTPException

    service = ImageGenerationService(make_settings(tmp_path), FakeComfyUI(timeout_error=True))

    with pytest.raises(HTTPException) as exc:
        service.generate(GenerateImageRequest(prompt="Test"))

    assert exc.value.status_code == 504


def test_missing_output_returns_bad_gateway(tmp_path):
    from fastapi import HTTPException

    history = {"outputs": {}, "status": {"status_str": "success", "completed": True}}
    service = ImageGenerationService(make_settings(tmp_path), FakeComfyUI(history=history))

    with pytest.raises(HTTPException) as exc:
        service.generate(GenerateImageRequest(prompt="Test"))

    assert exc.value.status_code == 502
    assert "without an image" in str(exc.value.detail)


def test_unavailable_comfyui_health_check():
    class UnreachableTransport:
        def get(self, *args, **kwargs):
            raise httpx.ConnectError("connection refused")

    client = ComfyUIClient("http://127.0.0.1:8188", client=UnreachableTransport())

    assert client.is_reachable() is False


def test_concurrency_lock_rejects_second_request(tmp_path):
    service = ImageGenerationService(make_settings(tmp_path), FakeComfyUI())

    assert service.try_begin() is True
    assert service.try_begin() is False
    service.end()
