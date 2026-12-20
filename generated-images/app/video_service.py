import logging
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageOps, UnidentifiedImageError

from app.video_config import (
    Character,
    CameraPan,
    Composition,
    FadeIn,
    FadeOut,
    IdleBounce,
    SlideInAnimation,
    SlowZoom,
    VideoError,
    load_composition,
)

logger = logging.getLogger("video-service")


def position_at(character: Character, time_seconds: float) -> Tuple[int, int]:
    animation = character.animation
    if isinstance(animation, SlideInAnimation):
        progress = max(0.0, min(1.0, (time_seconds - animation.start_time) / animation.duration))
        progress = progress * progress * (3 - 2 * progress)
        x = round(animation.start_x + (character.x - animation.start_x) * progress)
        y = round(animation.start_y + (character.y - animation.start_y) * progress)
    else:
        x, y = character.x, character.y
    for effect in character.effects:
        if isinstance(effect, IdleBounce) and time_seconds >= effect.start_time:
            elapsed = time_seconds - effect.start_time
            if effect.duration is not None:
                elapsed = min(elapsed, effect.duration)
            y += round(effect.amplitude * math.sin(2 * math.pi * effect.speed * elapsed))
    return x, y


def opacity_at(character: Character, time_seconds: float) -> float:
    opacity = 1.0
    for effect in character.effects:
        if isinstance(effect, (FadeIn, FadeOut)):
            progress = max(0.0, min(1.0, (time_seconds - effect.start_time) / effect.duration))
            progress = progress * progress * (3 - 2 * progress)
            opacity *= progress if isinstance(effect, FadeIn) else 1 - progress
    return opacity


def apply_opacity(image: Image.Image, opacity: float) -> Image.Image:
    if opacity == 1:
        return image
    result = image.copy()
    result.putalpha(image.getchannel("A").point([round(value * opacity) for value in range(256)]))
    return result


def background_at(config: Composition, background: Image.Image, time_seconds: float) -> Image.Image:
    if not config.background_effects:
        return background.copy()

    width, height = config.video.width, config.video.height
    zoom = 1.0
    pan_x = pan_y = 0.0
    for effect in config.background_effects:
        progress = max(0.0, min(1.0, (time_seconds - effect.start_time) / effect.duration))
        if isinstance(effect, SlowZoom):
            zoom = effect.start_scale + (effect.end_scale - effect.start_scale) * progress
        elif isinstance(effect, CameraPan):
            distance = effect.distance * progress
            if effect.direction == "right":
                pan_x = distance
            elif effect.direction == "left":
                pan_x = -distance
            elif effect.direction == "down":
                pan_y = distance
            else:
                pan_y = -distance

    scale = max(width / background.width, height / background.height) * zoom
    source_width, source_height = width / scale, height / scale
    left = max(0.0, min(background.width - source_width, (background.width - source_width) / 2 + pan_x / scale))
    top = max(0.0, min(background.height - source_height, (background.height - source_height) / 2 + pan_y / scale))
    return background.transform(
        (width, height),
        Image.Transform.AFFINE,
        (1 / scale, 0, left, 0, 1 / scale, top),
        resample=Image.Resampling.BICUBIC,
    )


def resolve_path(base: Path, value: str) -> Path:
    try:
        path = Path(value)
        return (path if path.is_absolute() else base / path).resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise VideoError("Invalid image or output path.") from exc


def load_image(path: Path) -> Image.Image:
    try:
        with Image.open(path) as source:
            return ImageOps.exif_transpose(source).convert("RGBA")
    except FileNotFoundError as exc:
        raise VideoError(f"Image file not found: {path}") from exc
    except (OSError, ValueError, UnidentifiedImageError) as exc:
        raise VideoError(f"Cannot read image file: {path}") from exc


def prepare_assets(config: Composition, base: Path) -> Tuple[Image.Image, List[Image.Image], Path]:
    output = resolve_path(base, config.output)
    if output.suffix.lower() != ".mp4" or not output.name:
        raise VideoError("Output must be an MP4 file path.")
    if output.exists():
        raise VideoError("Output file already exists; choose a different output path.", 409)
    if output.parent.exists() and not output.parent.is_dir():
        raise VideoError("Output parent path is not a directory.")

    background = load_image(resolve_path(base, config.background))
    if not config.background_effects:
        background = ImageOps.fit(
            background, (config.video.width, config.video.height), method=Image.Resampling.LANCZOS
        )
    characters = []
    for character in config.characters:
        image = load_image(resolve_path(base, character.image))
        height = max(1, round(image.height * character.width / image.width))
        characters.append(image.resize((character.width, height), Image.Resampling.LANCZOS))
    return background, characters, output


def render_video(
    config: Composition, background: Image.Image, characters: List[Image.Image], output: Path
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise VideoError("FFmpeg was not found on PATH. Install FFmpeg and restart the service.", 503)

    temp_path = None
    process = None
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".mp4", delete=False) as temp:
            temp_path = Path(temp.name)
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{config.video.width}x{config.video.height}",
            "-r", str(config.video.fps), "-i", "pipe:0",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-f", "mp4", str(temp_path),
        ]
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors)
            assert process.stdin is not None
            try:
                for frame in range(round(config.video.duration * config.video.fps)):
                    time_seconds = frame / config.video.fps
                    canvas = background_at(config, background, time_seconds)
                    for character, image in zip(config.characters, characters):
                        opacity = opacity_at(character, time_seconds)
                        if opacity > 0:
                            canvas.alpha_composite(
                                apply_opacity(image, opacity), dest=position_at(character, time_seconds)
                            )
                    process.stdin.write(canvas.convert("RGB").tobytes())
            except BrokenPipeError:
                pass
            except BaseException:
                process.kill()
                process.wait()
                raise
            finally:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass
            return_code = process.wait()
            if return_code != 0:
                errors.seek(0)
                logger.error("FFmpeg failed: %s", errors.read().decode("utf-8", errors="replace")[-4000:])
                raise VideoError("FFmpeg could not encode the video. Check service logs.", 500)
        if temp_path.stat().st_size == 0:
            raise VideoError("FFmpeg produced an empty video.", 500)
        try:
            os.link(temp_path, output)
        except FileExistsError as exc:
            raise VideoError("Output file already exists; choose a different output path.", 409) from exc
    except VideoError:
        raise
    except OSError as exc:
        logger.exception("Video rendering or output file operation failed")
        raise VideoError("Could not render or save the video. Check service logs.", 500) from exc
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def generate_video_from_yaml(yaml_file: str) -> dict:
    config, base = load_composition(yaml_file)
    logger.info("Video YAML loaded")
    background, characters, output = prepare_assets(config, base)
    logger.info("Video assets validated")
    logger.info("Video rendering started")
    render_video(config, background, characters, output)
    logger.info("Video rendering completed: %s", output)
    return {
        "status": "completed",
        "video_path": str(output),
        "duration": config.video.duration,
        "resolution": f"{config.video.width}x{config.video.height}",
    }
