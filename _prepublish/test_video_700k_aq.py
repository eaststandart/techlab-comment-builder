#!/usr/bin/env python3
"""Изолированное сравнение aq-mode для VP9 при целевом битрейте 700 кбит/с.

Триггер push в отдельном workflow запускает только этот эксперимент.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "VID_20261205_113626.mp4"
HANDBRAKE = ROOT / "730633879-0a99069c-7da2-4819-b9fd-8a6b2edf2b5d.webm"
REPORT = ROOT / "test_video_700k_aq.json"

FILTER = (
    "bwdif=mode=send_frame:parity=auto:deint=interlaced,"
    "scale=720:480:flags=lanczos,setsar=853/720"
)
COMMON_VIDEO = [
    "-vf", FILTER,
    "-pix_fmt", "yuv420p",
    "-r", "30000/1001",
    "-c:v", "libvpx-vp9",
    "-b:v", "700k",
    "-deadline", "good",
    "-cpu-used", "0",
    "-color_range", "tv",
]
OUTPUTS = {mode: ROOT / f"test_700k_aq{mode}.webm" for mode in range(4)}


def run(args: list[str]) -> str:
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return (result.stdout + "\n" + result.stderr).strip()


def probe(path: Path) -> dict:
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size,bit_rate:"
        "stream=codec_type,codec_name,width,height,sample_aspect_ratio,"
        "display_aspect_ratio,avg_frame_rate,sample_rate,channels,color_range",
        "-of", "json", str(path),
    ], check=True, text=True, capture_output=True)
    data = json.loads(result.stdout)
    return {
        "file": path.name,
        "size_bytes": path.stat().st_size,
        "size_kib": round(path.stat().st_size / 1024, 2),
        "duration_seconds": float(data.get("format", {}).get("duration", 0)),
        "format_bit_rate": data.get("format", {}).get("bit_rate"),
        "streams": data.get("streams", []),
    }


def encode_two_pass(output: Path, aq_mode: int) -> None:
    passlog = ROOT / f"test_passlog_aq{aq_mode}"
    try:
        for pass_number in (1, 2):
            command = [
                "ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE),
                "-map", "0:v:0", *COMMON_VIDEO,
                "-aq-mode", str(aq_mode),
                "-pass", str(pass_number),
                "-passlogfile", str(passlog),
            ]
            if pass_number == 1:
                command += ["-an", "-f", "null", os.devnull]
            else:
                command += [
                    "-map", "0:a:0?", "-c:a", "libopus",
                    "-b:a", "96k", "-ac", "1",
                    "-f", "webm", str(output),
                ]
            run(command)
    finally:
        for path in ROOT.glob(passlog.name + "*"):
            path.unlink(missing_ok=True)


def ssim(reference: Path, candidate: Path) -> str:
    filt = (
        "[0:v]scale=853:480:flags=lanczos,fps=30000/1001,setsar=1,"
        "setpts=PTS-STARTPTS[a];"
        "[1:v]scale=853:480:flags=lanczos,fps=30000/1001,setsar=1,"
        "setpts=PTS-STARTPTS[b];[a][b]ssim"
    )
    output = run([
        "ffmpeg", "-hide_banner", "-i", str(reference), "-i", str(candidate),
        "-filter_complex", filt, "-an", "-f", "null", "-",
    ])
    return next((line.strip() for line in output.splitlines() if "SSIM" in line), "SSIM unavailable")


def main() -> None:
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise SystemExit(f"Required executable not found: {binary}")
    for path in (SOURCE, HANDBRAKE):
        if not path.is_file():
            raise SystemExit(f"Required input is missing: {path}")

    for output in OUTPUTS.values():
        output.unlink(missing_ok=True)

    try:
        for aq_mode, output in OUTPUTS.items():
            encode_two_pass(output, aq_mode)

        report = {
            "test": "vp9_700k_two_pass_aq_mode_sweep",
            "source": probe(SOURCE),
            "handbrake_reference": probe(HANDBRAKE),
            "fixed_parameters": {
                "video_codec": "libvpx-vp9",
                "target_video_bitrate": "700k",
                "passes": 2,
                "cpu_used": 0,
                "deadline": "good",
                "geometry": "720x480 storage, SAR 853:720",
                "fps": "30000/1001",
                "color_range": "tv",
                "audio": "Opus 96k mono",
                "only_variable": "aq-mode (0, 1, 2, 3)",
            },
            "outputs": [probe(path) for path in OUTPUTS.values()],
            "ssim_vs_source": {
                path.name: ssim(SOURCE, path)
                for path in [HANDBRAKE, *OUTPUTS.values()]
            },
            "ssim_vs_handbrake": {
                path.name: ssim(HANDBRAKE, path)
                for path in OUTPUTS.values()
            },
        }
        REPORT.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        for path in ROOT.glob("test_passlog_aq*"):
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
