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


def _find_first_node_id_by_class_type(workflow: dict[str, Any], class_type: str) -> str | None:
    for node_id, node in workflow.items():
        if isinstance(node, dict) and node.get("class_type") == class_type:
            return str(node_id)
    return None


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
    p = argparse.ArgumentParser(description="Generate a character image via Comfy Cloud workflow.")
    p.add_argument("--character", required=True, help="Character name")
    p.add_argument("--prompt", required=True, help="Prompt for full-body front view character image")
    p.add_argument(
        "--workflow",
        default=str(Path("workflows") / "api_sd15_text_to_image.json"),
        help="Workflow JSON path",
    )
    p.add_argument("--outdir", default=None, help="Defaults to character/<name>/images/")
    p.add_argument("--out", default=None, help="Optional exact output PNG path (renames the first downloaded PNG)")
    p.add_argument("--negative", default=None, help="Optional negative prompt override (if supported)")
    p.add_argument("--seed", type=int, default=None, help="Optional sampler seed override (if supported)")
    p.add_argument("--steps", type=int, default=None, help="Optional sampler steps override (if supported)")
    p.add_argument("--cfg", type=float, default=None, help="Optional sampler CFG override (if supported)")
    p.add_argument("--width", type=int, default=None, help="Optional width override (if supported)")
    p.add_argument("--height", type=int, default=None, help="Optional height override (if supported)")
    p.add_argument("--ckpt", default=None, help="Optional checkpoint override (if supported)")
    args = p.parse_args()

    outdir = Path(args.outdir) if args.outdir else Path("character") / args.character / "images"

    workflow = load_workflow_json(args.workflow)

    overrides: dict[str, dict[str, Any]] = {}

    # New default (SD-based) workflow path: set CLIP text.
    clip_text_id = None
    if isinstance(workflow.get("2"), dict) and isinstance(workflow["2"].get("inputs"), dict) and "text" in workflow["2"]["inputs"]:
        clip_text_id = "2"
    else:
        clip_text_id = _find_first_node_id_by_class_type(workflow, "CLIPTextEncode")

    # Legacy (Gemini Nano Banana) workflow: node 24.prompt.
    if isinstance(workflow.get("24"), dict) and isinstance(workflow["24"].get("inputs"), dict) and "prompt" in workflow["24"]["inputs"]:
        overrides["24"] = {"prompt": args.prompt}
    elif clip_text_id:
        overrides[clip_text_id] = {"text": args.prompt}
    else:
        raise SystemExit("Unsupported workflow: could not find a prompt input to override.")

    # SaveImage filename_prefix.
    save_id = None
    if isinstance(workflow.get("9"), dict) and workflow["9"].get("class_type") == "SaveImage":
        save_id = "9"
    else:
        save_id = _find_first_node_id_by_class_type(workflow, "SaveImage")
    if save_id:
        overrides.setdefault(save_id, {})["filename_prefix"] = f"{args.character}_SD15"

    if args.negative is not None:
        # Try the common "negative CLIPTextEncode" node id in our SD workflow.
        if isinstance(workflow.get("3"), dict) and isinstance(workflow["3"].get("inputs"), dict) and "text" in workflow["3"]["inputs"]:
            overrides.setdefault("3", {})["text"] = str(args.negative)

    if args.seed is not None and isinstance(workflow.get("5"), dict) and isinstance(workflow["5"].get("inputs"), dict):
        if "seed" in workflow["5"]["inputs"]:
            overrides.setdefault("5", {})["seed"] = int(args.seed)
    if args.steps is not None and isinstance(workflow.get("5"), dict) and isinstance(workflow["5"].get("inputs"), dict):
        if "steps" in workflow["5"]["inputs"]:
            overrides.setdefault("5", {})["steps"] = int(args.steps)
    if args.cfg is not None and isinstance(workflow.get("5"), dict) and isinstance(workflow["5"].get("inputs"), dict):
        if "cfg" in workflow["5"]["inputs"]:
            overrides.setdefault("5", {})["cfg"] = float(args.cfg)

    if args.width is not None and isinstance(workflow.get("4"), dict) and isinstance(workflow["4"].get("inputs"), dict):
        if "width" in workflow["4"]["inputs"]:
            overrides.setdefault("4", {})["width"] = int(args.width)
    if args.height is not None and isinstance(workflow.get("4"), dict) and isinstance(workflow["4"].get("inputs"), dict):
        if "height" in workflow["4"]["inputs"]:
            overrides.setdefault("4", {})["height"] = int(args.height)

    if args.ckpt is not None and isinstance(workflow.get("1"), dict) and isinstance(workflow["1"].get("inputs"), dict):
        if "ckpt_name" in workflow["1"]["inputs"]:
            overrides.setdefault("1", {})["ckpt_name"] = str(args.ckpt)

    apply_node_overrides(workflow, overrides)

    client = ComfyCloudClient()
    job = client.create_job(workflow=workflow)
    status = client.wait_for_job(job.job_id, timeout_s=3600, poll_interval_s=2.0)
    term = _terminal_status(status)
    if term and term != "success":
        msg = status.get("error_message") if isinstance(status, dict) else None
        raise SystemExit(f"Job {job.job_id} failed ({term}). {msg or ''}".strip())

    written = client.download_job_outputs(job.job_id, outdir)
    pngs = [p for p in written if p.suffix.lower() == ".png"]
    if args.out:
        if not pngs:
            raise SystemExit(f"Job {job.job_id} produced no PNG outputs.")
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        pngs[0].replace(target)
        print(target)
    else:
        for w in written:
            print(w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
