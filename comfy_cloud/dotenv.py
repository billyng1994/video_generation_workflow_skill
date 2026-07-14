from __future__ import annotations

import os
from pathlib import Path


def _parse_dotenv_value(raw: str) -> str:
    v = raw.strip()
    if len(v) >= 2 and ((v[0] == v[-1] == '"') or (v[0] == v[-1] == "'")):
        v = v[1:-1]
    return v


def load_dotenv(*, override: bool = False) -> Path | None:
    """
    Loads environment variables from a `.env` file.

    Search order:
      1) `.env` in current working directory
      2) `.env` in repo root (parent of this package)

    By default, this does NOT override already-set environment variables.
    Returns the loaded path, or None if no .env was found.
    """
    candidates = []
    cwd_env = Path.cwd() / ".env"
    if cwd_env.is_file():
        candidates.append(cwd_env)

    repo_root_env = Path(__file__).resolve().parents[1] / ".env"
    if repo_root_env.is_file() and repo_root_env not in candidates:
        candidates.append(repo_root_env)

    if not candidates:
        return None

    env_path = candidates[0]
    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("export "):
            s = s.removeprefix("export ").strip()
        if "=" not in s:
            continue
        key, value_raw = s.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = _parse_dotenv_value(value_raw)

        if override or not os.environ.get(key):
            os.environ[key] = value

    return env_path

