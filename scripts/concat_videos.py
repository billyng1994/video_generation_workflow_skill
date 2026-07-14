from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from bootstrap_ffmpeg import ensure_ffmpeg


def run(cmd: list[str], *, cwd: Path | None = None) -> None:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n\n{proc.stdout}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Concatenate mp4 videos in a folder into a single mp4 (ffmpeg concat).")
    p.add_argument("--indir", required=True, help="Input directory containing .mp4 files")
    p.add_argument("--out", required=True, help="Output mp4 path")
    p.add_argument("--pattern", default="*.mp4", help="Glob pattern (default: *.mp4)")
    p.add_argument("--copy", action="store_true", help="Try stream copy (fast). If it fails, rerun without --copy.")
    args = p.parse_args(argv)

    indir = Path(args.indir)
    if not indir.is_dir():
        raise SystemExit(f"Not a directory: {indir}")

    videos = sorted([p for p in indir.glob(args.pattern) if p.is_file()])
    if not videos:
        raise SystemExit(f"No videos found in {indir} (pattern: {args.pattern})")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path_abs = out_path.resolve()

    ffmpeg = str(ensure_ffmpeg())
    concat_list = indir / "_concat.txt"
    concat_list.write_text("".join([f"file '{v.name}'\n" for v in videos]), encoding="utf-8")

    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        concat_list.name,
    ]
    if args.copy:
        cmd += ["-c", "copy"]
    else:
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    cmd += [str(out_path_abs)]

    run(cmd, cwd=indir)
    print(str(out_path_abs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
