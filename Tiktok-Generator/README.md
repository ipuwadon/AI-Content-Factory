# AI Knowledge-to-TikTok Video Generator

Generate a music-backed vertical video from a text topic. Copilot CLI writes
short educational text scenes, ComfyUI creates related images, and FFmpeg
assembles the final video with background music.
There is no voice narration or automated publishing.

## Requirements

- Python 3.10 or later
- GitHub Copilot CLI installed, authenticated, and available on `PATH`
- ComfyUI running at `http://127.0.0.1:8188`
- The API-format workflow configured in `config.yaml`
- FFmpeg with the `subtitles` filter (libass) and FFprobe on `PATH`

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Configuration and usage

The configured ComfyUI workflow is
`C:\Users\LEGION\AI-Content-Factory\workflows\Generate-Image-from-Prompt.json`.
It uses positive prompt node `2`, negative prompt node `7`, image-size node `3`,
seed node `4`, and SaveImage node `6`. Update `config.yaml` when using a
different workflow.

Copilot creates a separate image prompt for each scene, based on that scene's
on-screen content. The image model is instructed to use simple visual metaphors
without embedded text; the educational text is added separately by FFmpeg.
ComfyUI image models can still misinterpret a prompt or generate stray lettering,
so review the resulting images and adjust the prompts or workflow if needed.

Edit `content/topic.txt`, then run:

```powershell
python src/orchestrator.py --content content/topic.txt
```

To generate and validate scene JSON without generating images or video:

```powershell
python src/orchestrator.py --content content/topic.txt --dry-run
```

The default reading speed is 120 words per minute with a minimum of four
seconds per scene. Shorter videos are extended to 75 seconds without shortening
the reading time. If the text needs over 90 seconds, the app requests a revised
script and fails explicitly if it still cannot fit. These values can be changed
in the `text_timing` section of `config.yaml`; `target_seconds` must be 60–90.
Scene boundaries are aligned to video frames.

Scene text is displayed near the bottom of the video with a small outlined
font, leaving the central image visible. Existing MP4s are not changed; rerun
the generator to render a video with the updated layout.

Put your background music files in `content/music/`, for example
`background1.mp3` and `background2.mp3`. Supported extensions are MP3, WAV,
M4A, AAC, OGG, and FLAC. Each video randomly selects one file; the selected
path is recorded in the run log. Short tracks loop until the video ends, and
long tracks are trimmed. The renderer applies a fade at the start and end.
An unreadable or invalid selected file causes an error rather than switching
tracks silently. Change `paths.music_library_dir` in `config.yaml` to use a
different folder.

If the folder is missing or has no supported files, the application randomly
generates one of three local instrumental styles: the original, a slower calm
version, or a faster upbeat version. The chosen style is recorded in the run
log. User music files take priority over these generated styles and files in the default
folder are ignored by Git. Use only music you have the rights to use and check
platform rules before uploading; automated copyright detection may still flag it.

The Copilot CLI is run with read-only `view` as its only available tool by
default. `--config` selects another configuration file; relative paths inside
that file are resolved relative to its directory.

## Outputs

- `content/scene.json`: generated educational scenes
- `generated/images/`: images retrieved using the ComfyUI API
- `generated/music/background.wav`: locally synthesized fallback, when needed
- `generated/subtitles/overlay.srt`: scene text and timing
- `generated/videos/tiktok_<title-slug>.mp4`: H.264/AAC video
- `generated/logs/run.log`: execution log

Older files in output folders can remain from previous runs; use the paths
reported in the latest run log. Review the content, images, text timing,
music, and video before manually uploading.

## Tests

```powershell
python -m unittest discover -s tests -v
```
