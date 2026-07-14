from __future__ import annotations

import argparse
import json
from pathlib import Path

from .client import ComfyCloudClient, _normalize_status
from .workflow import apply_node_overrides, build_overrides_from_set_args, load_workflow_json


def _cmd_run(args: argparse.Namespace) -> int:
    workflow = load_workflow_json(args.workflow)
    overrides = build_overrides_from_set_args(args.set or [])
    if overrides:
        apply_node_overrides(workflow, overrides)

    client = ComfyCloudClient(base_url=args.base_url, api_key=args.api_key, timeout_s=args.timeout_s)
    job = client.create_job(workflow=workflow, client_id=args.client_id)

    if args.print_job_json:
        print(json.dumps(job.raw_create_response, indent=2, ensure_ascii=False))
    else:
        print(job.job_id)

    if args.no_wait:
        return 0

    status = client.wait_for_job(job.job_id, timeout_s=args.wait_timeout_s, poll_interval_s=args.poll_interval_s)
    if args.print_status_json:
        print(json.dumps(status, indent=2, ensure_ascii=False))

    terminal = _normalize_status(status)
    if terminal and terminal != "SUCCESS":
        # Avoid attempting downloads on failed jobs; let callers see status JSON.
        return 1

    if args.outdir:
        written = client.download_job_outputs(job.job_id, Path(args.outdir))
        for p in written:
            print(str(p))
    return 0


def _cmd_upload_image(args: argparse.Namespace) -> int:
    client = ComfyCloudClient(base_url=args.base_url, api_key=args.api_key, timeout_s=args.timeout_s)
    resp = client.upload_image(args.path)
    print(json.dumps(resp, indent=2, ensure_ascii=False))
    return 0


def _cmd_upload_mask(args: argparse.Namespace) -> int:
    client = ComfyCloudClient(base_url=args.base_url, api_key=args.api_key, timeout_s=args.timeout_s)
    resp = client.upload_mask(args.path)
    print(json.dumps(resp, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="comfy-cloud", description="Trigger Comfy Cloud workflows via API.")
    p.add_argument("--base-url", default=None, help="Default: https://cloud.comfy.org (or COMFY_CLOUD_BASE_URL)")
    p.add_argument("--api-key", default=None, help="Default: COMFYUI_CLOUD_API_KEY / COMFY_CLOUD_API_KEY")
    p.add_argument("--timeout-s", type=float, default=60.0, help="HTTP timeout in seconds")

    sub = p.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="Run a workflow JSON on Comfy Cloud")
    run.add_argument("--workflow", required=True, help="Path to ComfyUI workflow JSON (API format)")
    run.add_argument(
        "--set",
        action="append",
        default=[],
        help="Override workflow node input. Format: <node_id>.<input_key>=<value> (repeatable)",
    )
    run.add_argument("--client-id", default=None, help="Optional client id; auto-generated if omitted")
    run.add_argument("--no-wait", action="store_true", help="Submit only; do not wait/download")
    run.add_argument("--poll-interval-s", type=float, default=2.0, help="Poll interval for job status")
    run.add_argument("--wait-timeout-s", type=float, default=3600.0, help="Wait timeout for job completion")
    run.add_argument("--outdir", default=None, help="If set, downloads all job output files into this directory")
    run.add_argument("--print-job-json", action="store_true", help="Print create-job response JSON")
    run.add_argument("--print-status-json", action="store_true", help="Print status JSON after completion")
    run.set_defaults(func=_cmd_run)

    up_img = sub.add_parser("upload-image", help="Upload an image to Comfy Cloud (input)")
    up_img.add_argument("path", help="Local image path")
    up_img.set_defaults(func=_cmd_upload_image)

    up_mask = sub.add_parser("upload-mask", help="Upload a mask image to Comfy Cloud (input)")
    up_mask.add_argument("path", help="Local image path")
    up_mask.set_defaults(func=_cmd_upload_mask)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
