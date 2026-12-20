# Background removal service

A separate local FastAPI service removes an image's background and saves a transparent PNG. The original image is never modified. The service runs the `u2net` model locally using CPU; ComfyUI is not required.

The image service also exposes this functionality at `http://127.0.0.1:8000/remove-background`, saving to its configured output directory. To use the combined API without starting this separate service, follow the [image service setup](../generated-images/README.md). The instructions below describe the optional standalone service on port 8001, which keeps its own output folder.

## Setup and start

Python 3.10 (64-bit) is installed on this machine. Use it rather than Python 3.15, for which the ONNX runtime is not currently available:

```powershell
cd C:\Users\LEGION\AI-Content-Factory\background-removal-service
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8001
```

The first request downloads the U2-Net model (approximately 176 MB) to the current user's `.u2net` cache and may take longer. Subsequent requests reuse the loaded model. Image data is processed locally; segmentation is automatic and may not perfectly preserve every detail.

## Postman

Send `POST http://127.0.0.1:8001/remove-background`, choosing **Body > raw > JSON**:

```json
{
  "image_path": "C:\\Users\\LEGION\\AI-Content-Factory\\generated-images\\images\\your-image.png"
}
```

Replace the example path with the absolute path of an image on the computer running the service. In JSON, Windows backslashes must be doubled. The result is a new uniquely named PNG in this service's `output` folder. The response includes its absolute `output_path`:

```json
{
  "status": "completed",
  "filename": "transparent_<id>.png",
  "output_path": "C:\\Users\\LEGION\\AI-Content-Factory\\background-removal-service\\output\\transparent_<id>.png"
}
```

`GET http://127.0.0.1:8001/health` reports whether the service is running and whether the model has been loaded. It does not initialize or download the model.

The API can read any image accessible to its Windows account and has no authentication. **Keep it bound to 127.0.0.1**, and only use it on a trusted machine.

## Test

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
