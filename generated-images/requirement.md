# Requirements: Local ComfyUI Image Generation Service (PoC)

## 1. Objective
Build a small **Python FastAPI service** that accepts a text prompt, submits **one image-generation job at a time** to an already-running local ComfyUI instance, waits for completion, and copies the generated image into this project's existing `generated-images/images/` folder.

This is a standalone image-generation component for a future Video Factory workflow. **Do not implement** animation, voice, video assembly, TikTok publishing, user authentication, or cloud deployment in this PoC.

## 2. Existing environment and assumptions
- Operating system: Windows; commands in this document use **PowerShell**.
- ComfyUI portable distribution: `ComfyUI_windows_portable_nvidia_cu126`, **already started by the user**.
- ComfyUI API base URL: configurable; default `http://127.0.0.1:8188` (verify actual host/port).
- Project folder `generated-images/` **already exists**. Preserve it and existing contents.
- Run this service in a **separate Python virtual environment (`.venv`)**. Do not alter ComfyUI's bundled Python environment.
- An existing ComfyUI workflow and model are assumed, but their exact node IDs, checkpoint, and supported resolution **must be inspected**, not guessed.

## 3. Scope and functional requirements

### FR-01: Start local API
- Use Python 3.11+ (or a version compatible with installed dependencies), FastAPI and Uvicorn.
- Bind to `127.0.0.1` by default; service port configurable (suggested `8000`).
- Load settings from `.env` (with `.env.example` committed); no hard-coded absolute machine paths.
- Expose `GET /health` reporting service health and whether ComfyUI is reachable (do not claim the generation workflow is valid merely because ComfyUI responds).

### FR-02: Generate one image per request
- Expose `POST /generate-image` accepting JSON with:
  - `prompt`: required, non-empty string.
  - `negative_prompt`: optional string, if supported by the chosen workflow.
  - `seed`: optional integer; generate a new random seed when omitted.
  - `width`, `height`: optional positive integers; only apply if compatible with workflow/model.
- Validate input and return clear 4xx responses for invalid requests.
- For PoC, handle **one generation at a time** via an explicit concurrency lock; reject a simultaneous request with HTTP 409 and a helpful message. Set workflow batch size to 1 if supported.
- Generate **exactly one saved image** for each successful request. If workflow produces multiple output images, select one deterministically and document the rule.

### FR-03: Use the actual ComfyUI workflow
- Require an **API-format exported workflow JSON** at `workflows/image_generation_api.json`.
- Document how to export the existing working ComfyUI workflow in API format.
- On initialization, inspect/validate node IDs and supported inputs for prompt, negative prompt, seed, size, and output. Do **not** invent node IDs or assume a particular model.
- Make node mapping configurable (e.g. `config/workflow_mapping.json`) or clearly documented constants after inspecting the exported workflow.
- Preserve the original workflow file; clone its JSON in memory for each request before modifying input values.
- Submit the workflow to `POST /prompt` and capture the returned `prompt_id`.

### FR-04: Track completion and retrieve output
- Wait for **this request's** `prompt_id` using `GET /history/{prompt_id}` polling (simple PoC approach).
- Implement configurable poll interval and maximum timeout; distinguish queued/running, failed, and timed-out jobs.
- Read the saved image metadata from the completed job's output node (filename, subfolder, type).
- Retrieve image bytes via ComfyUI `GET /view` using returned metadata. **Never** pick the newest file in ComfyUI's global output directory.
- Check successful HTTP response, nonempty bytes, and expected image content before saving.

### FR-05: Save image inside project
- Save to `<project-root>/generated-images/` using a safe unique name, for example `image_YYYYMMDD_HHMMSS_<short-id>.png` (preserve actual returned format if not PNG).
- Write to a temporary file and rename only after successful download to avoid partially saved outputs.
- Never overwrite or delete existing images. Do not move/delete ComfyUI's original output.
- Resolve output paths relative to the project root, not the shell's current working directory.
- Return `prompt_id`, `status`, `filename`, `relative_path`, and `seed` in JSON. Include a local preview URL only if a safe preview endpoint is implemented.

### FR-06: Errors and logging
- Handle ComfyUI unreachable, invalid workflow, submission rejection, execution failure, timeout, missing image output, and file-write failure.
- Return actionable but non-sensitive error messages; avoid exposing stack traces to API clients.
- Log job ID, prompt ID, state transitions, elapsed time, and output path; do not log secrets.
- Do not silently retry image generation: retries may produce duplicate jobs.

## 4. Suggested project structure

```text
project-root/
├── requirement.md
├── .env.example
├── .gitignore
├── README.md
├── requirements.txt
├── main.py
├── app/
│   ├── config.py
│   ├── schemas.py
│   ├── comfyui_client.py
│   └── image_service.py
├── config/
│   └── workflow_mapping.json
├── workflows/
│   └── image_generation_api.json   # export from the user's working ComfyUI
├── generated-images/              # already exists; keep existing files
└── tests/
    └── test_image_service.py
```

Do not create a second `generated-images` directory or add unnecessary infrastructure.

## 5. API contract

### `GET /health`
Example response (illustrative):
```json
{"service":"ok","comfyui":"reachable"}
```

### `POST /generate-image`
Example request:
```json
{
  "prompt": "A professional SQL developer working at a modern workstation, cinematic blue lighting, vertical composition, no text",
  "negative_prompt": "blurry, watermark, distorted text",
  "seed": 12345
}
```
Example success response (illustrative, not a real generated result):
```json
{
  "status": "completed",
  "prompt_id": "<comfyui-prompt-id>",
  "filename": "image_20261210_120000_a1b2c3.png",
  "relative_path": "generated-images/image_20261210_120000_a1b2c3.png",
  "seed": 12345
}
```

Use a **synchronous request/response experience** for this initial PoC: the endpoint waits until generation completes or times out. A background-job API is out of scope.

## 6. Configuration

`.env.example` should document at least:
```dotenv
COMFYUI_BASE_URL=http://127.0.0.1:8188
SERVICE_HOST=127.0.0.1
SERVICE_PORT=8000
COMFYUI_POLL_INTERVAL_SECONDS=2
COMFYUI_TIMEOUT_SECONDS=180
OUTPUT_DIR=generated-images
WORKFLOW_PATH=workflows/image_generation_api.json
WORKFLOW_MAPPING_PATH=config/workflow_mapping.json
```

All path inputs must be validated and constrained to intended project paths.

## 7. Setup and run (PowerShell)

```powershell
# Run from the project root
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Use the venv Python executable directly, so PowerShell activation policy changes are unnecessary. The AI implementer must create `requirements.txt`, `.env.example`, and a working README before these commands are used.

Example API call:
```powershell
$body = @{ prompt = 'Futuristic SQL developer workspace, vertical 9:16, no text' } | ConvertTo-Json
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/generate-image' -Method Post -ContentType 'application/json' -Body $body
```

## 8. Acceptance criteria
1. The service starts using `.venv` without modifying the portable ComfyUI installation.
2. `GET /health` correctly distinguishes ComfyUI reachable from unreachable.
3. Given a valid exported workflow and prompt, one request generates one image.
4. The image appears under the project's **existing** `generated-images/` directory.
5. The response identifies the saved file and the correct ComfyUI `prompt_id`.
6. Existing generated images are not overwritten or deleted.
7. A failed or timed-out job returns a clear error and leaves no partial output file.
8. Two simultaneous requests do not start two generations; the second receives HTTP 409.
9. A second successful request saves a new, uniquely named image.
10. Tests mock ComfyUI responses for success, rejection, timeout, missing output, and unavailable server.

## 9. Implementation instructions for coding AI
1. Inspect the current project tree and preserve existing files.
2. Ask for the **exported API workflow JSON** if missing; do not claim end-to-end generation works without it.
3. Inspect workflow node IDs, model constraints, and SaveImage output; document the mapping.
4. Implement minimal modules, dependencies, validation, API, and tests.
5. Provide setup instructions and run tests locally.
6. If ComfyUI is not accessible from the implementation environment, clearly mark integration testing as pending rather than simulating success.
7. Keep scope limited to **text prompt → one ComfyUI image → copy into project**.

## 10. Later enhancements (not in PoC)
- Consistent character generation across multiple images.
- Presets for TikTok portrait imagery (9:16), subject to model-compatible sizes.
- Batch jobs, queue dashboard, image metadata database.
- Animation/video/voice/subtitle generation and publishing.

## References
- [ComfyUI Server Routes](https://docs.comfy.org/development/comfyui-server/comms_routes)
- [ComfyUI API Examples](https://docs.comfy.org/development/comfyui-server/api-examples)
