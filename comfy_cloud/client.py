from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .dotenv import load_dotenv
from .http import HttpError, request, request_json, request_multipart, with_query_params
from .workflow import extract_output_files


class ComfyCloudError(RuntimeError):
    pass


def _env(*names: str) -> str | None:
    for n in names:
        v = os.environ.get(n)
        if v:
            return v
    return None


@dataclass(frozen=True)
class JobResult:
    job_id: str
    raw_create_response: Any


class ComfyCloudClient:
    """
    Client for Comfy Cloud's REST API (https://cloud.comfy.org).

    It is also compatible with many self-hosted ComfyUI instances that expose
    similar endpoints under `/api/*` (base_url override).
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        load_dotenv()
        self.base_url = (base_url or _env("COMFY_CLOUD_BASE_URL") or "https://cloud.comfy.org").rstrip("/")
        self.api_key = api_key or _env("COMFY_CLOUD_API_KEY", "COMFYUI_CLOUD_API_KEY")
        if not self.api_key:
            raise ComfyCloudError(
                "Missing API key. Set COMFYUI_CLOUD_API_KEY (or COMFY_CLOUD_API_KEY)."
            )
        self.timeout_s = timeout_s

    @property
    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key}

    def create_job(self, *, workflow: Mapping[str, Any], client_id: str | None = None) -> JobResult:
        payload = {"prompt": workflow, "client_id": client_id or str(uuid.uuid4())}
        url = f"{self.base_url}/api/prompt"
        data = request_json(
            method="POST",
            url=url,
            headers=self._headers,
            json_body=payload,
            timeout_s=self.timeout_s,
        )

        job_id = None
        if isinstance(data, dict):
            # ComfyUI-compatible servers often return `prompt_id`.
            for k in ("job_id", "jobId", "id", "prompt_id", "promptId"):
                if isinstance(data.get(k), (str, int)):
                    job_id = str(data[k])
                    break
        if not job_id:
            raise ComfyCloudError(f"Create job response did not include a job id: {data!r}")
        return JobResult(job_id=job_id, raw_create_response=data)

    def get_job_status(self, job_id: str) -> Any:
        url = f"{self.base_url}/api/job/{job_id}/status"
        return request_json(method="GET", url=url, headers=self._headers, timeout_s=self.timeout_s)

    def get_job_details(self, job_id: str) -> Any:
        url = f"{self.base_url}/api/jobs/{job_id}"
        return request_json(method="GET", url=url, headers=self._headers, timeout_s=self.timeout_s)

    def wait_for_job(
        self,
        job_id: str,
        *,
        timeout_s: float = 60 * 60,
        poll_interval_s: float = 2.0,
    ) -> Any:
        deadline = time.time() + timeout_s
        last = None
        while time.time() < deadline:
            last = self.get_job_status(job_id)
            status = _normalize_status(last)
            # Different ComfyUI/Comfy Cloud deployments use slightly different
            # terminal status labels (e.g. "error").
            if status in ("SUCCESS", "FAILED", "CANCELLED", "ERROR"):
                return last
            time.sleep(poll_interval_s)
        raise ComfyCloudError(f"Timed out waiting for job {job_id}. Last status: {last!r}")

    def upload_image(self, path: str | Path) -> Any:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(str(p))
        url = f"{self.base_url}/api/upload/image"
        resp = request_multipart(
            method="POST",
            url=url,
            headers=self._headers,
            files={"image": str(p)},
            timeout_s=max(self.timeout_s, 120.0),
        )
        try:
            return resp.json()
        except Exception:
            return {"raw": resp.body.decode("utf-8", errors="replace")}

    def upload_mask(self, path: str | Path) -> Any:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(str(p))
        url = f"{self.base_url}/api/upload/mask"
        resp = request_multipart(
            method="POST",
            url=url,
            headers=self._headers,
            files={"image": str(p)},
            timeout_s=max(self.timeout_s, 120.0),
        )
        try:
            return resp.json()
        except Exception:
            return {"raw": resp.body.decode("utf-8", errors="replace")}

    def view_file(self, *, filename: str, type: str | None = None, subfolder: str | None = None) -> bytes:
        url = f"{self.base_url}/api/view"
        url = with_query_params(url, {"filename": filename, "type": type, "subfolder": subfolder})
        resp = request(method="GET", url=url, headers=self._headers, timeout_s=max(self.timeout_s, 120.0))
        if resp.status != 200:
            raise HttpError(f"Unexpected status {resp.status} for GET {url}", status=resp.status, body=resp.body)
        return resp.body

    def download_job_outputs(self, job_id: str, out_dir: str | Path) -> list[Path]:
        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)

        details = self.get_job_details(job_id)
        files = extract_output_files(details)
        if not files:
            return []

        written: list[Path] = []
        for f in files:
            data = self.view_file(filename=f.filename, type=f.type, subfolder=f.subfolder)
            target = _dedupe_path(out_path / f.filename)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            written.append(target)
        return written


def _normalize_status(status_obj: Any) -> str | None:
    if isinstance(status_obj, dict):
        for k in ("status", "state"):
            v = status_obj.get(k)
            if isinstance(v, str):
                return v.upper()
    if isinstance(status_obj, str):
        return status_obj.upper()
    return None


def _dedupe_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    for i in range(1, 10_000):
        candidate = path.with_name(f"{stem}_{i}{suffix}")
        if not candidate.exists():
            return candidate
    raise ComfyCloudError(f"Too many colliding files for {path}")
