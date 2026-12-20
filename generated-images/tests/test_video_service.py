import json
import shutil
import subprocess

import pytest
import yaml
from fastapi.testclient import TestClient
from PIL import Image

import main
from app import video_service
from app.video_config import Character, Composition, load_composition


@pytest.fixture
def composition(tmp_path):
    Image.new("RGB", (64, 64), "blue").save(tmp_path / "background.png")
    Image.new("RGBA", (8, 8), (255, 0, 0, 255)).save(tmp_path / "character.png")
    Image.new("RGBA", (8, 8), (0, 255, 0, 128)).save(tmp_path / "transparent.png")
    return {
        "video": {"width": 64, "height": 64, "fps": 4, "duration": 2},
        "background": "background.png",
        "characters": [{
            "image": "character.png",
            "width": 8,
            "x": 40,
            "y": 24,
            "animation": {
                "type": "slide_in", "start_x": -8, "start_y": 24,
                "start_time": 0.5, "duration": 1,
            },
        }, {
            "image": "transparent.png", "width": 8, "x": 8, "y": 40,
            "animation": {"type": "static"},
        }],
        "output": "output/result.mp4",
    }


def send(client, tmp_path, config):
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return client.post("/generate-video", json={"yaml_file": str(path)})


@pytest.fixture
def nested_composition(composition):
    return {
        "video": {**composition["video"], "name": "sample"},
        "background": {"image": "background.png", "fit": "cover"},
        "characters": [
            {
                "id": "moving", "image": "character.png", "width": 8,
                "position": {"x": -8, "y": 24},
                "animation": {
                    "type": "slide_in", "start_time": 0.5, "duration": 1,
                    "target": {"x": 40, "y": 24},
                },
            },
            {
                "id": "static", "image": "transparent.png", "width": 8,
                "position": {"x": 8, "y": 40}, "animation": {"type": "static"},
            },
        ],
        "output": {"file": "output/result.mp4"},
    }


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_nested_yaml_format_renders_and_maps_positions(tmp_path, nested_composition):
    response = send(TestClient(main.app), tmp_path, nested_composition)
    assert response.status_code == 200, response.text
    assert (tmp_path / "output" / "result.mp4").is_file()
    parsed, base = load_composition(str(tmp_path / "config.yaml"))
    assert base == tmp_path
    moving, static = parsed.characters
    assert video_service.position_at(moving, 0) == (-8, 24)
    assert video_service.position_at(moving, 1.5) == (40, 24)
    assert video_service.position_at(moving, 2) == (40, 24)
    assert video_service.position_at(static, 0) == (8, 40)


@pytest.mark.parametrize(
    "change",
    [
        lambda c: c["background"].update(fit="contain"),
        lambda c: c["characters"][0]["animation"].pop("target"),
        lambda c: c["characters"][0]["position"].update(x="left"),
        lambda c: c["characters"][0]["animation"].update(duration=3),
    ],
)
def test_nested_yaml_rejects_invalid_values(tmp_path, nested_composition, change):
    change(nested_composition)
    response = send(TestClient(main.app), tmp_path, nested_composition)
    assert response.status_code == 422
    assert not (tmp_path / "output" / "result.mp4").exists()


def test_effects_change_background_and_character_positions(composition):
    composition["background_effects"] = [
        {"type": "slow_zoom", "start_scale": 1, "end_scale": 2, "duration": 2},
        {"type": "camera_pan", "direction": "right", "distance": 8, "duration": 2},
    ]
    composition["characters"][1]["effects"] = [
        {"type": "idle_bounce", "amplitude": 4, "speed": 1},
    ]
    config = Composition.model_validate(composition)
    background = Image.new("RGBA", (96, 64))
    for x in range(background.width):
        for y in range(background.height):
            background.putpixel((x, y), (x * 2, y * 3, 0, 255))

    start = video_service.background_at(config, background, 0)
    end = video_service.background_at(config, background, 2)
    assert start.size == end.size == (64, 64)
    assert end.getpixel((32, 32))[0] > start.getpixel((32, 32))[0]
    assert end.getpixel((60, 32))[0] < start.getpixel((60, 32))[0]
    static = config.characters[1]
    assert video_service.position_at(static, 0) == (8, 40)
    assert video_service.position_at(static, 0.25) == (8, 44)
    assert video_service.position_at(static, 0.75) == (8, 36)
    moving = config.characters[0].model_copy(update={"effects": static.effects})
    assert video_service.position_at(moving, 0.75) == (0, 20)


def test_effect_start_times_and_fades_preserve_alpha(composition):
    composition["background_effects"] = [
        {"type": "slow_zoom", "start_scale": 1, "end_scale": 2, "start_time": 0.5, "duration": 1},
        {"type": "camera_pan", "direction": "right", "distance": 8, "start_time": 0.5, "duration": 1},
    ]
    composition["characters"][1]["effects"] = [
        {"type": "idle_bounce", "amplitude": 4, "speed": 1, "start_time": 0.5, "duration": 0.5},
        {"type": "fade_in", "start_time": 0.5, "duration": 0.5},
        {"type": "fade_out", "start_time": 1.25, "duration": 0.5},
    ]
    config = Composition.model_validate(composition)
    background = Image.new("RGBA", (96, 64))
    for x in range(background.width):
        for y in range(background.height):
            background.putpixel((x, y), (x * 2, y * 3, 0, 255))
    before = video_service.background_at(config, background, 0)
    assert before.tobytes() == video_service.background_at(config, background, 0.5).tobytes()
    assert before.tobytes() != video_service.background_at(config, background, 1).tobytes()
    assert video_service.background_at(config, background, 1.5).tobytes() == video_service.background_at(config, background, 2).tobytes()
    character = config.characters[1]
    assert video_service.position_at(character, 0.25) == (8, 40)
    assert video_service.position_at(character, 0.75) == (8, 44)
    assert video_service.position_at(character, 1.25) == (8, 40)
    assert video_service.opacity_at(character, 0.25) == 0
    assert video_service.opacity_at(character, 0.75) == pytest.approx(0.5)
    assert video_service.opacity_at(character, 1.1) == 1
    assert video_service.opacity_at(character, 1.5) == pytest.approx(0.5)
    assert video_service.opacity_at(character, 1.75) == 0
    original = Image.new("RGBA", (1, 1), (255, 0, 0, 128))
    faded = video_service.apply_opacity(original, 0.5)
    assert faded.getpixel((0, 0)) == (255, 0, 0, 64)
    assert original.getpixel((0, 0))[3] == 128


def test_overlapping_fades_multiply(composition):
    composition["characters"][1]["effects"] = [
        {"type": "fade_in", "duration": 2},
        {"type": "fade_out", "duration": 2},
    ]
    character = Composition.model_validate(composition).characters[1]
    assert video_service.opacity_at(character, 1) == pytest.approx(0.25)


@pytest.mark.parametrize("direction", ["left", "right", "up", "down"])
def test_background_effects_cover_frame_at_extreme_pan(composition, direction):
    composition["background_effects"] = [
        {"type": "slow_zoom", "start_scale": 1, "end_scale": 2, "duration": 1},
        {"type": "camera_pan", "direction": direction, "distance": 1000, "duration": 1},
    ]
    config = Composition.model_validate(composition)
    background = Image.new("RGBA", (96, 64), (220, 220, 220, 255))
    for time in (0, 0.25, 0.5, 1, 1.5):
        frame = video_service.background_at(config, background, time)
        assert frame.size == (64, 64)
        assert frame.getextrema() == ((220, 220), (220, 220), (220, 220), (255, 255))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_fades_render_at_video_fps_on_transparent_png(tmp_path, nested_composition):
    nested_composition["characters"][1]["effects"] = [
        {"type": "fade_in", "start_time": 0, "duration": 0.5},
        {"type": "fade_out", "start_time": 1, "duration": 0.5},
    ]
    nested_composition["characters"][0]["effects"] = [
        {"type": "idle_bounce", "amplitude": 2, "speed": 1},
        {"type": "fade_in", "start_time": 0, "duration": 0.5},
    ]
    response = send(TestClient(main.app), tmp_path, nested_composition)
    assert response.status_code == 200, response.text
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", response.json()["video_path"],
         "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
        capture_output=True, check=True,
    ).stdout
    frame_size = 64 * 64 * 3

    def green(frame):
        return raw[frame * frame_size + (42 * 64 + 10) * 3 + 1]

    assert green(0) < 20
    assert 40 < green(1) < 90
    assert green(2) > 100
    assert green(4) > 100
    assert 40 < green(5) < 90
    assert green(6) < 20


@pytest.mark.parametrize(
    "effect",
    [
        {"type": "fade_in", "duration": 0},
        {"type": "fade_out", "duration": 1, "start_time": -1},
        {"type": "idle_bounce", "amplitude": 2, "speed": 1, "duration": -1},
        {"type": "fade_in", "duration": 1, "start_time": 2},
        {"type": "fade_in", "duration": float("inf")},
        {"type": "unsupported", "duration": 1},
    ],
)
def test_invalid_character_effects_are_rejected(tmp_path, nested_composition, effect):
    nested_composition["characters"][0]["effects"] = [effect]
    assert send(TestClient(main.app), tmp_path, nested_composition).status_code == 422


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_nested_effects_are_rendered(tmp_path, nested_composition):
    nested_composition["background"]["effects"] = [
        {"type": "slow_zoom", "start_scale": 1, "end_scale": 1.08, "duration": 2},
        {"type": "camera_pan", "direction": "right", "distance": 8, "duration": 2},
    ]
    nested_composition["characters"][1]["effects"] = [
        {"type": "idle_bounce", "amplitude": 4, "speed": 1},
    ]
    response = send(TestClient(main.app), tmp_path, nested_composition)
    assert response.status_code == 200, response.text
    config, _ = load_composition(str(tmp_path / "config.yaml"))
    assert len(config.background_effects) == 2
    assert video_service.position_at(config.characters[1], 0.25) == (8, 44)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", response.json()["video_path"],
         "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
        capture_output=True, check=True,
    ).stdout
    frame_size = 64 * 64 * 3
    # The semi-transparent green static character moves down four pixels at frame 1.
    offset = frame_size + (50 * 64 + 10) * 3
    assert raw[offset + 1] > 80
    offset = 50 * 64 * 3 + 10 * 3
    assert raw[offset + 1] < 30


@pytest.mark.parametrize(
    "effects",
    [
        [{"type": "slow_zoom", "start_scale": 0.9, "end_scale": 1, "duration": 2}],
        [{"type": "camera_pan", "direction": "diagonal", "distance": 2, "duration": 2}],
        [{"type": "other"}],
        [{"type": "camera_pan", "direction": "right", "distance": 2, "duration": 2}] * 2,
    ],
)
def test_invalid_background_effects_are_rejected(tmp_path, nested_composition, effects):
    nested_composition["background"]["effects"] = effects
    response = send(TestClient(main.app), tmp_path, nested_composition)
    assert response.status_code == 422


def test_invalid_bounce_is_rejected(tmp_path, nested_composition):
    nested_composition["characters"][1]["effects"] = [
        {"type": "idle_bounce", "amplitude": 4, "speed": 0},
    ]
    response = send(TestClient(main.app), tmp_path, nested_composition)
    assert response.status_code == 422


def test_slide_in_interpolation_and_static(composition):
    character = Character.model_validate(composition["characters"][0])
    assert video_service.position_at(character, 0) == (-8, 24)
    assert video_service.position_at(character, 0.75) == (0, 24)
    assert video_service.position_at(character, 1) == (16, 24)
    assert video_service.position_at(character, 1.5) == (40, 24)
    assert video_service.position_at(character, 2) == (40, 24)
    static = Character.model_validate(composition["characters"][0] | {"animation": {"type": "static"}})
    assert video_service.position_at(static, 0) == (40, 24)


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg required")
def test_real_video_endpoint_animation_and_encoding(tmp_path, composition):
    response = send(TestClient(main.app), tmp_path, composition)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data == {
        "status": "completed", "video_path": str(tmp_path / "output" / "result.mp4"),
        "duration": 2, "resolution": "64x64",
    }
    video = data["video_path"]
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=codec_name,pix_fmt,width,height,nb_frames,r_frame_rate,duration",
         "-of", "json", video], capture_output=True, check=True, text=True,
    )
    info = json.loads(probe.stdout)["streams"][0]
    assert (info["codec_name"], info["pix_fmt"]) == ("h264", "yuv420p")
    assert (info["width"], info["height"], info["nb_frames"], info["r_frame_rate"]) == (64, 64, "8", "4/1")
    assert float(info["duration"]) == 2
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", video, "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
        capture_output=True, check=True,
    ).stdout
    frame_size = 64 * 64 * 3

    def pixel(frame, x, y):
        offset = frame * frame_size + (y * 64 + x) * 3
        return tuple(raw[offset:offset + 3])

    assert pixel(0, 42, 26)[2] > 200
    assert pixel(4, 18, 26)[0] > 200
    assert pixel(6, 42, 26)[0] > 200
    assert pixel(7, 42, 26)[0] > 200
    blended = pixel(7, 10, 42)
    assert 90 < blended[1] < 170 and 90 < blended[2] < 170
    conflict = send(TestClient(main.app), tmp_path, composition)
    assert conflict.status_code == 409


@pytest.mark.parametrize(
    "change, expected",
    [
        (lambda c: c.update(background="missing.png"), "Image file not found"),
        (lambda c: c["characters"][0]["animation"].update(type="spin"), "animation"),
        (lambda c: c["characters"][0]["animation"].update(start_time=2), "slide_in"),
        (lambda c: c["characters"][0].update(x="left"), "x"),
        (lambda c: c["video"].update(width=63), "width"),
        (lambda c: c["video"].update(duration=1.1), "frames"),
        (lambda c: c.update(output="movie.avi"), "MP4"),
    ],
)
def test_invalid_composition(tmp_path, composition, change, expected):
    change(composition)
    response = send(TestClient(main.app), tmp_path, composition)
    assert response.status_code == 422
    assert expected.lower() in response.json()["detail"].lower()
    assert not (tmp_path / "output" / "result.mp4").exists()


def test_invalid_yaml_and_missing_config(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("video: [", encoding="utf-8")
    client = TestClient(main.app)
    assert client.post("/generate-video", json={"yaml_file": str(path)}).status_code == 422
    assert client.post("/generate-video", json={"yaml_file": str(tmp_path / "missing.yaml")}).status_code == 404
    assert client.post("/generate-video", json={"yaml_file": "relative.yaml"}).status_code == 422


def test_missing_ffmpeg_and_encoder_failure_leave_no_output(tmp_path, composition, monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(video_service.shutil, "which", lambda name: None)
    response = send(client, tmp_path, composition)
    assert response.status_code == 503
    assert not (tmp_path / "output" / "result.mp4").exists()

    monkeypatch.setattr(video_service.shutil, "which", lambda name: str(tmp_path / "not-ffmpeg.exe"))
    response = send(client, tmp_path, composition)
    assert response.status_code == 500
    assert not (tmp_path / "output" / "result.mp4").exists()
    assert not list((tmp_path / "output").glob("*.mp4"))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg required")
def test_ffmpeg_nonzero_exit_cleans_up(tmp_path, composition, monkeypatch):
    popen = subprocess.Popen

    def failing_encoder(command, **kwargs):
        command[command.index("libx264")] = "nonexistent_encoder"
        return popen(command, **kwargs)

    monkeypatch.setattr(video_service.subprocess, "Popen", failing_encoder)
    response = send(TestClient(main.app), tmp_path, composition)
    assert response.status_code == 500
    assert not list((tmp_path / "output").glob("*.mp4"))
