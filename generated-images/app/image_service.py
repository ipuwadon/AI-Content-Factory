from __future__ import annotations

import copy
import io
import json
import logging
import random
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import HTTPException
from PIL import Image, UnidentifiedImageError

from app.comfyui_client import ComfyUIClient, ComfyUIError
from app.config import Settings
from app.schemas import GenerateImageRequest

logger = logging.getLogger("image-service")


class ImageGenerationService:
    def __init__(self, settings: Settings, comfyui: ComfyUIClient):
        self.settings = settings
        self.comfyui = comfyui
        self._generation_lock = threading.Lock()
        self.settings.output_dir.mkdir(parents=True, exist_ok=True)
        self.mapping = self._load_mapping()
        self.workflow_template = self._load_workflow()
        self._validate_workflow()

    def try_begin(self) -> bool:
        return self._generation_lock.acquire(blocking=False)

    def end(self) -> None:
        self._generation_lock.release()

    def _load_mapping(self) -> Dict[str, Any]:
        path = self.settings.workflow_mapping_path
        try:
            with path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError as exc:
            raise RuntimeError("Workflow mapping file is missing.") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("Workflow mapping file is invalid JSON.") from exc
        if not isinstance(data, dict):
            raise RuntimeError("Workflow mapping must be a JSON object.")
        return data

    def _load_workflow(self) -> Dict[str, Any]:
        path = self.settings.workflow_path
        try:
            with path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except FileNotFoundError as exc:
            raise RuntimeError("API workflow file is missing.") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("API workflow file is invalid JSON.") from exc
        if not isinstance(data, dict):
            raise RuntimeError("API workflow must be a JSON object.")
        return data

    def _validate_workflow(self) -> None:
        required = ("prompt", "negative_prompt", "seed", "width", "height", "batch_size", "output")
        missing = [key for key in required if key not in self.mapping]
        if missing:
            raise RuntimeError(f"Workflow mapping is missing: {', '.join(missing)}")

        for key in ("prompt", "negative_prompt", "seed", "width", "height", "batch_size", "output"):
            node_id = str(self.mapping[key])
            if node_id not in self.workflow_template:
                raise RuntimeError(f"Mapped node '{node_id}' for '{key}' does not exist in the workflow.")

        prompt_node = self.workflow_template[str(self.mapping["prompt"])]
        negative_node = self.workflow_template[str(self.mapping["negative_prompt"])]
        seed_node = self.workflow_template[str(self.mapping["seed"])]
        size_node = self.workflow_template[str(self.mapping["width"])]
        output_node = self.workflow_template[str(self.mapping["output"])]

        if "text" not in prompt_node.get("inputs", {}):
            raise RuntimeError("Prompt node does not support a text input.")
        if "text" not in negative_node.get("inputs", {}):
            raise RuntimeError("Negative prompt node does not support a text input.")
        for field in ("seed",):
            if field not in seed_node.get("inputs", {}):
                raise RuntimeError(f"Seed node does not support '{field}'.")
        if "width" not in size_node.get("inputs", {}) or "height" not in size_node.get("inputs", {}):
            raise RuntimeError("Size node does not support width and height inputs.")
        if "batch_size" not in size_node.get("inputs", {}):
            raise RuntimeError("Workflow size node does not support batch_size.")
        if output_node.get("class_type") not in ("SaveImage", "SaveAnimatedPNG", "SaveAnimatedWEBP"):
            raise RuntimeError("Mapped output node is not a supported image output node.")

    def generate(self, payload: GenerateImageRequest) -> Dict[str, Any]:
        seed = payload.seed if payload.seed is not None else random.randint(0, 2**64 - 1)
        workflow = copy.deepcopy(self.workflow_template)

        workflow[str(self.mapping["prompt"])]["inputs"]["text"] = payload.prompt
        if payload.negative_prompt is not None:
            workflow[str(self.mapping["negative_prompt"])]["inputs"]["text"] = payload.negative_prompt
        workflow[str(self.mapping["seed"])]["inputs"]["seed"] = seed

        size_node = workflow[str(self.mapping["width"])]
        if payload.width is not None:
            size_node["inputs"]["width"] = payload.width
        if payload.height is not None:
            size_node["inputs"]["height"] = payload.height
        size_node["inputs"]["batch_size"] = 1

        started = time.monotonic()
        try:
            prompt_id = self.comfyui.submit(workflow)
        except ComfyUIError as exc:
            logger.warning("prompt submission failed prompt_id=%s elapsed=%.3fs", "none", time.monotonic() - started)
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        logger.info("submitted prompt_id=%s seed=%s", prompt_id, seed)
        try:
            history = self.comfyui.wait_for_completion(prompt_id)
        except TimeoutError as exc:
            logger.warning("job timeout prompt_id=%s elapsed=%.3fs", prompt_id, time.monotonic() - started)
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except ComfyUIError as exc:
            logger.warning("job failed prompt_id=%s elapsed=%.3fs", prompt_id, time.monotonic() - started)
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        output_node_id = str(self.mapping["output"])
        outputs = history.get("outputs", {})
        node_output = outputs.get(output_node_id, {})
        images = node_output.get("images", [])
        if not images:
            raise HTTPException(
                status_code=502,
                detail="ComfyUI completed without an image from the mapped output node.",
            )

        # Deterministic rule: select the first image in the output node's image list.
        image_metadata = images[0]
        try:
            image_bytes = self.comfyui.download_image(image_metadata)
        except ComfyUIError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        try:
            output_format = self._validate_image(image_bytes)
        except ValueError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        suffix = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp", "GIF": ".gif"}.get(output_format)
        if suffix is None:
            suffix = Path(str(image_metadata.get("filename", ""))).suffix.lower() or ".png"

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        short_id = uuid.uuid4().hex[:8]
        filename = f"image_{timestamp}_{short_id}{suffix}"
        final_path = self.settings.output_dir / filename

        temp_path: Optional[Path] = None
        try:
            temp_path = final_path.with_name(f".{filename}.{uuid.uuid4().hex}.tmp")
            temp_path.write_bytes(image_bytes)
            temp_path.replace(final_path)
        except OSError as exc:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise HTTPException(status_code=500, detail="Could not write the generated image.") from exc

        relative_path = final_path.relative_to(self.settings.project_root).as_posix()
        elapsed = time.monotonic() - started
        logger.info(
            "completed prompt_id=%s elapsed=%.3fs output=%s",
            prompt_id,
            elapsed,
            relative_path,
        )
        return {
            "status": "completed",
            "prompt_id": prompt_id,
            "filename": filename,
            "relative_path": relative_path,
            "seed": seed,
        }

    @staticmethod
    def _validate_image(image_bytes: bytes) -> str:
        try:
            with Image.open(io.BytesIO(image_bytes)) as image:
                image.verify()
                image_format = image.format
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError("ComfyUI returned content that is not a valid image.") from exc
        if not image_format:
            raise ValueError("Could not determine the returned image format.")
        return image_format
