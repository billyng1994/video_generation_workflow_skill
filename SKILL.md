---
name: video-generation-workflow-comfy-cloud
description: Step-by-step video generation workflow using Comfy Cloud (ComfyUI workflow JSON + API runner scripts).
---

# Video generation workflow (Comfy Cloud + ComfyUI JSON)

This repo generates a video in small, deterministic steps by running ComfyUI workflow JSON files on Comfy Cloud
via API and downloading the outputs locally.

Recommended: use the step scripts under `scripts/` (they handle uploads + node overrides and enforce folder layout).
Advanced: run any workflow directly with `python -m comfy_cloud run`.

## Prereqs

1) Ensure you have a Comfy Cloud API key available:

- `COMFYUI_CLOUD_API_KEY=...` (preferred in this repo)
- or `COMFY_CLOUD_API_KEY=...`

Optional:

- `COMFY_CLOUD_BASE_URL=https://cloud.comfy.org` (default)

2) All workflow JSON files live under `workflows/`.

## Folder conventions (required)

These folders are not optional: later steps should find inputs here by convention.

- Character assets:
  - `character/<name>/images/` (canonical character reference images)
  - `character/<name>/voice/` (canonical reference voice samples)
- Script text (manual): `video_script/`
- Storyboard (per shot):
  - `storyboard/scene_<NN>/first_frame/shot_<NN>.png`
  - `storyboard/scene_<NN>/dialogue/shot_<NN>.(mp3|wav)`
- Generated clips (per shot):
  - `shots/scene_<NN>_shot_<NN>.mp4`
- Final deliverable:
  - `final/video.mp4` (or your chosen name)

## Consistency rules (prevents character drift)

If you want the bear to look consistent across shots:

- Generate ONE canonical character image in step 1 and reuse that exact file path for every shot.
- Every storyboard first frame must be created using BOTH (background + character image) as references.
- Every director shot must be generated from the storyboard first frame (not from a fresh prompt).
- Every director shot must be generated with the matching shot audio (same scene/shot index).

## Provider node note (Gemini / ByteDance / etc.)

Some workflows use hosted provider-backed nodes and can fail with:

- `Unauthorized: Please login first to use this node.`

If you see that error, your API key cannot use that hosted provider. In that case:

- For dialogue audio, fall back to local Windows TTS via `scripts/generate_local_tts.ps1`.
- For character images, use the SD-based workflow `workflows/api_sd15_text_to_image.json` (default in this repo).
  - Important: the default first-frame workflow uses a magenta chroma-key mask, so generate character images on a solid magenta background.

## Step-by-step pipeline

### 1) Create character assets (image + optional reference voice)

1a) Character image (full-body front view)

- Workflow (default, API-key friendly): `workflows/api_sd15_text_to_image.json`
- Script (use `--out` to get a stable reusable reference file):
  - `python scripts/generate_character_image.py --character "<name>" --prompt "<prompt (include: solid magenta background)>" --out "character/<name>/images/<name>.png"`

1b) Character reference voice (optional)

- Workflow: `workflows/api_bytedance_image+prompt_to_audio.json`
- Script (use `--out` to get a stable reusable reference file):
  - `python scripts/generate_character_voice.py --character "<name>" --image "character/<name>/images/<name>.png" --prompt "<prompt>" --out "character/<name>/voice/<name>_ref.mp3"`

### 2) Write the story + per-shot dialogue (manual)

- Write your storyline, scenes, shot list, and dialogue text files.
- Save them under `video_script/`.

### 3) Build storyboard first frames (per shot)

For each shot, generate the storyboard first frame by combining:

- a background image
- the canonical character image from step 1

- Workflow (default, API-key friendly): `workflows/api_first_frame_composite_chroma.json`
- Script:
  - `python scripts/generate_first_frame_image.py --scene <N> --shot <K> --image "<bg.png>" --image "character/<name>/images/<name>.png" --prompt "<prompt>" --out "storyboard/scene_<NN>/first_frame/shot_<KK>.png"`

Notes:

- The script requires >= 2 images by default (background + character) to avoid "missing character reference" mistakes.
- In the default chroma composite workflow, `--prompt` is not used (kept for compatibility with AI-combine workflows).
- Optional (AI combine; may require hosted provider access):
  - `--workflow "workflows/api_nano_banana_pro_take_multiple_images as_reference.json"`

### 4) Generate dialogue audio (per shot)

Preferred (hosted provider voice cloning):

- Workflow: `workflows/api_bytedance_seed_audio_to_dialogue.json`
- Script:
  - `python scripts/generate_dialogue_audio.py --scene <N> --shot <K> --reference-audio "character/<name>/voice/<name>_ref.mp3" --dialogue-file "<dialogue.txt>" --out "storyboard/scene_<NN>/dialogue/shot_<KK>.mp3"`

Fallback (always works locally on Windows):

- `powershell -ExecutionPolicy Bypass -File scripts/generate_local_tts.ps1 -TextFile "<dialogue.txt>" -OutWav "storyboard/scene_<NN>/dialogue/shot_<KK>.wav"`

### 5) Generate the video clip (per shot)

Generate a motion clip from:

- the storyboard first frame image
- the shot dialogue audio
- a director prompt (camera + motion + action)

- Workflow: `workflows/LTX_director_video_generation.json`
- Script (recommended landscape):
  - `python scripts/generate_director_shot.py --scene <N> --shot <K> --image "storyboard/scene_<NN>/first_frame/shot_<KK>.png" --audio "storyboard/scene_<NN>/dialogue/shot_<KK>.mp3" --prompt "<prompt>" --duration-seconds 5 --width 1408 --height 768 --out "shots/scene_<NN>_shot_<KK>.mp4"`

Notes:

- Use `--out` to avoid random hashed filenames and keep a deterministic pipeline.
- Use `--audio` for every shot that needs VO/dialogue.
- If you have ffprobe available in `tools/ffmpeg/bin/ffprobe.exe`, you can add `--verify-audio`.

### 6) Assemble the final video (concat)

- Script:
  - `python scripts/concat_videos.py --indir shots --pattern "scene_*.mp4" --out final/video.mp4 --copy`

Notes:

- `concat_videos.py` auto-downloads a portable ffmpeg build into `tools/ffmpeg/`.
- If `--copy` fails, rerun without `--copy` to re-encode.

## Recommended: generate a shot end-to-end (prevents missing references)

Instead of manually running steps 3/4/5 for every shot:

```bash
python scripts/generate_shot.py --scene 1 --shot 1 --background-image "<bg.png>" --character-image "character/Koda/images/Koda.png" --first-frame-prompt "<compose prompt>" --dialogue-file "<dialogue.txt>" --reference-audio "character/Koda/voice/Koda_ref.mp3" --fallback-local-tts --director-prompt "<camera/motion prompt>" --duration-seconds 5 --width 1408 --height 768
```

This creates:

- `storyboard/scene_01/first_frame/shot_01.png`
- `storyboard/scene_01/dialogue/shot_01.(mp3|wav)`
- `shots/scene_01_shot_01.mp4`
