#!/usr/bin/env python3
"""Compare current single-pass CRF 25 with two-pass CRF 25 using identical settings."""
# Dedicated workflow trigger: [crf25-two-pass]

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "video"
SOURCE = DATA / "source" / "CRF25" / "handybrake_original.mp4"
OUTPUTS = DATA / "results"
REPORTS = DATA / "reports"
PASSLOG = OUTPUTS / "crf25_two_pass_stats"


def run(args: list[str]) -> str:
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return (result.stdout + "\n" + result.stderr).strip()


def probe(path: Path) -> dict:
    raw = run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,sample_aspect_ratio,display_aspect_ratio,avg_frame_rate,sample_rate,channels,color_range",
        "-of", "json", str(path),
    ])
    data = json.loads(raw)
    size = path.stat().st_size
    return {
        "file": path.name,
        "size_bytes": size,
        "size_mib": round(size / (1024 * 1024), 3),
        "duration_seconds": float(data.get("format", {}).get("duration", 0)),
        "streams": data.get("streams", []),
    }


def ssim(reference: Path, candidate: Path) -> str:
    # Normalize both inputs to exactly the same geometry and pixel format.
    # force_original_aspect_ratio=decrease can produce different rounded sizes
    # (for example 852x480 vs 854x480), which makes the SSIM filter fail.
    normalize = (
        "scale=854:480:flags=lanczos,setsar=1,format=yuv420p,"
        "fps=30,setpts=PTS-STARTPTS"
    )
    filt = f"[0:v]{normalize}[a];[1:v]{normalize}[b];[a][b]ssim"
    result = subprocess.run([
        "ffmpeg", "-hide_banner", "-filter_complex_threads", "1",
        "-i", str(reference), "-i", str(candidate),
        "-filter_complex", filt, "-an", "-f", "null", "-",
    ], text=True, capture_output=True)
    output = result.stdout + "\\n" + result.stderr
    if result.returncode:
        raise RuntimeError(
            f"SSIM failed for {reference.name} vs {candidate.name} "
            f"(exit {result.returncode}):\\n{result.stderr[-5000:]}"
        )
    return next((line.strip() for line in output.splitlines() if "SSIM" in line), "SSIM unavailable")


def video_options() -> list[str]:
    return [
        "-c:v", "libvpx-vp9", "-crf", "25", "-b:v", "0",
        "-vf", "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-pix_fmt", "yuv420p", "-r", "30",
        "-deadline", "good", "-cpu-used", "2",
    ]


def encode_single(output: Path) -> None:
    run([
        "ffmpeg", "-hide_banner", "-y", "-i", str(SOURCE),
        *video_options(),
        "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2",
        str(output),
    ])


def encode_two_pass(output: Path) -> None:
    common = video_options()
    run([
        "ffmpeg", "-hide_banner", "-y", "-i", str(SOURCE),
        *common, "-pass", "1", "-passlogfile", str(PASSLOG),
        "-an", "-f", "null", "/dev/null",
    ])
    run([
        "ffmpeg", "-hide_banner", "-y", "-i", str(SOURCE),
        *common, "-pass", "2", "-passlogfile", str(PASSLOG),
        "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2",
        str(output),
    ])


def main() -> None:
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise SystemExit(f"Required executable not found: {binary}")
    if not SOURCE.is_file():
        raise SystemExit(f"Source file is missing: {SOURCE}")

    OUTPUTS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    single = OUTPUTS / "crf25_single_pass.webm"
    double = OUTPUTS / "crf25_two_pass.webm"
    for path in (single, double, PASSLOG, Path(str(PASSLOG) + ".mbtree")):
        path.unlink(missing_ok=True)

    encode_single(single)
    encode_two_pass(double)

    single_size = single.stat().st_size
    double_size = double.stat().st_size
    report = {
        "test": "same_source_crf25_single_pass_vs_two_pass",
        "source": probe(SOURCE),
        "settings_shared_by_both_modes": {
            "video_codec": "libvpx-vp9",
            "crf": 25,
            "video_bitrate": "0 (constant-quality mode)",
            "scale": "maximum long side 854, even dimensions",
            "pixel_format": "yuv420p",
            "fps": 30,
            "deadline": "good",
            "cpu_used": 2,
            "audio_codec": "libvorbis",
            "audio_bitrate": "96k",
            "audio_channels": 1,
        },
        "modes": {
            "single_pass": "Current production CRF25 command; no pass flags",
            "two_pass": "Same CRF25 command and all same settings, with pass=1 and pass=2; first pass has no audio",
        },
        "outputs": {
            "single_pass": probe(single),
            "two_pass": probe(double),
        },
        "ssim_method": "Both videos normalized to 854x480, SAR 1:1, yuv420p and 30 fps before SSIM comparison",
        "comparison": {
            "two_pass_size_difference_bytes": double_size - single_size,
            "two_pass_size_difference_percent": round((double_size / single_size - 1) * 100, 2),
            "ssim_single_pass_vs_source": ssim(SOURCE, single),
            "ssim_two_pass_vs_source": ssim(SOURCE, double),
            "ssim_two_pass_vs_single_pass": ssim(single, double),
        },
        "production_module_modified": False,
        "note": "The test attempts the same CRF 25 / bitrate 0 settings in both passes. If libvpx-vp9 does not support this combination, the workflow will fail and its FFmpeg log will show the reason.",
    }
    report_path = REPORTS / "crf25_single_vs_two_pass.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
