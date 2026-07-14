from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def run(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n\n{proc.stdout}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=(
            "Generate a single shot end-to-end, enforcing the repo folder structure: "
            "storyboard/scene_<N>/(first_frame|dialogue) and shots/."
        )
    )
    p.add_argument("--scene", type=int, required=True)
    p.add_argument("--shot", type=int, required=True)
    p.add_argument("--background-image", required=True, help="Local background image path")
    p.add_argument("--character-image", required=True, help="Local character reference image path (must be consistent across shots)")
    p.add_argument("--first-frame-prompt", required=True, help="Prompt to compose background + character into one first frame")
    p.add_argument("--director-prompt", required=True, help="Prompt for LTX Director (camera + motion + action)")
    p.add_argument("--duration-seconds", type=int, default=5)
    p.add_argument("--fps", type=int, default=24)
    p.add_argument("--width", type=int, default=None)
    p.add_argument("--height", type=int, default=None)
    p.add_argument("--character-scale", type=float, default=None, help="Scale factor for compositing the character onto the background")
    p.add_argument("--x", type=int, default=None, help="Composite X offset for character placement")
    p.add_argument("--y", type=int, default=None, help="Composite Y offset for character placement")

    p.add_argument("--dialogue-text", default=None, help="Dialogue/VO text for this shot")
    p.add_argument("--dialogue-file", default=None, help="Text file containing the dialogue/VO for this shot")
    p.add_argument(
        "--reference-audio",
        default=None,
        help="Reference voice audio (mp3). If provided, tries Comfy Cloud dialogue-audio generation first.",
    )
    p.add_argument(
        "--fallback-local-tts",
        action="store_true",
        help="If Comfy Cloud dialogue-audio fails, fall back to local Windows TTS (WAV).",
    )

    p.add_argument("--out-video", default=None, help="Optional exact output MP4 path")
    args = p.parse_args(argv)

    scene_dir = Path("storyboard") / f"scene_{int(args.scene):02d}"
    first_frame_dir = scene_dir / "first_frame"
    dialogue_dir = scene_dir / "dialogue"
    shots_dir = Path("shots")

    first_frame_path = first_frame_dir / f"shot_{int(args.shot):02d}.png"

    if args.out_video:
        out_video = Path(args.out_video)
    else:
        out_video = shots_dir / f"scene_{int(args.scene):02d}_shot_{int(args.shot):02d}.mp4"

    # 1) First frame
    first_frame_dir.mkdir(parents=True, exist_ok=True)
    if not first_frame_path.is_file():
        cmd = [
            sys.executable,
            str(_PROJECT_ROOT / "scripts" / "generate_first_frame_image.py"),
            "--scene",
            str(int(args.scene)),
            "--shot",
            str(int(args.shot)),
            "--image",
            str(args.background_image),
            "--image",
            str(args.character_image),
            "--prompt",
            str(args.first_frame_prompt),
            "--out",
            str(first_frame_path),
        ]
        if args.character_scale is not None:
            cmd.extend(["--character-scale", str(float(args.character_scale))])
        if args.x is not None:
            cmd.extend(["--x", str(int(args.x))])
        if args.y is not None:
            cmd.extend(["--y", str(int(args.y))])
        run(cmd)

    # Dialogue text
    dialogue_text = args.dialogue_text
    if not dialogue_text and args.dialogue_file:
        dialogue_text = Path(args.dialogue_file).read_text(encoding="utf-8").strip()
    if not dialogue_text:
        raise SystemExit("Provide --dialogue-text or --dialogue-file.")

    # 2) Dialogue audio
    dialogue_dir.mkdir(parents=True, exist_ok=True)
    dialogue_audio_mp3 = dialogue_dir / f"shot_{int(args.shot):02d}.mp3"
    dialogue_audio_wav = dialogue_dir / f"shot_{int(args.shot):02d}.wav"

    dialogue_audio = None
    if args.reference_audio:
        try:
            run(
                [
                    sys.executable,
                    str(_PROJECT_ROOT / "scripts" / "generate_dialogue_audio.py"),
                    "--scene",
                    str(int(args.scene)),
                    "--shot",
                    str(int(args.shot)),
                    "--reference-audio",
                    str(args.reference_audio),
                    "--prompt",
                    dialogue_text,
                    "--out",
                    str(dialogue_audio_mp3),
                ]
            )
            dialogue_audio = dialogue_audio_mp3
        except SystemExit as e:
            if not args.fallback_local_tts:
                raise
            print(f"Comfy dialogue-audio failed; falling back to local TTS. Details:\n{e}", file=sys.stderr)

    if dialogue_audio is None:
        # Local TTS fallback (WAV)
        tts_ps1 = _PROJECT_ROOT / "scripts" / "generate_local_tts.ps1"
        run(
            [
                "powershell",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(tts_ps1),
                "-Text",
                dialogue_text,
                "-OutWav",
                str(dialogue_audio_wav),
                "-Rate",
                "-1",
            ]
        )
        dialogue_audio = dialogue_audio_wav

    # 3) Director shot
    shots_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(_PROJECT_ROOT / "scripts" / "generate_director_shot.py"),
        "--scene",
        str(int(args.scene)),
        "--shot",
        str(int(args.shot)),
        "--image",
        str(first_frame_path),
        "--audio",
        str(dialogue_audio),
        "--prompt",
        str(args.director_prompt),
        "--duration-seconds",
        str(int(args.duration_seconds)),
        "--fps",
        str(int(args.fps)),
        "--out",
        str(out_video),
        "--verify-audio",
    ]
    if args.width is not None:
        cmd.extend(["--width", str(int(args.width))])
    if args.height is not None:
        cmd.extend(["--height", str(int(args.height))])

    run(cmd)

    print(out_video)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
