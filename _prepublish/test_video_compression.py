#!/usr/bin/env python3
"""Isolated FFmpeg test matching the HandBrake profile shown in _prepublish screenshots."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "VID_20261205_113626.mp4"
HANDBRAKE = ROOT / "730633879-0a99069c-7da2-4819-b9fd-8a6b2edf2b5d.webm"
OLD_FFMPEG = ROOT / "730723247-e7245a14-bdd2-424a-b41e-5683f0d2e278.webm"
NEW_FFMPEG = ROOT / "test_ffmpeg_handbrake_match.webm"
REPORT = ROOT / "test_ffmpeg_comparison.json"
PASSLOG = ROOT / "test_ffmpeg_handbrake_match_passlog"

# HandBrake screenshot profile:
# storage 720x480, display 853x480 (SAR 853:720), VP9 CQ25,
# 30 FPS maximum, multi-pass, Slower preset, Decomb, Opus 96k mono.
VIDEO_FILTER = (
    "bwdif=mode=send_frame:parity=auto:deint=interlaced,"
    "scale=720:480:flags=lanczos,setsar=853/720"
)


def run(args: list[str]) -> str:
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return (result.stdout + "\n" + result.stderr).strip()


def probe(path: Path) -> dict:
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size,bit_rate:"
        "stream=codec_type,codec_name,width,height,sample_aspect_ratio,"
        "display_aspect_ratio,avg_frame_rate,sample_rate,channels,field_order,color_range",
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


def encode_handbrake_match() -> None:
    common_video = [
        "-vf", VIDEO_FILTER,
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:v", "libvpx-vp9",
        "-crf", "25",
        "-b:v", "0",
        "-deadline", "good",
        # libvpx-vp9 cpu-used 0 is its slowest/highest-effort setting.
        # This is the closest FFmpeg speed mapping for HandBrake's Slower preset.
        "-cpu-used", "0",
        "-auto-alt-ref", "1",
        "-color_range", "tv",
    ]

    # First pass is analysis-only. The second pass writes the final WebM.
    run([
        "ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE),
        "-map", "0:v:0",
        *common_video,
        "-an",
        "-pass", "1",
        "-passlogfile", str(PASSLOG),
        "-f", "null", os.devnull,
    ])

    run([
        "ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE),
        "-map", "0:v:0", "-map", "0:a:0?",
        *common_video,
        "-c:a", "libopus",
        "-b:a", "96k",
        "-ac", "1",
        # Audio sample rate is left on Auto, as in the HandBrake profile.
        "-pass", "2",
        "-passlogfile", str(PASSLOG),
        "-f", "webm",
        str(NEW_FFMPEG),
    ])


def ssim(reference: Path, candidate: Path) -> str:
    # Compare displayed images at 853x480, not the 720x480 storage raster.
    filt = (
        "[0:v]scale=853:480:flags=lanczos,fps=30,setsar=1,setpts=PTS-STARTPTS[a];"
        "[1:v]scale=853:480:flags=lanczos,fps=30,setsar=1,setpts=PTS-STARTPTS[b];"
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

    try:
        encode_handbrake_match()
        files = [SOURCE, HANDBRAKE, OLD_FFMPEG, NEW_FFMPEG]
        report = {
            "test": "isolated_ffmpeg_handbrake_profile_match",
            "settings": {
                "video_codec": "libvpx-vp9",
                "quality_mode": "constant_quality",
                "crf_cq": 25,
                "multipass": True,
                "deadline": "good",
                "cpu_used": 0,
                "handbrake_preset_equivalent": "Slower (closest FFmpeg mapping; not a byte-for-byte preset mapping)",
                "storage_size": "720x480",
                "display_size": "853x480",
                "sample_aspect_ratio": "853:720",
                "fps": "30 maximum (source is 30 FPS)",
                "decomb": "bwdif, interlaced frames only (FFmpeg approximation)",
                "pixel_format": "yuv420p",
                "color_range": "limited/tv",
                "audio_codec": "libopus",
                "audio_bitrate": "96k",
                "audio_channels": 1,
                "audio_sample_rate": "auto",
            },
            "files": [probe(path) for path in files],
            "ssim_vs_source": {
                path.name: ssim(SOURCE, path)
                for path in (HANDBRAKE, OLD_FFMPEG, NEW_FFMPEG)
            },
        }
        REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        for path in ROOT.glob(PASSLOG.name + "*"):
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
