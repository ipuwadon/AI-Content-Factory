from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

import main


def test_combined_api_saves_background_removal_to_configured_output(tmp_path, monkeypatch):
    source = tmp_path / "input.png"
    Image.new("RGB", (4, 4), "red").save(source)
    original = source.read_bytes()
    destination = tmp_path / "images"
    monkeypatch.setattr(main.background_service, "OUTPUT_DIR", destination)

    def remove_fake(image):
        image.putalpha(0)
        return image

    monkeypatch.setattr(main.background_service, "remove_background", remove_fake)
    client = TestClient(main.app)
    response = client.post("/remove-background", json={"image_path": str(source)})

    assert response.status_code == 200
    result = Path(response.json()["output_path"])
    assert result.parent == destination
    assert source.read_bytes() == original
    with Image.open(result) as image:
        assert image.format == "PNG"
        assert image.getpixel((0, 0))[3] == 0


def test_combined_api_rejects_bad_path():
    response = TestClient(main.app).post("/remove-background", json={"image_path": "relative.png"})
    assert response.status_code == 400
