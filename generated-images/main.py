import importlib.util
import logging
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import Settings
from app.comfyui_client import ComfyUIClient
from app.image_service import ImageGenerationService
from app.schemas import (
    GenerateImageRequest,
    GenerateImageResponse,
    GenerateVideoRequest,
    GenerateVideoResponse,
)
from app.video_service import VideoError, generate_video_from_yaml

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("image-service")

settings = Settings.load()
comfyui = ComfyUIClient(
    settings.comfyui_base_url,
    poll_interval=settings.poll_interval_seconds,
    timeout=settings.timeout_seconds,
)
image_service = ImageGenerationService(settings, comfyui)

app = FastAPI(title="Local ComfyUI Image Generation Service", version="1.0")

background_path = Path(__file__).resolve().parent.parent / "background-removal-service" / "app.py"
background_spec = importlib.util.spec_from_file_location("background_removal_service", background_path)
if background_spec is None or background_spec.loader is None:
    raise RuntimeError("Cannot load the background-removal service.")
background_service = importlib.util.module_from_spec(background_spec)
background_spec.loader.exec_module(background_service)
background_service.OUTPUT_DIR = settings.output_dir
app.add_api_route("/remove-background", background_service.process_image, methods=["POST"])


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_: Request, exc: RequestValidationError):
    message = exc.errors()[0].get("msg", "Invalid request")
    return JSONResponse(status_code=422, content={"detail": message})


@app.get("/health")
def health():
    return {
        "service": "ok",
        "comfyui": "reachable" if comfyui.is_reachable() else "unreachable",
    }


@app.post("/generate-image", response_model=GenerateImageResponse)
def generate_image(payload: GenerateImageRequest):
    if not image_service.try_begin():
        raise HTTPException(
            status_code=409,
            detail="An image generation request is already in progress.",
        )
    try:
        return image_service.generate(payload)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected image generation failure")
        raise HTTPException(status_code=500, detail="Image generation failed.") from exc
    finally:
        image_service.end()


@app.post("/generate-video", response_model=GenerateVideoResponse)
def generate_video(payload: GenerateVideoRequest):
    logger.info("Video generation request received")
    try:
        return generate_video_from_yaml(payload.yaml_file)
    except VideoError as exc:
        logger.warning("Video generation failed: %s", exc)
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Unexpected video generation failure")
        raise HTTPException(status_code=500, detail="Video rendering failed.") from exc


if __name__ == "__main__":
    uvicorn.run(app, host=settings.service_host, port=settings.service_port)
