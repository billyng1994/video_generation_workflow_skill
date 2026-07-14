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


def _as_workflow_image_ref(filename: str, subfolder: str | None) -> str:
    if subfolder:
        return f"{subfolder}/{filename}"
    return filename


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
        description="Generate a sample character reference voice (audio) from a reference image + prompt."
    )
    p.add_argument("--character", required=True, help="Character name (used for default output folder/prefix)")
    p.add_argument("--image", required=True, help="Local reference image (e.g., character portrait)")
    p.add_argument("--prompt", required=True, help="Text prompt for the voice sample (dialogue + style directives)")
    p.add_argument(
        "--workflow",
        default=str(Path("workflows") / "api_bytedance_image+prompt_to_audio.json"),
        help="Workflow JSON path",
    )
    p.add_argument("--outdir", default=None, help="Defaults to character/<name>/voice/")
    p.add_argument("--out", default=None, help="Optional exact output audio path (renames the first downloaded audio)")
    p.add_argument("--prefix", default=None, help="SaveAudio filename_prefix inside ComfyUI (optional)")
    p.add_argument("--seed", type=int, default=None, help="Optional seed override (node 3.seed)")
    args = p.parse_args()

    outdir = Path(args.outdir) if args.outdir else Path("character") / args.character / "voice"
    prefix = args.prefix if args.prefix else f"audio/{args.character}/SeedAudio"

    client = ComfyCloudClient()
    upload_resp = client.upload_image(args.image)
    filename, subfolder = _extract_uploaded_ref(upload_resp, fallback_filename=Path(args.image).name)
    image_ref = _as_workflow_image_ref(filename, subfolder)

    workflow = load_workflow_json(args.workflow)
    overrides: dict[str, dict[str, Any]] = {
        # LoadImage node
        "6": {"image": image_ref},
        # ByteDanceSeedAudio node
        "3": {"text_prompt": args.prompt},
        # SaveAudioAdvanced node
        "4": {"filename_prefix": prefix},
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
    if args.out:
        if not audios:
            raise SystemExit(f"Job {job.job_id} produced no audio outputs.")
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        audios[0].replace(target)
        print(target)
    else:
        for w in written:
            print(w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
