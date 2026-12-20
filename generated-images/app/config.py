from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    project_root: Path
    comfyui_base_url: str
    service_host: str
    service_port: int
    poll_interval_seconds: float
    timeout_seconds: float
    output_dir: Path
    workflow_path: Path
    workflow_mapping_path: Path

    @classmethod
    def load(cls) -> "Settings":
        project_root = Path(__file__).resolve().parent.parent
        load_dotenv(project_root / ".env")

        def project_path(name: str, default: str) -> Path:
            raw = os.getenv(name, default)
            candidate = Path(raw)
            if not candidate.is_absolute():
                candidate = project_root / candidate
            resolved = candidate.resolve()
            try:
                resolved.relative_to(project_root)
            except ValueError as exc:
                raise RuntimeError(f"{name} must resolve inside the project directory.") from exc
            return resolved

        return cls(
            project_root=project_root,
            comfyui_base_url=os.getenv("COMFYUI_BASE_URL", "http://127.0.0.1:8188").rstrip("/"),
            service_host=os.getenv("SERVICE_HOST", "127.0.0.1"),
            service_port=int(os.getenv("SERVICE_PORT", "8000")),
            poll_interval_seconds=float(os.getenv("COMFYUI_POLL_INTERVAL_SECONDS", "2")),
            timeout_seconds=float(os.getenv("COMFYUI_TIMEOUT_SECONDS", "180")),
            output_dir=project_path("OUTPUT_DIR", "images"),
            workflow_path=project_path("WORKFLOW_PATH", "workflows/image_generation_api.json"),
            workflow_mapping_path=project_path(
                "WORKFLOW_MAPPING_PATH", "config/workflow_mapping.json"
            ),
        )
