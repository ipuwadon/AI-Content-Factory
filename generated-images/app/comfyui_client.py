from __future__ import annotations

import time
from typing import Any, Dict, Optional

import httpx


class ComfyUIError(RuntimeError):
    pass


class ComfyUIClient:
    def __init__(
        self,
        base_url: str,
        poll_interval: float = 2.0,
        timeout: float = 180.0,
        client: Optional[httpx.Client] = None,
    ):
        self.base_url = base_url
        self.poll_interval = poll_interval
        self.timeout = timeout
        self.client = client or httpx.Client(timeout=timeout)

    def is_reachable(self) -> bool:
        try:
            response = self.client.get(f"{self.base_url}/system_stats")
            return response.status_code == 200
        except httpx.HTTPError:
            return False

    def submit(self, workflow: Dict[str, Any]) -> str:
        try:
            response = self.client.post(
                f"{self.base_url}/prompt",
                json={"prompt": workflow},
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise ComfyUIError("ComfyUI is unreachable.") from exc

        if response.status_code >= 400:
            detail = self._safe_error(response)
            raise ComfyUIError(f"ComfyUI rejected the workflow: {detail}")

        try:
            prompt_id = response.json()["prompt_id"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ComfyUIError("ComfyUI submission returned no prompt_id.") from exc
        if not isinstance(prompt_id, str) or not prompt_id:
            raise ComfyUIError("ComfyUI submission returned an invalid prompt_id.")
        return prompt_id

    def wait_for_completion(self, prompt_id: str) -> Dict[str, Any]:
        deadline = time.monotonic() + self.timeout
        last_state = "queued"

        while time.monotonic() < deadline:
            try:
                response = self.client.get(
                    f"{self.base_url}/history/{prompt_id}",
                    timeout=self.timeout,
                )
            except httpx.HTTPError as exc:
                raise ComfyUIError("ComfyUI became unreachable while polling.") from exc

            if response.status_code >= 400:
                raise ComfyUIError(
                    f"ComfyUI history request failed with HTTP {response.status_code}."
                )

            try:
                history = response.json()
            except ValueError as exc:
                raise ComfyUIError("ComfyUI returned invalid history data.") from exc

            entry = history.get(prompt_id)
            if entry is None:
                last_state = "queued"
            else:
                status = entry.get("status", {})
                status_text = str(status.get("status_str", "")).lower()
                if status_text == "error" or status.get("completed") is False and status_text == "error":
                    raise ComfyUIError("ComfyUI job failed during execution.")
                if status_text == "success" or entry.get("outputs") is not None:
                    if status_text == "error":
                        raise ComfyUIError("ComfyUI job failed during execution.")
                    last_state = "completed"
                    return entry
                last_state = "running"

            time.sleep(self.poll_interval)

        raise TimeoutError(
            f"ComfyUI job timed out after {self.timeout:g} seconds (last state: {last_state})."
        )

    def download_image(self, metadata: Dict[str, Any]) -> bytes:
        try:
            response = self.client.get(
                f"{self.base_url}/view",
                params={
                    "filename": metadata["filename"],
                    "subfolder": metadata.get("subfolder", ""),
                    "type": metadata.get("type", "output"),
                },
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise ComfyUIError("Could not download the generated image.") from exc
        if response.status_code != 200:
            raise ComfyUIError(
                f"ComfyUI image download failed with HTTP {response.status_code}."
            )
        if not response.content:
            raise ComfyUIError("ComfyUI returned an empty image.")
        return response.content

    @staticmethod
    def _safe_error(response: httpx.Response) -> str:
        try:
            data = response.json()
            if isinstance(data, dict):
                for key in ("error", "detail", "message"):
                    if data.get(key):
                        return str(data[key])[:300]
        except ValueError:
            pass
        return f"HTTP {response.status_code}"
