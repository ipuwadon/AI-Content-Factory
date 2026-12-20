# AI Knowledge-to-TikTok Video Generator - Implementation Specification

## Current scope amendment: music and on-screen text

The agreed current implementation **replaces narration** with background music
and concise educational text displayed over related
images. This amendment supersedes the earlier narration, TTS, speech-timed
subtitle, and audio-derived scene-duration requirements below; those sections
are retained as historical planning context, not the current behavior.

- [x] Generate short standalone educational text for each image scene.
- [x] Determine durations from configurable reading speed and scene minimums;
      align them to frames and target 60–90 seconds.
- [x] Randomly choose one of three local procedural instrumental styles when
      synthesizing music, retaining the original style.
- [x] Randomly select a user-provided track when the music library has supported
      files; loop or trim it to the video length and use synthesized music when
      the library is empty or missing.
- [x] Render the text and images with the instrumental in H.264/AAC.
- [x] Validate text timing, music output, and a multi-scene FFmpeg render.
- [ ] Complete a real ComfyUI end-to-end video and human visual/audio review.

The current setup and output paths are documented in [README.md](README.md).

## 1. Purpose

Build a Python application that converts a plain-text technical topic into a 60-90 second TikTok video.

The generated deliverables are:

- `content/scene.json`
- Scene image files
- Scene MP3 or WAV voice files
- `generated/subtitles/output.srt`
- `generated/subtitles/overlay.srt`
- `generated/videos/tiktok_*.mp4`

Human review is mandatory before publishing. Publishing automation is out of scope.

## 2. Confirmed Decisions

| Item | Decision |
|---|---|
| LLM provider | Copilot CLI |
| TTS provider | Edge TTS by default; Azure Speech and OpenAI TTS are optional adapters |
| Voice language | English, `en-US` |
| ComfyUI endpoint | `http://127.0.0.1:8188` |
| ComfyUI workflow | `C:\Users\LEGION\AI-Content-Factory\workflows\Generate-Image-from-Prompt.json` |
| Workflow positive prompt node | Node `2`, input `text` |
| Workflow negative prompt node | Node `7`, input `text` |
| Workflow image output node | Node `6`, output from `images` |
| Source image size | Workflow generates 512x512 |
| Final video | 1080x1920, H.264, AAC |
| Topic input | Plain-text file |
| Entry command | `python src/orchestrator.py --content content/topic.txt` |
| Duration source | Calculated from generated audio; never from LLM output |
| Subtitle source | Provider word boundaries; local faster-whisper for OpenAI TTS |
| Output naming | Slug derived from the generated title |

## 3. Success Criteria

The application is complete when this command produces all artifacts and a reviewable MP4:

```powershell
python src/orchestrator.py --content content/topic.txt
```

For the topic `Explain difference between EXISTS and IN`, the success result includes:

- [ ] Valid `content/scene.json`
- [ ] One image for every scene
- [ ] One voice file for every scene
- [ ] A synchronized `generated/subtitles/output.srt`
- [ ] A valid 1080x1920 H.264/AAC MP4
- [ ] A 60-90 second target duration without a manual edit
- [ ] No TikTok publishing step

## 4. Target Folder Structure

```text
Tiktok-Generator/
├── content/
│   └── topic.txt
├── generated/
│   ├── images/
│   ├── voices/
│   ├── subtitles/
│   └── videos/
├── prompts/
│   ├── system_prompt.md
│   ├── hook_library.md
│   └── style_guideline.md
├── src/
│   ├── __init__.py
│   ├── orchestrator.py
│   ├── llm_generator.py
│   ├── voice_generator.py
│   ├── comfyui_client.py
│   ├── subtitle_generator.py
│   ├── timeline_builder.py
│   ├── video_renderer.py
│   └── models.py
├── tests/
├── config.yaml
├── requirements.txt
└── SPECIFICATION.md
```

The workflow JSON is external to this repository as specified above. It must be configurable rather than hard-coded.

## 5. Configuration

Create `config.yaml` with the following sections:

- `llm`: Copilot CLI command, model, timeout, validation and duration retries, allowed tools
- `tts`: provider, voice, optional model, timeout, retries
- `comfyui`: base URL, workflow path and node IDs, timeout, polling interval, retries
- `video`: width, height, fps, codec, audio codec, image motion
- `subtitles`: max characters per line and lines per cue; timing comes from the TTS provider
- `logging`: level and output path
- `paths`: content, generated images, voices, subtitles, and videos

Never commit API keys or credentials. Use environment variables for optional Azure/OpenAI credentials.

## 6. Data Models

### Scene JSON

Required top-level fields:

- `title`: non-empty string
- `hook`: non-empty string
- `duration`: informational only and not used for timeline construction
- `scenes`: ordered list

Required scene fields:

- `sequence`: positive integer
- `voice`: non-empty string
- `overlay_text`: non-empty string
- `image_prompt`: non-empty string
- `image_style`: optional string

Validation rules:

- [ ] Reject missing or invalid required fields
- [ ] Reject duplicate or non-sequential scene numbers
- [ ] Strip Markdown code fences from LLM output
- [ ] Parse JSON only from a complete response
- [ ] Generate a second attempt if validation fails
- [ ] Preserve a clear error when JSON generation fails

### Timeline

Each timeline item contains:

- `scene`: scene sequence
- `start`: scene start in seconds
- `end`: scene end in seconds

Scene duration is the measured duration of its generated voice file.

## 7. Implementation Phases

### Phase A - Project Foundation

- [x] Create the target Python package folders
- [x] Add `config.yaml`
- [x] Add `requirements.txt`
- [x] Add setup and usage instructions
- [x] Define typed models and JSON validation
- [x] Implement configuration loading
- [x] Implement module-level logging
- [x] Implement bounded retry behavior

Acceptance:

- [x] Application starts with the required command and exposes the CLI options
- [x] Configuration and required files are validated before media processing
- [x] Errors identify the failing module and artifact

### Phase B - Content and Scene Generation

- [x] Read the topic text file
- [x] Add reusable system, hook, and style prompts
- [x] Invoke Copilot CLI from Python with only the read-only `view` tool available
- [x] Parse and validate strict JSON
- [x] Retry malformed or incomplete JSON
- [x] Write `content/scene.json`
- [x] Derive an output slug from the title

Prompt requirements:

- [x] Produce a strong hook
- [x] Produce a complete 60-90 second target script
- [x] Keep each scene short enough for narration
- [x] Produce overlay text and an explicit image prompt per scene
- [x] Use only JSON in the final LLM response

Acceptance:

- [ ] The sample topic generates scene JSON
- [x] Scene JSON passes all validation rules
- [x] The LLM's `duration` field is never used to control timelines

### Phase C - Replaceable TTS Providers

- [x] Implement a TTS provider interface
- [x] Implement Edge TTS as the default provider
- [x] Generate one voice file per scene
- [x] Save files as `scene_1.mp3`, `scene_2.mp3`, and so on
- [x] Support English `en-US`
- [x] Return the absolute output path and word-boundary timings
- [x] Verify each output file with FFprobe

Provider replacement:

- [x] Azure Speech adapter with word-boundary timestamps
- [x] OpenAI TTS adapter with optional local faster-whisper alignment
- [x] Common `generate(text, output_path)` interface

Acceptance:

- [x] Every scene produces a validated audio file
- [x] Missing provider dependencies fail with a clear setup message
- [x] Audio generation can retry before aborting

### Phase D - ComfyUI Integration

- [x] Load the external API-format workflow JSON
- [x] Load a fresh workflow object before modifications
- [x] Replace node `2` input `text` with `scene.image_prompt`
- [x] Replace node `7` input `text` with a negative prompt
- [x] Set a fresh seed and configured latent image dimensions
- [x] POST the workflow to `/prompt`
- [x] Read `prompt_id` from the response
- [x] Poll `GET /history/{prompt_id}`
- [x] Retrieve the exact filename, subfolder, and type from API history
- [x] Download the result through `GET /view`
- [x] Save the image under `generated/images/`
- [x] Return the absolute image path

Do not scan the ComfyUI output folder or select the latest file.

Workflow robustness:

- [x] Validate required prompt and SaveImage nodes
- [x] Randomize the seed for each generation by default
- [x] Replace latent image dimensions from configuration
- [x] Keep workflow node IDs configurable
- [x] Surface ComfyUI execution errors from history

Acceptance:

- [x] A submitted workflow returns the prompt-specific image through the API response
- [x] Every scene image maps to the expected scene
- [x] API failures and execution errors stop cleanly

### Phase E - Timeline Construction

- [x] Read each voice file with FFprobe
- [x] Calculate duration from audio metadata
- [ ] Add small, configurable scene gaps if needed
- [x] Build ordered timeline entries
- [x] Produce a total-duration report
- [x] Regenerate narration once when duration is outside 60-90 seconds, then fail explicitly

Acceptance:

- [x] Timeline duration equals concatenated audio duration
- [x] Scene boundaries match voice durations
- [x] Scene count is not inferred from the LLM duration

### Phase F - Subtitle Generation

- [x] Generate `generated/subtitles/output.srt` and per-scene `overlay.srt`
- [x] Use Edge TTS word-boundary timestamps from the generated speech stream
- [x] Optional local Whisper transcription adapter for OpenAI TTS
- [x] Use Azure Speech word-boundary timestamps
- [x] Split subtitle lines at natural phrase boundaries
- [x] Apply configurable maximum characters per line
- [x] Sync subtitle timing to actual audio

Shift scene-relative word boundaries by the audio-measured scene start time when
building the final SRT. Clamp any rounded boundary to the measured scene duration.

Acceptance:

- [x] SRT timestamps do not exceed audio duration
- [x] Subtitle text is readable at 1080x1920
- [x] One SRT contains synchronized cues for every scene

### Phase G - FFmpeg Video Rendering

- [x] Compose 512x512 images onto a 1080x1920 blurred-background canvas
- [x] Preserve aspect ratio and avoid stretching
- [x] Apply a configurable Ken Burns effect:
  - `zoom_in`
  - `zoom_out`
  - `pan_left`
  - `pan_right`
- [x] Overlay synchronized subtitles and per-scene overlay text
- [x] Compose scene media in one FFmpeg filter graph
- [x] Add scene voice audio
- [x] Concatenate scene video and audio streams
- [x] Encode H.264 with AAC audio
- [x] Output `generated/videos/tiktok_<slug>.mp4`

FFmpeg requirements:

- [x] Resolution: exactly 1080x1920
- [x] Frame rate: 30 fps
- [x] Pixel format: `yuv420p`
- [x] Video codec: H.264
- [x] Audio codec: AAC
- [x] Output duration matches timeline

Acceptance:

- [x] FFprobe validates resolution and codecs
- [x] Audio and subtitle timing match the final timeline
- [x] Final MP4 opens successfully in the FFmpeg integration test
- [x] No manual editing is required for initial output

### Phase H - CLI, Logging, and Recovery

- [x] Implement `--content` and optional `--topic`
- [x] Add `--config` for configuration override
- [x] Add `--dry-run` for scene generation only
- [ ] Add `--skip-review` only if intentionally safe; default remains review required
- [x] Log phase, timing, prompt ID, file paths, and retry count
- [x] Create a run summary in the logs
- [x] Preserve completed artifacts on later-phase failure
- [x] Add retry limits and timeout handling

Acceptance:

- [x] A clear success or failure summary is printed
- [x] Logs contain enough context to diagnose a failed run
- [x] No partial MP4 is reported as successful

## 8. Testing Strategy

### Unit Tests

- [x] Scene JSON validation
- [x] Duplicate and missing scene detection
- [x] Timeline calculation
- [x] Output slug generation
- [x] Workflow prompt replacement
- [x] Subtitle line splitting
- [x] ComfyUI history parsing
- [x] Configuration validation

### Integration Tests

- [x] Mock Copilot CLI response
- [x] Mock ComfyUI API endpoints
- [x] Generate mock voice audio and use FFprobe for audio duration
- [x] Run FFmpeg against a test image and audio file
- [x] Verify final MP4 codec, frame rate, pixel format, and resolution
- [x] Validate the SRT file

### End-to-End Test

- [ ] Use the sample SQL topic
- [ ] Verify all required artifacts
- [ ] Verify output duration
- [ ] Verify output resolution and codecs
- [ ] Perform human visual and subtitle review

The full end-to-end run remains pending because it invokes Copilot, Edge TTS,
and ComfyUI to generate real content and images. The unit and local FFmpeg
integration tests run without those external generation steps.

## 9. Security and Privacy

- [x] Store optional credentials in environment variables
- [x] Do not log credentials or full secret-bearing configuration
- [x] Keep ComfyUI requests on the configured local endpoint
- [x] Avoid accepting arbitrary FFmpeg filter strings from user input
- [x] Sanitize titles before using them in filenames
- [x] Build generated output paths only from configured directories and sanitized names

## 10. Human Review

The generated MP4 is not uploaded automatically.

Workflow:

1. Run the generator.
2. Open the final MP4.
3. Verify narration, synchronization, subtitle wording, visuals, and duration.
4. Approve or rerun with corrected prompts/configuration.
5. Upload manually to TikTok.

## 11. Future Scope

Deferred until the base pipeline succeeds:

- [ ] LinkedIn post generation
- [ ] Blog article generation
- [ ] Podcast script generation
- [ ] YouTube Shorts generation
- [ ] Automated posting

## 12. Final Implementation Checklist

- [x] Requirements and configuration are implemented
- [x] Scene JSON generation and validation pass
- [x] Voice files are generated and measured
- [x] ComfyUI images are retrieved through the API
- [x] Timeline is calculated only from audio
- [x] Subtitles are synchronized
- [x] FFmpeg renders and verifies the TikTok format
- [x] Test outputs pass codec, resolution, pixel-format, and duration verification
- [x] Human review process is documented
- [x] Publishing is intentionally excluded
- [ ] Full sample-topic run and human visual review completed
