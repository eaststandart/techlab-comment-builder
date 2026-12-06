#!/usr/bin/env python3
"""Сравнение четырёх режимов кодирования при двух вариантах геометрии на VID_20261205_113626.mp4."""
# Workflow trigger: [eight-modes]

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "video"
SOURCE = DATA / "source" / "700k" / "VID_20261205_113626.mp4"
OUTPUTS = DATA / "results"
REPORTS = DATA / "reports"
PASSLOG = OUTPUTS / ".passlog"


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
    # Учитываем SAR: оба видео масштабируются до одинакового отображаемого кадра.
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
    output = result.stdout + "\n" + result.stderr
    if result.returncode:
        raise RuntimeError(
            f"SSIM failed for {reference.name} vs {candidate.name} "
            f"(exit {result.returncode}):\n{result.stderr[-5000:]}"
        )
    return next((line.strip() for line in output.splitlines() if "SSIM" in line), "SSIM unavailable")


GEOMETRIES = {
    "854x480_sar1": {
        "filter": "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "description": "854x480, SAR 1:1",
        "width": 854,
        "height": 480,
        "sar": "1:1",
    },
    "720x480_sar853_720": {
        "filter": "scale=720:480,setsar=853/720",
        "description": "720x480, SAR 853:720 (display aspect approximately 854x480)",
        "width": 720,
        "height": 480,
        "sar": "853:720",
    },
}


def output_opts(geometry: dict) -> list[str]:
    return [
        "-vf", geometry["filter"],
        "-pix_fmt", "yuv420p", "-r", "30",
    ]


def encode(mode: str, geometry: dict, output: Path) -> None:
    base = ["ffmpeg", "-hide_banner", "-i", str(SOURCE), "-c:v", "libvpx-vp9"]
    geo = output_opts(geometry)
    audio = ["-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2"]
    common = ["-deadline", "good"]

    if mode == "1_crf25_single":
        run(base + ["-crf", "25", "-b:v", "0"] + geo +
            common + ["-cpu-used", "2"] + audio + ["-y", str(output)])
        return

    if mode == "2_crf25_two_pass":
        video = base + ["-crf", "25", "-b:v", "0"] + geo + common + ["-cpu-used", "2"]
        try:
            run(video + ["-pass", "1", "-passlogfile", str(PASSLOG) + "-crf25",
                         "-an", "-f", "null", os.devnull, "-y"])
            run(video + ["-pass", "2", "-passlogfile", str(PASSLOG) + "-crf25"] +
                audio + ["-y", str(output)])
        finally:
            for path in OUTPUTS.glob(PASSLOG.name + "-crf25*"):
                path.unlink(missing_ok=True)
        return

    if mode == "3_700k_single":
        run(base + ["-b:v", "700k"] + geo + common +
            ["-cpu-used", "2"] + audio + ["-y", str(output)])
        return

    if mode == "4_700k_aq2_two_pass":
        video = (base + ["-b:v", "700k"] + geo + common +
                 ["-cpu-used", "0", "-aq-mode", "2", "-row-mt", "0"])
        try:
            run(video + ["-pass", "1", "-passlogfile", str(PASSLOG) + "-aq2",
                         "-an", "-f", "null", os.devnull, "-y"])
            run(video + ["-pass", "2", "-passlogfile", str(PASSLOG) + "-aq2"] +
                audio + ["-y", str(output)])
        finally:
            for path in OUTPUTS.glob(PASSLOG.name + "-aq2*"):
                path.unlink(missing_ok=True)
        return

    raise ValueError(f"Unknown encoding mode: {mode}")


def main() -> None:
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise SystemExit(f"Required executable not found: {binary}")
    if not SOURCE.is_file():
        raise SystemExit(f"Source file is missing: {SOURCE}")

    OUTPUTS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)

    mode_names = [
        "1_crf25_single",
        "2_crf25_two_pass",
        "3_700k_single",
        "4_700k_aq2_two_pass",
    ]
    outputs = []
    for geometry_name, geometry in GEOMETRIES.items():
        for mode in mode_names:
            filename = f"{mode}__{geometry_name}.webm"
            outputs.append((mode, geometry_name, geometry, OUTPUTS / filename))

    for _, _, _, output in outputs:
        output.unlink(missing_ok=True)

    for mode, geometry_name, geometry, output in outputs:
        print(f"\n=== {mode} | {geometry_name} ===", flush=True)
        encode(mode, geometry, output)
        print(f"{output.name}: {output.stat().st_size} bytes", flush=True)

    results = {}
    for mode, geometry_name, geometry, output in outputs:
        key = f"{mode}__{geometry_name}"
        results[key] = {
            "mode": mode,
            "geometry": geometry["description"],
            "expected_geometry": {
                "width": geometry["width"],
                "height": geometry["height"],
                "sar": geometry["sar"],
            },
            **probe(output),
            "ssim_vs_original": ssim(SOURCE, output),
        }

    report = {
        "test": "eight_video_compression_variants_vid_20261205_113626",
        "source": probe(SOURCE),
        "modes": {
            "1_crf25_single": "CRF 25, bitrate 0, one pass, cpu-used=2.",
            "2_crf25_two_pass": "CRF 25, bitrate 0, two passes, cpu-used=2.",
            "3_700k_single": "700k target bitrate, one pass, cpu-used=2.",
            "4_700k_aq2_two_pass": "700k target bitrate, two passes, cpu-used=0, aq-mode=2, row-mt=0.",
        },
        "geometries": GEOMETRIES,
        "shared_output_settings": {
            "pixel_format": "yuv420p",
            "fps": 30,
            "audio_codec": "libvorbis",
            "audio_bitrate": "96k",
            "audio_channels": 1,
            "deadline": "good",
        },
        "ssim_method": "The original and every output are normalized to 854x480, SAR 1:1, yuv420p, 30 fps, with timestamps reset before SSIM.",
        "outputs": results,
        "production_module_modified": False,
        "note": "The same four encoding command profiles are tested at both geometries. The 720x480 variant carries SAR 853:720 so its displayed frame is approximately 854x480. The production media_compressor_video.py is not imported or modified.",
    }
    report_path = REPORTS / "eight_video_compression_variants_VID_20261205_113626_comparison.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n=== COMPARISON REPORT ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
