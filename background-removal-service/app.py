import logging
import os
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field
from rembg import new_session, remove

logger = logging.getLogger("background-removal")
OUTPUT_DIR = Path(__file__).resolve().parent / "output"
app = FastAPI(title="Background Removal Service")
_model_lock = threading.Lock()
_model = None


class RemoveBackgroundRequest(BaseModel):
    image_path: str = Field(min_length=1)


def remove_background(image: Image.Image) -> Image.Image:
    global _model
    with _model_lock:
        if _model is None:
            _model = new_session("u2net")
        return remove(image, session=_model)


def save_png(image: Image.Image) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    final_path = OUTPUT_DIR / f"transparent_{uuid.uuid4().hex}.png"
    temp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(dir=OUTPUT_DIR, suffix=".tmp", delete=False) as temp:
            temp_path = Path(temp.name)
            image.save(temp, format="PNG")
        # A hard link publishes the complete file without replacing an existing output.
        os.link(temp_path, final_path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return final_path


@app.get("/health")
def health():
    return {"service": "ok", "model": "loaded" if _model is not None else "not loaded"}


@app.post("/remove-background")
def process_image(request: RemoveBackgroundRequest):
    path = Path(request.image_path)
    if not path.is_absolute():
        raise HTTPException(status_code=400, detail="image_path must be an absolute local path.")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Input image file was not found.")
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Input is not a readable image file.") from exc

    try:
        result = remove_background(image)
        if not isinstance(result, Image.Image):
            raise RuntimeError("Background removal did not return an image.")
        output_path = save_png(result.convert("RGBA"))
    except Exception as exc:
        logger.exception("Background removal or output write failed")
        raise HTTPException(
            status_code=500,
            detail="Background removal failed. Check the service logs and model download connection.",
        ) from exc
    return {
        "status": "completed",
        "filename": output_path.name,
        "output_path": str(output_path),
    }
