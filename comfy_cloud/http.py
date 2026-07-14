from __future__ import annotations

import json
import mimetypes
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Mapping


class HttpError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, body: bytes | None = None):
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


def _encode_multipart_formdata(
    *,
    fields: Mapping[str, str] | None = None,
    files: Mapping[str, str] | None = None,
) -> tuple[bytes, str]:
    boundary = "----comfycloudboundary" + os.urandom(8).hex()
    parts: list[bytes] = []

    def add_line(s: str) -> None:
        parts.append(s.encode("utf-8"))

    if fields:
        for name, value in fields.items():
            add_line(f"--{boundary}")
            add_line(f'Content-Disposition: form-data; name="{name}"')
            add_line("")
            add_line(value)

    if files:
        for name, path in files.items():
            filename = os.path.basename(path)
            mime_type, _ = mimetypes.guess_type(filename)
            mime_type = mime_type or "application/octet-stream"

            add_line(f"--{boundary}")
            add_line(f'Content-Disposition: form-data; name="{name}"; filename="{filename}"')
            add_line(f"Content-Type: {mime_type}")
            add_line("")
            with open(path, "rb") as f:
                parts.append(f.read())

    add_line(f"--{boundary}--")
    add_line("")
    body = b"\r\n".join(parts)
    return body, boundary


def request(
    *,
    method: str,
    url: str,
    headers: Mapping[str, str] | None = None,
    json_body: Any | None = None,
    data: bytes | None = None,
    timeout_s: float = 60.0,
) -> HttpResponse:
    request_headers = dict(headers or {})
    payload: bytes | None = None

    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    elif data is not None:
        payload = data

    req = urllib.request.Request(url=url, method=method.upper(), data=payload)
    for key, value in request_headers.items():
        req.add_header(key, value)

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body_bytes = resp.read()
            headers_map = {k.lower(): v for k, v in resp.headers.items()}
            return HttpResponse(status=resp.status, headers=headers_map, body=body_bytes)
    except urllib.error.HTTPError as e:
        body_bytes = e.read() if hasattr(e, "read") else b""
        raise HttpError(
            f"HTTP {e.code} for {method.upper()} {url}",
            status=int(getattr(e, "code", 0) or 0),
            body=body_bytes,
        ) from e
    except urllib.error.URLError as e:
        raise HttpError(f"Network error for {method.upper()} {url}: {e}") from e


def request_json(
    *,
    method: str,
    url: str,
    headers: Mapping[str, str] | None = None,
    json_body: Any | None = None,
    timeout_s: float = 60.0,
) -> Any:
    resp = request(method=method, url=url, headers=headers, json_body=json_body, timeout_s=timeout_s)
    try:
        return resp.json()
    except Exception as e:  # noqa: BLE001
        raise HttpError(
            f"Expected JSON response but got {len(resp.body)} bytes (status {resp.status})",
            status=resp.status,
            body=resp.body,
        ) from e


def request_multipart(
    *,
    method: str,
    url: str,
    headers: Mapping[str, str] | None = None,
    fields: Mapping[str, str] | None = None,
    files: Mapping[str, str] | None = None,
    timeout_s: float = 120.0,
) -> HttpResponse:
    body, boundary = _encode_multipart_formdata(fields=fields, files=files)
    request_headers = dict(headers or {})
    request_headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    return request(method=method, url=url, headers=request_headers, data=body, timeout_s=timeout_s)


def with_query_params(url: str, params: Mapping[str, str | int | None]) -> str:
    parsed = urllib.parse.urlparse(url)
    query = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
    for k, v in params.items():
        if v is None:
            continue
        query[k] = str(v)
    new_query = urllib.parse.urlencode(query)
    return urllib.parse.urlunparse(parsed._replace(query=new_query))

