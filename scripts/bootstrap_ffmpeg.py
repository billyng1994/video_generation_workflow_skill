from __future__ import annotations

import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url) as resp:  # noqa: S310
        data = resp.read()
    dest.write_bytes(data)


def ensure_ffmpeg(*, tools_dir: Path | None = None) -> Path:
    """
    Ensures a local ffmpeg.exe is available for this repo, downloading a portable build if needed.

    Returns the absolute path to ffmpeg.exe.
    """
    repo_root = Path(__file__).resolve().parents[1]
    root = Path(tools_dir) if tools_dir else (repo_root / "tools" / "ffmpeg")
    bin_dir = root / "bin"
    ffmpeg_exe = bin_dir / "ffmpeg.exe"
    ffprobe_exe = bin_dir / "ffprobe.exe"
    if ffmpeg_exe.is_file():
        return ffmpeg_exe.resolve()

    url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
    zip_path = root / "ffmpeg-release-essentials.zip"

    print(f"Downloading ffmpeg from {url} ...")
    _download(url, zip_path)

    extract_dir = root / "_extract"
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(extract_dir)

    candidates = list(extract_dir.rglob("ffmpeg.exe"))
    if not candidates:
        raise RuntimeError(f"ffmpeg.exe not found after extracting {zip_path}")

    ffmpeg_src = candidates[0]
    ffprobe_candidates = list(extract_dir.rglob("ffprobe.exe"))
    ffprobe_src = ffprobe_candidates[0] if ffprobe_candidates else None

    bin_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ffmpeg_src, ffmpeg_exe)
    if ffprobe_src:
        shutil.copy2(ffprobe_src, ffprobe_exe)

    try:
        zip_path.unlink(missing_ok=True)
    except Exception:
        pass
    try:
        shutil.rmtree(extract_dir)
    except Exception:
        pass

    return ffmpeg_exe.resolve()


def main(argv: list[str] | None = None) -> int:
    ffmpeg_path = ensure_ffmpeg()
    print(str(ffmpeg_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

