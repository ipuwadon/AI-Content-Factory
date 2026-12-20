from typing import Optional

from pydantic import BaseModel, Field, field_validator


class GenerateImageRequest(BaseModel):
    prompt: str = Field(min_length=1)
    negative_prompt: Optional[str] = None
    seed: Optional[int] = Field(default=None, ge=0)
    width: Optional[int] = Field(default=None, gt=0)
    height: Optional[int] = Field(default=None, gt=0)

    @field_validator("prompt")
    @classmethod
    def prompt_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("prompt must contain non-whitespace characters")
        return value.strip()


class GenerateImageResponse(BaseModel):
    status: str
    prompt_id: str
    filename: str
    relative_path: str
    seed: int


class GenerateVideoRequest(BaseModel):
    yaml_file: str = Field(min_length=1)


class GenerateVideoResponse(BaseModel):
    status: str
    video_path: str
    duration: float
    resolution: str
