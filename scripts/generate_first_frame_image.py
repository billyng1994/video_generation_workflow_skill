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


def _find_node_ids_by_class_type(workflow: dict[str, Any], class_type: str) -> list[str]:
    ids: list[str] = []
    for node_id, node in workflow.items():
        if isinstance(node, dict) and node.get("class_type") == class_type:
            ids.append(str(node_id))
    # Prefer numeric ordering when ids are numeric strings.
    def _key(x: str) -> tuple[int, str]:
        try:
            return (int(x), x)
        except ValueError:
            return (10**9, x)

    return sorted(ids, key=_key)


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
        description=(
            "Generate a storyboard first-frame image.\n"
            "- Default: composite background + character using a mask-based workflow (API-key friendly).\n"
            "- Optional: use an AI combine workflow by passing --workflow explicitly."
        )
    )
    p.add_argument(
        "--image",
        action="append",
        required=True,
        help="Local reference image path (repeatable). First should be the background, second should be the character.",
    )
    p.add_argument("--prompt", required=True, help="Prompt describing how to combine the images into one frame")
    p.add_argument(
        "--workflow",
        default=str(Path("workflows") / "api_first_frame_composite_chroma.json"),
        help="Workflow JSON path",
    )
    p.add_argument("--scene", type=int, default=None, help="Optional scene number (sets outdir to storyboard/scene_<N>/first_frame)")
    p.add_argument("--shot", type=int, default=None, help="Optional shot number (used with --scene to set default output name)")
    p.add_argument("--outdir", default=None, help="Output directory (default: outputs/first_frame)")
    p.add_argument("--out", default=None, help="Optional exact output PNG path (renames the first downloaded PNG)")
    p.add_argument("--prefix", default="storyboard/first_frame", help="SaveImage filename_prefix inside ComfyUI")
    p.add_argument("--seed", type=int, default=None, help="Optional seed override (node 35.seed)")
    p.add_argument("--aspect-ratio", default=None, help="Optional aspect ratio override (node 35.aspect_ratio)")
    p.add_argument("--resolution", default=None, help="Optional resolution override (node 35.resolution)")
    p.add_argument("--x", type=int, default=None, help="Composite X offset (for mask composite workflows)")
    p.add_argument("--y", type=int, default=None, help="Composite Y offset (for mask composite workflows)")
    p.add_argument("--character-scale", type=float, default=None, help="Character scale factor (for mask composite workflows)")
    p.add_argument(
        "--allow-single-image",
        action="store_true",
        help="Allow generating a first frame from a single image reference (default requires >=2 for bg+character).",
    )
    args = p.parse_args()

    images: list[str] = list(args.image or [])
    if not images:
        raise SystemExit("At least one --image is required.")
    if len(images) < 2 and not args.allow_single_image:
        raise SystemExit("Provide at least 2 --image inputs (background + character). Use --allow-single-image to override.")
    if len(images) > 14:
        raise SystemExit(f"At most 14 images are supported; got {len(images)}.")

    if args.outdir:
        outdir = Path(args.outdir)
    elif args.scene is not None:
        outdir = Path("storyboard") / f"scene_{int(args.scene):02d}" / "first_frame"
    else:
        outdir = Path("outputs") / "first_frame"

    out_path = Path(args.out) if args.out else None
    if not out_path and args.scene is not None and args.shot is not None:
        out_path = outdir / f"shot_{int(args.shot):02d}.png"

    client = ComfyCloudClient()

    workflow = load_workflow_json(args.workflow)

    overrides: dict[str, dict[str, Any]] = {}

    # Mode A: mask-based composite workflow (preferred; no hosted provider requirement).
    if _find_node_ids_by_class_type(workflow, "ImageCompositeMasked"):
        if len(images) < 2:
            raise SystemExit("Composite workflow requires 2 images: background first, character second.")

        bg_path = images[0]
        char_path = images[1]

        bg_upload = client.upload_image(bg_path)
        bg_fn, bg_sub = _extract_uploaded_ref(bg_upload, fallback_filename=Path(bg_path).name)
        bg_ref = _as_workflow_image_ref(bg_fn, bg_sub)

        ch_upload = client.upload_image(char_path)
        ch_fn, ch_sub = _extract_uploaded_ref(ch_upload, fallback_filename=Path(char_path).name)
        ch_ref = _as_workflow_image_ref(ch_fn, ch_sub)

        load_ids = _find_node_ids_by_class_type(workflow, "LoadImage")
        if len(load_ids) < 2:
            raise SystemExit("Composite workflow must contain at least 2 LoadImage nodes.")

        bg_load_id, ch_load_id = load_ids[0], load_ids[1]
        overrides[bg_load_id] = {"image": bg_ref}
        overrides[ch_load_id] = {"image": ch_ref}

        scale_ids = _find_node_ids_by_class_type(workflow, "ImageScaleBy")
        if args.character_scale is not None and scale_ids:
            overrides.setdefault(scale_ids[0], {})["scale_by"] = float(args.character_scale)

        comp_ids = _find_node_ids_by_class_type(workflow, "ImageCompositeMasked")
        if comp_ids:
            if args.x is not None:
                overrides.setdefault(comp_ids[0], {})["x"] = int(args.x)
            if args.y is not None:
                overrides.setdefault(comp_ids[0], {})["y"] = int(args.y)

        save_ids = _find_node_ids_by_class_type(workflow, "SaveImage")
        if save_ids:
            overrides.setdefault(save_ids[0], {})["filename_prefix"] = args.prefix

    # Mode B: legacy multi-reference AI-combine workflow (may require hosted provider access).
    else:
        uploaded_refs: list[str] = []
        for img_path in images:
            upload_resp = client.upload_image(img_path)
            filename, subfolder = _extract_uploaded_ref(upload_resp, fallback_filename=Path(img_path).name)
            uploaded_refs.append(_as_workflow_image_ref(filename, subfolder))

        # Fill remaining image slots by repeating the last provided image so all LoadImage nodes resolve.
        while len(uploaded_refs) < 14:
            uploaded_refs.append(uploaded_refs[-1])

        load_node_ids = [str(i) for i in range(11, 25)]  # 11..24 inclusive = 14 slots
        for node_id, uploaded_ref in zip(load_node_ids, uploaded_refs):
            overrides[node_id] = {"image": uploaded_ref}

        overrides["35"] = {"prompt": args.prompt}
        if args.seed is not None:
            overrides["35"]["seed"] = int(args.seed)
        if args.aspect_ratio is not None:
            overrides["35"]["aspect_ratio"] = str(args.aspect_ratio)
        if args.resolution is not None:
            overrides["35"]["resolution"] = str(args.resolution)

        overrides["30"] = {"filename_prefix": args.prefix}

    apply_node_overrides(workflow, overrides)

    job = client.create_job(workflow=workflow)
    status = client.wait_for_job(job.job_id, timeout_s=3600, poll_interval_s=2.0)
    term = _terminal_status(status)
    if term and term != "success":
        msg = status.get("error_message") if isinstance(status, dict) else None
        raise SystemExit(f"Job {job.job_id} failed ({term}). {msg or ''}".strip())

    written = client.download_job_outputs(job.job_id, outdir)
    pngs = [p for p in written if p.suffix.lower() == ".png"]
    if out_path:
        if not pngs:
            raise SystemExit(f"Job {job.job_id} produced no PNG outputs.")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        pngs[0].replace(out_path)
        print(out_path)
    else:
        for w in written:
            print(w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
