from __future__ import annotations

import argparse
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

    Note: even though we call `upload_image`, Comfy Cloud's upload endpoint can accept
    arbitrary files, and places them in the "input" area.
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


def _read_text_file(path: str | Path) -> str:
    p = Path(path)
    return p.read_text(encoding="utf-8").strip()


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
        description="Generate dialogue audio from a reference voice audio + prompt, via ByteDance Seed Audio."
    )
    p.add_argument("--reference-audio", required=True, help="Local reference voice audio file (e.g., mp3)")
    p.add_argument("--prompt", default=None, help="Dialogue prompt (if omitted, --dialogue-file is required)")
    p.add_argument("--dialogue-file", default=None, help="Path to a text file containing the dialogue prompt")
    p.add_argument(
        "--workflow",
        default=str(Path("workflows") / "api_bytedance_seed_audio_to_dialogue.json"),
        help="Workflow JSON path",
    )
    p.add_argument("--scene", type=int, default=None, help="Optional scene number (sets outdir to storyboard/scene_<N>/dialogue)")
    p.add_argument("--shot", type=int, default=None, help="Optional shot number (used with --scene to set default output name)")
    p.add_argument("--outdir", default=None, help="Output directory (default: outputs/dialogue_audio)")
    p.add_argument("--out", default=None, help="Optional exact output audio path (renames the first downloaded audio)")
    p.add_argument("--prefix", default="audio/dialogue", help="SaveAudio filename_prefix inside ComfyUI")
    p.add_argument("--seed", type=int, default=None, help="Optional seed override (node 3.seed)")
    args = p.parse_args()

    prompt = args.prompt
    if not prompt and args.dialogue_file:
        prompt = _read_text_file(args.dialogue_file)
    if not prompt:
        raise SystemExit("Provide --prompt or --dialogue-file.")

    if args.outdir:
        outdir = Path(args.outdir)
    elif args.scene is not None:
        outdir = Path("storyboard") / f"scene_{int(args.scene):02d}" / "dialogue"
    else:
        outdir = Path("outputs") / "dialogue_audio"

    out_path = Path(args.out) if args.out else None
    if not out_path and args.scene is not None and args.shot is not None:
        out_path = outdir / f"shot_{int(args.shot):02d}.mp3"

    client = ComfyCloudClient()

    # Upload reference audio into Comfy Cloud input storage.
    upload_resp = client.upload_image(args.reference_audio)
    filename, subfolder = _extract_uploaded_ref(upload_resp, fallback_filename=Path(args.reference_audio).name)
    audio_ref = _as_workflow_file_ref(filename, subfolder)

    workflow = load_workflow_json(args.workflow)
    overrides: dict[str, dict[str, Any]] = {
        # LoadAudio node
        "8": {"audio": audio_ref, "audioUI": _build_view_path(filename, subfolder)},
        # ByteDanceSeedAudio node
        "3": {"text_prompt": prompt},
        # SaveAudioAdvanced node
        "4": {"filename_prefix": args.prefix},
    }
    if args.seed is not None:
        overrides["3"]["seed"] = int(args.seed)

    apply_node_overrides(workflow, overrides)

    job = client.create_job(workflow=workflow)
    status = client.wait_for_job(job.job_id, timeout_s=3600, poll_interval_s=2.0)
    term = _terminal_status(status)
    if term and term != "success":
        msg = status.get("error_message") if isinstance(status, dict) else None
        raise SystemExit(f"Job {job.job_id} failed ({term}). {msg or ''}".strip())

    written = client.download_job_outputs(job.job_id, outdir)
    audios = [p for p in written if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg", ".opus")]
    if out_path:
        if not audios:
            raise SystemExit(f"Job {job.job_id} produced no audio outputs.")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.suffix.lower() == "":
            # If user passed a path without extension, keep source extension.
            out_path = out_path.with_suffix(audios[0].suffix)
        audios[0].replace(out_path)
        print(out_path)
    else:
        for w in written:
            print(w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
