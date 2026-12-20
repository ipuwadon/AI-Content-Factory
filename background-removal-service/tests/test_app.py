import sys
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app


def test_removes_background_and_preserves_input(tmp_path, monkeypatch):
    source = tmp_path / "source.jpg"
    Image.new("RGB", (4, 4), "red").save(source)
    original = source.read_bytes()
    monkeypatch.setattr(app, "OUTPUT_DIR", tmp_path / "output")

    def remove_fake(image):
        image.putalpha(0)
        return image

    monkeypatch.setattr(app, "remove_background", remove_fake)
    client = TestClient(app.app)
    first = client.post("/remove-background", json={"image_path": str(source)})
    second = client.post("/remove-background", json={"image_path": str(source)})

    assert first.status_code == second.status_code == 200
    first_path = Path(first.json()["output_path"])
    assert first_path != Path(second.json()["output_path"])
    assert source.read_bytes() == original
    with Image.open(first_path) as result:
        assert result.format == "PNG"
        assert result.mode == "RGBA"
        assert result.getpixel((0, 0))[3] == 0


def test_bad_input_paths_and_images(tmp_path):
    client = TestClient(app.app)
    invalid = tmp_path / "invalid.png"
    invalid.write_bytes(b"not an image")

    assert client.post("/remove-background", json={"image_path": "relative.png"}).status_code == 400
    assert client.post("/remove-background", json={"image_path": str(tmp_path / "missing.png")}).status_code == 404
    assert client.post("/remove-background", json={"image_path": str(invalid)}).status_code == 400
    assert client.post("/remove-background", json={"image_path": ""}).status_code == 422


def test_failure_does_not_save_output(tmp_path, monkeypatch):
    source = tmp_path / "source.png"
    Image.new("RGB", (4, 4)).save(source)
    monkeypatch.setattr(app, "OUTPUT_DIR", tmp_path / "output")

    def fail(_image):
        raise RuntimeError("internal detail")

    monkeypatch.setattr(app, "remove_background", fail)
    response = TestClient(app.app).post("/remove-background", json={"image_path": str(source)})
    assert response.status_code == 500
    assert "internal detail" not in response.text
    assert not (tmp_path / "output").exists()


def test_health_does_not_load_model(monkeypatch):
    monkeypatch.setattr(app, "_model", None)
    response = TestClient(app.app).get("/health")
    assert response.json() == {"service": "ok", "model": "not loaded"}
