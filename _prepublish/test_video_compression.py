#!/usr/bin/env python3
"""Isolated VP9 comparison test. Does not import or modify constructor modules."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "VID_20261205_113626.mp4"
HANDBRAKE = ROOT / "730633879-0a99069c-7da2-4819-b9fd-8a6b2edf2b5d.webm"
OLD_FFMPEG = ROOT / "730723247-e7245a14-bdd2-424a-b41e-5683f0d2e278.webm"
NEW_FFMPEG = ROOT / "test_ffmpeg_vp9_crf25_cpu1.webm"
REPORT = ROOT / "test_ffmpeg_comparison.json"


def run(args: list[str]) -> str:
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return (result.stdout + "\n" + result.stderr).strip()


def probe(path: Path) -> dict:
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,avg_frame_rate,sample_rate,channels",
        "-of", "json", str(path),
    ], check=True, text=True, capture_output=True)
    data = json.loads(result.stdout)
    return {
        "file": path.name,
        "size_bytes": path.stat().st_size,
        "size_kib": round(path.stat().st_size / 1024, 2),
        "duration_seconds": float(data.get("format", {}).get("duration", 0)),
        "streams": data.get("streams", []),
    }


def ssim(reference: Path, candidate: Path) -> str:
    # Normalize geometry and frame rate for a fair frame-by-frame comparison.
    filt = (
        "[0:v]scale=854:480:flags=lanczos,fps=30,setpts=PTS-STARTPTS[a];"
        "[1:v]scale=854:480:flags=lanczos,fps=30,setpts=PTS-STARTPTS[b];"
        "[a][b]ssim"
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
    for path in (SOURCE, HANDBRAKE, OLD_FFMPEG):
        if not path.is_file():
            raise SystemExit(f"Required input is missing: {path}")

    # New isolated test: VP9 CRF 25, cpu-used 1, 30 fps, 854x480,
    # Opus 96 kb/s mono. No bitrate-capped 700 kb/s mode.
    run([
        "ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:v", "libvpx-vp9", "-crf", "25", "-b:v", "0",
        "-c:a", "libopus", "-b:a", "96k", "-ac", "1",
        "-strict", "-2",
        "-deadline", "good", "-cpu-used", "1",
        "-f", "webm", str(NEW_FFMPEG),
    ])

    files = [SOURCE, HANDBRAKE, OLD_FFMPEG, NEW_FFMPEG]
    report = {
        "test": "isolated_ffmpeg_vp9_crf25_cpu_used_1",
        "settings": {
            "video_codec": "libvpx-vp9",
            "crf": 25,
            "cpu_used": 1,
            "deadline": "good",
            "fps": 30,
            "size": "854x480",
            "audio_codec": "libopus",
            "audio_bitrate": "96k",
            "audio_channels": 1,
            "bitrate_cap_700k": False,
        },
        "files": [probe(path) for path in files],
        "ssim_vs_source": {
            path.name: ssim(SOURCE, path)
            for path in (HANDBRAKE, OLD_FFMPEG, NEW_FFMPEG)
        },
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
