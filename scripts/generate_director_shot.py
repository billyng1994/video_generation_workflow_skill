from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from comfy_cloud import ComfyCloudClient
from comfy_cloud.workflow import apply_node_overrides, load_workflow_json


def _extract_uploaded_ref(resp: Any, *, fallback_filename: str) -> tuple[str, str | None]:
    """
    Returns (filename, subfolder) for an uploaded file response.

    Comfy Cloud's upload response shape may vary; this tries common keys.
    """
    if isinstance(resp, dict):
        filename = None
        subfolder = None

        for k in ("filename", "name", "file", "path"):
            v = resp.get(k)
            if isinstance(v, str) and v.strip():
                if "/" in v:
                    parts = v.split("/", 1)
                    subfolder = parts[0] or subfolder
                    filename = parts[1]
                else:
                    filename = v
                break

        if isinstance(resp.get("subfolder"), str):
            subfolder = resp["subfolder"]

        return (filename or fallback_filename, subfolder)

    return (fallback_filename, None)


def _build_view_path(filename: str, subfolder: str | None) -> str:
    if subfolder:
        return f"/api/view?filename={filename}&type=input&subfolder={subfolder}"
    return f"/api/view?filename={filename}&type=input"


def _as_workflow_file_ref(filename: str, subfolder: str | None) -> str:
    if subfolder:
        return f"{subfolder}/{filename}"
    return filename


def _find_first_node_id_by_class_type(workflow: dict[str, Any], class_type: str) -> str | None:
    for node_id, node in workflow.items():
        if isinstance(node, dict) and node.get("class_type") == class_type:
            return str(node_id)
    return None


def _filter_overrides_by_inputs(node: Any, desired: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(node, dict):
        return {}
    inputs = node.get("inputs")
    if not isinstance(inputs, dict):
        return {}
    allowed = set(inputs.keys())
    return {k: v for k, v in desired.items() if k in allowed}

def _terminal_status(status_obj: Any) -> str | None:
    if isinstance(status_obj, dict):
        for k in ("status", "state"):
            v = status_obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.lower()
    if isinstance(status_obj, str) and status_obj.strip():
        return status_obj.lower()
    return None


def main() -> int:
    p = argparse.ArgumentParser(
        description="Generate a video shot using the LTX Director workflow on Comfy Cloud (image + prompt + dialogue audio)."
    )
    p.add_argument("--image", required=True, help="Local reference image (first frame)")
    p.add_argument("--audio", default=None, help="Local dialogue audio (reference voice / spoken dialogue)")
    p.add_argument("--prompt", required=True, help="Shot prompt (camera + action description)")
    p.add_argument("--duration-seconds", type=int, default=5, help="Shot duration")
    p.add_argument("--fps", type=int, default=24, help="Frames per second (must match workflow expectations)")
    p.add_argument(
        "--width",
        type=int,
        default=None,
        help="Optional output width (will be rounded down to the workflow's divisible_by if needed)",
    )
    p.add_argument(
        "--height",
        type=int,
        default=None,
        help="Optional output height (will be rounded down to the workflow's divisible_by if needed)",
    )
    p.add_argument(
        "--workflow",
        default=str(Path("workflows") / "LTX_director_video_generation.json"),
        help="Workflow JSON path",
    )
    p.add_argument("--scene", type=int, default=None, help="Optional scene number (used with --shot to set default output name)")
    p.add_argument("--shot", type=int, default=None, help="Optional shot number (used with --scene to set default output name)")
    p.add_argument("--outdir", default=None, help="Output directory for downloaded video (default: shots/)")
    p.add_argument("--out", default=None, help="Optional exact output MP4 path (renames the first downloaded MP4)")
    p.add_argument("--prefix", default="video/LTX_Director", help="SaveVideo filename_prefix inside ComfyUI")
    p.add_argument("--verify-audio", action="store_true", help="If --audio is set and ffprobe is available, verify output has an audio stream.")
    args = p.parse_args()

    if args.outdir:
        outdir = Path(args.outdir)
    else:
        outdir = Path("shots")

    out_path = Path(args.out) if args.out else None
    if not out_path and args.scene is not None and args.shot is not None:
        out_path = outdir / f"scene_{int(args.scene):02d}_shot_{int(args.shot):02d}.mp4"

    client = ComfyCloudClient()
    img_upload_resp = client.upload_image(args.image)
    img_filename, img_subfolder = _extract_uploaded_ref(img_upload_resp, fallback_filename=Path(args.image).name)
    img_ref = _as_workflow_file_ref(img_filename, img_subfolder)

    workflow = load_workflow_json(args.workflow)

    ltx_node_id = _find_first_node_id_by_class_type(workflow, "LTXDirector") or "131"
    ltx_node = workflow.get(ltx_node_id, {})
    ltx_inputs = ltx_node.get("inputs", {}) if isinstance(ltx_node, dict) else {}

    duration_frames = int(args.duration_seconds) * int(args.fps)

    audio_ref = None
    audio_filename = None
    audio_subfolder = None
    if args.audio:
        audio_upload_resp = client.upload_image(args.audio)
        audio_filename, audio_subfolder = _extract_uploaded_ref(
            audio_upload_resp, fallback_filename=Path(args.audio).name
        )
        audio_ref = _as_workflow_file_ref(audio_filename, audio_subfolder)

    timeline_raw = ltx_inputs.get("timeline_data")
    if isinstance(timeline_raw, str) and timeline_raw.strip():
        try:
            timeline = json.loads(timeline_raw)
        except json.JSONDecodeError:
            timeline = None
    else:
        timeline = None

    if isinstance(timeline, dict):
        segments = timeline.get("segments")
        if isinstance(segments, list) and segments:
            first = segments[0]
            if isinstance(first, dict):
                first["prompt"] = args.prompt
                first["imageFile"] = img_ref
                first["imageB64"] = _build_view_path(img_filename, img_subfolder)
                first["start"] = 0
                first["length"] = duration_frames

        if args.audio:
            audio_segments = timeline.get("audioSegments")
            if not isinstance(audio_segments, list):
                audio_segments = []
            if audio_segments and isinstance(audio_segments[0], dict):
                a0 = audio_segments[0]
            else:
                a0 = {"id": "audio0", "type": "audio"}
                audio_segments = [a0]

            a0.setdefault("type", "audio")
            a0["start"] = 0
            a0["length"] = duration_frames
            a0["trimStart"] = 0
            a0["audioDurationFrames"] = duration_frames
            a0["audioFile"] = audio_ref
            a0["fileName"] = Path(args.audio).name
            a0.setdefault("waveformPeaks", [])
            timeline["audioSegments"] = audio_segments
        else:
            timeline["audioSegments"] = []

        timeline_raw = json.dumps(timeline, ensure_ascii=False)

    overrides: dict[str, dict[str, Any]] = {}

    desired_ltx = {
        "local_prompts": args.prompt,
        "frame_rate": int(args.fps),
        "duration_seconds": float(args.duration_seconds),
        "duration_frames": duration_frames,
        "segment_lengths": duration_frames,
        "use_custom_audio": bool(args.audio),
    }
    if args.width is not None:
        desired_ltx["custom_width"] = int(args.width)
    if args.height is not None:
        desired_ltx["custom_height"] = int(args.height)
    if isinstance(timeline_raw, str) and "timeline_data" in (ltx_inputs.keys() if isinstance(ltx_inputs, dict) else []):
        desired_ltx["timeline_data"] = timeline_raw

    ltx_filtered = _filter_overrides_by_inputs(ltx_node, desired_ltx)
    if ltx_filtered:
        overrides[ltx_node_id] = ltx_filtered

    # Patch SaveVideo filename_prefix.
    save_video_node_id = _find_first_node_id_by_class_type(workflow, "SaveVideo")
    if save_video_node_id:
        save_node = workflow.get(save_video_node_id)
        save_filtered = _filter_overrides_by_inputs(save_node, {"filename_prefix": args.prefix})
        if save_filtered:
            overrides[save_video_node_id] = save_filtered

    apply_node_overrides(workflow, overrides)

    job = client.create_job(workflow=workflow)
    status = client.wait_for_job(job.job_id, timeout_s=4 * 3600, poll_interval_s=3.0)
    term = _terminal_status(status)
    if term and term != "success":
        msg = status.get("error_message") if isinstance(status, dict) else None
        raise SystemExit(f"Job {job.job_id} failed ({term}). {msg or ''}".strip())

    written = client.download_job_outputs(job.job_id, outdir)
    mp4s = [p for p in written if p.suffix.lower() == ".mp4"]
    if out_path:
        if not mp4s:
            raise SystemExit(f"Job {job.job_id} produced no MP4 outputs.")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        mp4s[0].replace(out_path)
        print(out_path)
        produced = out_path
    else:
        for w in written:
            print(w)
        produced = mp4s[0] if mp4s else None

    if args.verify_audio and args.audio and produced:
        ffprobe = _PROJECT_ROOT / "tools" / "ffmpeg" / "bin" / "ffprobe.exe"
        if not ffprobe.is_file():
            # Best-effort bootstrap so verification can run in clean environments.
            boot = _PROJECT_ROOT / "scripts" / "bootstrap_ffmpeg.py"
            if boot.is_file():
                import subprocess

                subprocess.run([sys.executable, str(boot)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ffprobe.is_file():
            import subprocess

            proc = subprocess.run(
                [str(ffprobe), "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "default=nw=1", str(produced)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            if proc.returncode != 0 or "codec_name" not in proc.stdout:
                raise SystemExit(
                    f"Output video appears to have no audio stream (ffprobe). Video: {produced}\n{proc.stdout}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
