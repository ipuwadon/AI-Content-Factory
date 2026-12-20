from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .config import ComfyUIConfig

LOGGER = logging.getLogger(__name__)


class ComfyUIError(RuntimeError):
    """Raised when ComfyUI rejects or fails to complete a workflow."""


class ComfyUIClient:
    def __init__(self, config: ComfyUIConfig) -> None:
        self.config = config

    def _request(
        self,
        path: str,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
    ) -> bytes:
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            f"{self.config.base_url}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout_seconds) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise ComfyUIError(
                f"ComfyUI returned HTTP {exc.code} for {path}: {detail or exc.reason}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ComfyUIError(f"ComfyUI request failed for {path}: {exc}") from exc

    def _load_workflow(self) -> dict[str, Any]:
        try:
            workflow = json.loads(self.config.workflow_path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise ComfyUIError(
                f"Unable to read ComfyUI workflow '{self.config.workflow_path}': {exc}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise ComfyUIError(
                f"ComfyUI workflow is not valid JSON: {self.config.workflow_path}"
            ) from exc
        if not isinstance(workflow, dict) or not workflow:
            raise ComfyUIError("ComfyUI workflow must be a non-empty API-format object.")
        output_node = workflow.get(self.config.save_image_node)
        if (
            not isinstance(output_node, dict)
            or output_node.get("class_type") != "SaveImage"
            or not isinstance(output_node.get("inputs"), dict)
            or "images" not in output_node["inputs"]
        ):
            raise ComfyUIError(
                f"ComfyUI workflow is missing SaveImage node "
                f"'{self.config.save_image_node}' or its images input."
            )
        return workflow

    @staticmethod
    def _set_text_input(workflow: dict[str, Any], node_id: str, text: str, label: str) -> None:
        node = workflow.get(node_id)
        if not isinstance(node, dict) or not isinstance(node.get("inputs"), dict):
            raise ComfyUIError(f"ComfyUI workflow is missing {label} node '{node_id}'.")
        if "text" not in node["inputs"]:
            raise ComfyUIError(f"ComfyUI {label} node '{node_id}' has no 'text' input.")
        node["inputs"]["text"] = text

    def _configure_workflow(self, workflow: dict[str, Any], prompt: str) -> None:
        self._set_text_input(
            workflow, self.config.positive_prompt_node, prompt, "positive prompt"
        )
        self._set_text_input(
            workflow,
            self.config.negative_prompt_node,
            self.config.negative_prompt,
            "negative prompt",
        )

        if self.config.randomize_seed:
            seed_node = workflow.get(self.config.seed_node)
            if (
                not isinstance(seed_node, dict)
                or not isinstance(seed_node.get("inputs"), dict)
                or self.config.seed_input not in seed_node["inputs"]
            ):
                raise ComfyUIError(
                    f"ComfyUI workflow is missing seed input "
                    f"'{self.config.seed_node}.{self.config.seed_input}'."
                )
            seed_node["inputs"][self.config.seed_input] = secrets.randbits(64)

        if self.config.latent_size_node:
            size_node = workflow.get(self.config.latent_size_node)
            if (
                not isinstance(size_node, dict)
                or not isinstance(size_node.get("inputs"), dict)
                or self.config.width_input not in size_node["inputs"]
                or self.config.height_input not in size_node["inputs"]
            ):
                raise ComfyUIError(
                    f"ComfyUI workflow is missing configurable size inputs on node "
                    f"'{self.config.latent_size_node}'. Set latent_size_node to an empty "
                    "string to leave workflow dimensions unchanged."
                )
            size_node["inputs"][self.config.width_input] = self.config.image_width
            size_node["inputs"][self.config.height_input] = self.config.image_height

    def _submit(self, workflow: dict[str, Any]) -> str:
        try:
            result = json.loads(
                self._request("/prompt", method="POST", payload={"prompt": workflow})
            )
        except json.JSONDecodeError as exc:
            raise ComfyUIError("ComfyUI returned invalid JSON when submitting the workflow.") from exc
        prompt_id = result.get("prompt_id") if isinstance(result, dict) else None
        if not isinstance(prompt_id, str) or not prompt_id:
            errors = result.get("error") if isinstance(result, dict) else result
            raise ComfyUIError(f"ComfyUI did not return a prompt_id: {errors}")
        return prompt_id

    def _poll_history(self, prompt_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.config.timeout_seconds
        encoded_id = urllib.parse.quote(prompt_id, safe="")
        while time.monotonic() < deadline:
            try:
                payload = json.loads(self._request(f"/history/{encoded_id}"))
            except json.JSONDecodeError as exc:
                raise ComfyUIError("ComfyUI returned invalid JSON from prompt history.") from exc

            history = payload.get(prompt_id) if isinstance(payload, dict) else None
            if isinstance(history, dict):
                status = history.get("status", {})
                status_text = ""
                if isinstance(status, dict):
                    status_text = str(status.get("status_str", "")).lower()
                    messages = status.get("messages", [])
                    for message in messages:
                        if isinstance(message, list) and len(message) > 1:
                            message_data = message[1]
                            if isinstance(message_data, dict) and message_data.get("exception_message"):
                                raise ComfyUIError(
                                    "ComfyUI workflow execution failed: "
                                    f"{message_data['exception_message']}"
                                )
                if status_text in {"error", "failed"}:
                    raise ComfyUIError(
                        f"ComfyUI workflow {prompt_id} finished with status '{status_text}'."
                    )

                outputs = history.get("outputs")
                if isinstance(outputs, dict):
                    output_node = outputs.get(self.config.save_image_node)
                    images = output_node.get("images") if isinstance(output_node, dict) else None
                    if isinstance(images, list) and images:
                        image = images[0]
                        if isinstance(image, dict) and image.get("filename"):
                            return image
            time.sleep(max(0.1, self.config.poll_interval_seconds))

        raise ComfyUIError(
            f"Timed out waiting for ComfyUI prompt {prompt_id} after "
            f"{self.config.timeout_seconds} seconds."
        )

    def _download_image(self, image: dict[str, Any], scene: int, output_dir: Path) -> Path:
        filename = image.get("filename")
        subfolder = image.get("subfolder", "")
        image_type = image.get("type", "output")
        if not isinstance(filename, str) or not filename:
            raise ComfyUIError("ComfyUI history did not include an image filename.")
        if not isinstance(subfolder, str) or not isinstance(image_type, str):
            raise ComfyUIError("ComfyUI returned invalid image location metadata.")

        safe_name = Path(filename.replace("\\", "/")).name
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", safe_name)
        if not safe_name or safe_name in {".", ".."}:
            raise ComfyUIError("ComfyUI returned an unsafe image filename.")
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"scene_{scene}_{safe_name}"

        query = urllib.parse.urlencode(
            {"filename": filename, "subfolder": subfolder, "type": image_type}
        )
        image_bytes = self._request(f"/view?{query}")
        if not image_bytes:
            raise ComfyUIError(f"ComfyUI returned an empty image for scene {scene}.")
        temporary_path = output_path.with_name(f".{output_path.name}.partial")
        try:
            temporary_path.write_bytes(image_bytes)
            os.replace(temporary_path, output_path)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()
        return output_path.resolve()

    def generate_image(self, scene: int, prompt: str, output_dir: Path) -> Path:
        if scene < 1:
            raise ValueError("Scene number must be positive.")
        if not prompt.strip():
            raise ValueError(f"Image prompt for scene {scene} is empty.")

        last_error: Exception | None = None
        for attempt in range(self.config.retries + 1):
            try:
                workflow = self._load_workflow()
                self._configure_workflow(workflow, prompt)
                prompt_id = self._submit(workflow)
                LOGGER.info("Submitted ComfyUI prompt %s for scene %s", prompt_id, scene)
                image = self._poll_history(prompt_id)
                return self._download_image(image, scene, output_dir)
            except ComfyUIError as exc:
                last_error = exc
                if attempt < self.config.retries:
                    LOGGER.warning(
                        "ComfyUI attempt %s/%s failed for scene %s: %s",
                        attempt + 1,
                        self.config.retries + 1,
                        scene,
                        exc,
                    )
        raise ComfyUIError(
            f"Unable to generate image for scene {scene} after "
            f"{self.config.retries + 1} attempt(s): {last_error}"
        ) from last_error
