import math
from pathlib import Path
from typing import Annotated, List, Literal, Optional, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class VideoError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


class ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class VideoSettings(ConfigModel):
    width: int = Field(strict=True, gt=0, multiple_of=2)
    height: int = Field(strict=True, gt=0, multiple_of=2)
    fps: int = Field(strict=True, gt=0)
    duration: float = Field(strict=True, gt=0)

    @model_validator(mode="after")
    def check_frame_count(self):
        frames = self.duration * self.fps
        if not math.isfinite(frames) or not math.isclose(frames, round(frames), rel_tol=0, abs_tol=1e-7) or frames < 1:
            raise ValueError("duration multiplied by fps must be a positive whole number of frames")
        return self


class StaticAnimation(ConfigModel):
    type: Literal["static"]


class SlideInAnimation(ConfigModel):
    type: Literal["slide_in"]
    start_x: int = Field(strict=True, ge=-(2**31), le=2**31 - 1)
    start_y: int = Field(strict=True, ge=-(2**31), le=2**31 - 1)
    start_time: float = Field(strict=True, ge=0)
    duration: float = Field(strict=True, gt=0)


Animation = Annotated[Union[StaticAnimation, SlideInAnimation], Field(discriminator="type")]


class IdleBounce(ConfigModel):
    type: Literal["idle_bounce"]
    amplitude: float = Field(strict=True, ge=0)
    speed: float = Field(strict=True, gt=0)
    start_time: float = Field(default=0.0, strict=True, ge=0)
    duration: Optional[float] = Field(default=None, strict=True, gt=0)


class FadeIn(ConfigModel):
    type: Literal["fade_in"]
    start_time: float = Field(default=0.0, strict=True, ge=0)
    duration: float = Field(strict=True, gt=0)


class FadeOut(ConfigModel):
    type: Literal["fade_out"]
    start_time: float = Field(default=0.0, strict=True, ge=0)
    duration: float = Field(strict=True, gt=0)


CharacterEffect = Annotated[Union[IdleBounce, FadeIn, FadeOut], Field(discriminator="type")]


class SlowZoom(ConfigModel):
    type: Literal["slow_zoom"]
    start_scale: float = Field(strict=True, ge=1)
    end_scale: float = Field(strict=True, ge=1)
    start_time: float = Field(default=0.0, strict=True, ge=0)
    duration: float = Field(strict=True, gt=0)


class CameraPan(ConfigModel):
    type: Literal["camera_pan"]
    direction: Literal["left", "right", "up", "down"]
    distance: float = Field(strict=True, ge=0)
    start_time: float = Field(default=0.0, strict=True, ge=0)
    duration: float = Field(strict=True, gt=0)


BackgroundEffect = Annotated[Union[SlowZoom, CameraPan], Field(discriminator="type")]


class Character(ConfigModel):
    image: str = Field(min_length=1)
    width: int = Field(strict=True, gt=0)
    x: int = Field(strict=True, ge=-(2**31), le=2**31 - 1)
    y: int = Field(strict=True, ge=-(2**31), le=2**31 - 1)
    animation: Animation
    effects: List[CharacterEffect] = Field(default_factory=list)


class Composition(ConfigModel):
    video: VideoSettings
    background: str = Field(min_length=1)
    background_effects: List[BackgroundEffect] = Field(default_factory=list)
    characters: List[Character]
    output: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_timeline(self):
        types = [effect.type for effect in self.background_effects]
        if len(types) != len(set(types)):
            raise ValueError("background effects must not repeat the same type")
        if any(effect.start_time >= self.video.duration for effect in self.background_effects):
            raise ValueError("background effects must start within the video duration")
        for character in self.characters:
            types = [effect.type for effect in character.effects]
            if len(types) != len(set(types)):
                raise ValueError("character effects must not repeat the same type")
            if any(effect.start_time >= self.video.duration for effect in character.effects):
                raise ValueError("character effects must start within the video duration")
            animation = character.animation
            if isinstance(animation, SlideInAnimation):
                if animation.start_time >= self.video.duration or (
                    animation.start_time + animation.duration > self.video.duration + 1e-9
                ):
                    raise ValueError("slide_in must start and finish within the video duration")
        return self


class NamedVideoSettings(VideoSettings):
    name: Optional[str] = Field(default=None, min_length=1)


class Position(ConfigModel):
    x: int = Field(strict=True, ge=-(2**31), le=2**31 - 1)
    y: int = Field(strict=True, ge=-(2**31), le=2**31 - 1)


class PositionedSlideIn(ConfigModel):
    type: Literal["slide_in"]
    start_time: float = Field(strict=True, ge=0)
    duration: float = Field(strict=True, gt=0)
    target: Position


PositionedAnimation = Annotated[
    Union[StaticAnimation, PositionedSlideIn], Field(discriminator="type")
]


class PositionedCharacter(ConfigModel):
    id: Optional[str] = Field(default=None, min_length=1)
    image: str = Field(min_length=1)
    width: int = Field(strict=True, gt=0)
    position: Position
    animation: PositionedAnimation
    effects: List[CharacterEffect] = Field(default_factory=list)


class Background(ConfigModel):
    image: str = Field(min_length=1)
    fit: Literal["cover"]
    effects: List[BackgroundEffect] = Field(default_factory=list)


class VideoOutput(ConfigModel):
    file: str = Field(min_length=1)


class PositionedComposition(ConfigModel):
    video: NamedVideoSettings
    background: Background
    characters: List[PositionedCharacter]
    output: VideoOutput

    def to_composition(self) -> Composition:
        characters = []
        for character in self.characters:
            animation = character.animation
            if isinstance(animation, PositionedSlideIn):
                position = animation.target
                normalized_animation = SlideInAnimation(
                    type="slide_in",
                    start_x=character.position.x,
                    start_y=character.position.y,
                    start_time=animation.start_time,
                    duration=animation.duration,
                )
            else:
                position = character.position
                normalized_animation = animation
            characters.append(Character(
                image=character.image,
                width=character.width,
                x=position.x,
                y=position.y,
                animation=normalized_animation,
                effects=character.effects,
            ))
        return Composition(
            video=VideoSettings(**self.video.model_dump(exclude={"name"})),
            background=self.background.image,
            background_effects=self.background.effects,
            characters=characters,
            output=self.output.file,
        )


def load_composition(yaml_file: str) -> tuple[Composition, Path]:
    path = Path(yaml_file)
    if not path.is_absolute():
        raise VideoError("yaml_file must be an absolute local path.")
    try:
        path = path.resolve()
        with path.open("r", encoding="utf-8") as file:
            data = yaml.safe_load(file)
    except FileNotFoundError as exc:
        raise VideoError("YAML configuration file was not found.", 404) from exc
    except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
        raise VideoError("Could not read the YAML configuration file.") from exc
    except yaml.YAMLError as exc:
        raise VideoError("Invalid YAML syntax.") from exc
    try:
        if isinstance(data, dict) and isinstance(data.get("background"), dict):
            return PositionedComposition.model_validate(data).to_composition(), path.parent
        return Composition.model_validate(data), path.parent
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first["loc"]) or "configuration"
        raise VideoError(f"Invalid {location}: {first['msg']}") from exc
