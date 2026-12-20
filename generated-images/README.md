# Local Image Service

This FastAPI service generates images with ComfyUI, removes backgrounds locally, and composes MP4 videos. Image endpoints save their results in this project's `images/` folder (or the configured `OUTPUT_DIR`).

## Prerequisites

- Windows
- Python 3.10 (64-bit), with ONNX Runtime support
- ComfyUI running at `http://127.0.0.1:8188`
- The `dreamshaper_8.safetensors` checkpoint installed in ComfyUI
- FFmpeg with `libx264` on `PATH` for video composition; check with `ffmpeg -version`

## Setup

Run these commands from this `generated-images/` directory:

```powershell
py -3.10 -m venv .venv310
.\.venv310\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv310\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

The service binds to `127.0.0.1:8000` by default. Configuration is read from `.env`. If `.env` already exists, keep it instead of copying over it. The separate `.venv310` preserves an existing `.venv` that may use Python 3.15, which does not currently support the required ONNX Runtime. The sibling `background-removal-service` directory is required.

## Exporting or replacing the workflow

1. Build and test a working workflow in ComfyUI.
2. Choose **Save (API Format)** / export the workflow JSON rather than the normal UI workflow.
3. Save the exported JSON as `workflows/image_generation_api.json`.
4. Update `config/workflow_mapping.json` with the node IDs and supported fields:
   - `prompt`: CLIP text encoder for positive text
   - `negative_prompt`: CLIP text encoder for negative text
   - `seed`: KSampler
   - `width` and `height`: latent image node
   - `batch_size`: latent image node
   - `output`: SaveImage node

Do not guess node IDs. Exported node IDs are local identifiers; this repository currently maps the inspected DreamShaper workflow as nodes `2`, `7`, `4`, `3`, and `6`.

The service clones the workflow in memory for every request. It sets batch size to `1`, updates the prompt and optional seed/size values, submits the workflow once, and never retries submission. If multiple images are returned, it deterministically selects the first image in the mapped output node's `images` list.

## API

Health check:

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health'
```

Generate:

```powershell
$body = @{ prompt = 'Futuristic SQL developer workspace, vertical 9:16, no text' } | ConvertTo-Json
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/generate-image' -Method Post -ContentType 'application/json' -Body $body
```

Optional request fields are `negative_prompt`, `seed`, `width`, and `height`. Width and height are applied only by the mapped workflow. A second concurrent request receives HTTP 409.

### Remove a background

In Postman, send `POST http://127.0.0.1:8000/remove-background` with **Body > raw > JSON**:

```json
{
  "image_path": "C:\\Users\\LEGION\\AI-Content-Factory\\generated-images\\images\\your-image.png"
}
```

Use an absolute local path; escape backslashes as shown. The response includes the path to a new transparent PNG in `images/`. The source is not modified. The first request downloads the approximately 176 MB U2-Net model; subsequent requests reuse it. ComfyUI is not needed for this endpoint.

The API has no authentication and can read images accessible to its Windows account. Keep it bound to `127.0.0.1` on a trusted machine.

### Generate a video

1. Copy `examples\video.yaml` to a new YAML file and adjust the image paths, animation, and output path. The example uses `images\background.png` and `images\Main-Mascot.png`; replace them if unavailable.
2. Restart the existing service after installing updated requirements.
3. In Postman, send `POST http://127.0.0.1:8000/generate-video` with **Body > raw > JSON**:

```json
{
  "yaml_file": "C:\\Users\\LEGION\\AI-Content-Factory\\generated-images\\examples\\video.yaml"
}
```

Alternatively, in PowerShell:

```powershell
$body = @{ yaml_file = (Resolve-Path .\examples\video.yaml).Path } | ConvertTo-Json
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/generate-video' -Method Post -ContentType 'application/json' -Body $body
```

The request waits for rendering to finish. The response includes `status`, the absolute `video_path`, `duration` in seconds, and `resolution`. Video composition does not require ComfyUI.

**YAML fields:**

- `video`: positive even `width` and `height`, positive integer `fps`, and positive `duration` in seconds. Duration times FPS must be a whole number of frames.
- `background`: path to an image, center-cropped to fill the output.
- `characters`: list of images in back-to-front drawing order; an empty list is allowed. Each has `image`, positive pixel `width` (height preserves aspect ratio), integer target coordinates `x` and `y`, and `animation`. Coordinates are relative to the upper-left corner and may be negative or off-screen.
- `animation`: `{type: static}` keeps the image at `x`, `y`. For `slide_in`, also provide integer `start_x`, `start_y`, nonnegative `start_time`, and positive `duration`, in seconds. The animation must finish within the video. Before it begins the image is at the start coordinates; it eases smoothly to the target, then remains there.
- `output`: path ending in `.mp4`. Missing parent directories are created; an existing output is never overwritten (HTTP 409).

Image and output paths can be absolute or relative to the YAML file's directory. The request's `yaml_file` must be an absolute path on the server. In YAML, use single quotes around Windows paths so backslashes are not interpreted as escapes. The service can read and write files accessible to its account, so only expose it to trusted local clients.

The service also accepts the nested format in the repository's `example.YAML`:

```yaml
video:
  name: example             # optional label
  width: 720
  height: 1280
  fps: 24
  duration: 4
background:
  image: '..\images\background.png'
  fit: cover
characters:
  - id: mascot              # optional label
    image: '..\images\Main-Mascot.png'
    width: 360
    position: {x: -360, y: 430}
    animation:
      type: slide_in
      start_time: 0.5
      duration: 1.5
      target: {x: 180, y: 430}
output:
  file: '..\videos\example.mp4'
```

In this format, `position` is the starting position for `slide_in` and the fixed position for `static`; `animation.target` is required only for `slide_in`. Only `fit: cover` is supported. `name` and `id` are labels and do not alter rendering. Keep each format internally consistent rather than mixing fields from the two formats.

Optional `effects` can be added to the nested `background` and character objects. See `examples\video_effects.yaml` for a complete configuration:

```yaml
background:
  image: '..\images\background.png'
  fit: cover
  effects:
    - {type: slow_zoom, start_scale: 1.0, end_scale: 1.08, start_time: 0.5, duration: 3}
    - {type: camera_pan, direction: right, distance: 30, start_time: 1, duration: 3}
characters:
  - id: mascot
    image: '..\images\Main-Mascot.png'
    width: 360
    position: {x: 180, y: 430}
    animation: {type: static}
    effects:
      - {type: idle_bounce, amplitude: 4, speed: 1.2, start_time: 1, duration: 2}
      - {type: fade_in, start_time: 0.5, duration: 1}
      - {type: fade_out, start_time: 3, duration: 1}
```

Effect `start_time` is in seconds and defaults to `0`; it must be within the video. Zoom and pan progress linearly for `duration` seconds, then hold their final values. Zoom scales are relative to the cover fit and must be at least `1`. Pan moves the camera viewport in the named direction (`left`, `right`, `up`, or `down`), by up to `distance` output pixels; it is clamped at image edges to avoid empty borders.

Bounce adds a vertical sine-wave offset of `amplitude` pixels at `speed` cycles per second, including during a slide. Its `duration` is optional: without it, bounce continues to the end of the video; with it, the offset holds its final value afterward. Fade effects require a positive `duration` and smoothly change opacity: `fade_in` hides the character before its start, and `fade_out` hides it after completion. Fades multiply the PNG's original transparency, including when both overlap. Effects are calculated at each frame's timestamp. Durations may extend beyond the end of the video, in which case only the portion inside the video is rendered.

Each object may use at most one effect of each type. Character effects can be combined with each other and with either animation. For the flat YAML format, background effects use `background_effects`; character effects use `effects`. Effects lists are optional and unknown effects are rejected.

Videos contain H.264 / yuv420p video only; no audio or subtitles are added. FFmpeg errors are reported in the service logs.

## Tests

```powershell
.\.venv310\Scripts\python.exe -m pytest -q
```
