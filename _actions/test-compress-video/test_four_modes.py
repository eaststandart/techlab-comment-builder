#!/usr/bin/env python3
"""Сравнение четырёх режимов из media_compressor_video.py на одном исходнике."""
# Workflow trigger: [four-modes]

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "video"
SOURCE = DATA / "source" / "CRF25" / "handybrake_original.mp4"
OUTPUTS = DATA / "results"
REPORTS = DATA / "reports"
PASSLOG_CRF = OUTPUTS / ".passlog-crf25-two-pass"
PASSLOG_AQ2 = OUTPUTS / ".passlog-700k-aq2"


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


def geo_audio_opts() -> list[str]:
    # Точно соответствует общим параметрам однопроходных режимов в рабочем модуле.
    return [
        "-vf", "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2",
        "-deadline", "good", "-cpu-used", "2", "-y",
    ]


def geo_video_opts() -> list[str]:
    return [
        "-vf", "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-pix_fmt", "yuv420p", "-r", "30",
    ]


def encode_crf25_single(output: Path) -> None:
    run([
        "ffmpeg", "-hide_banner", "-i", str(SOURCE),
        "-c:v", "libvpx-vp9", "-crf", "25", "-b:v", "0",
        *geo_audio_opts(), str(output),
    ])


def encode_crf25_two_pass(output: Path) -> None:
    common = [
        "ffmpeg", "-hide_banner", "-i", str(SOURCE),
        "-c:v", "libvpx-vp9", "-crf", "25", "-b:v", "0",
        *geo_video_opts(), "-deadline", "good", "-cpu-used", "2",
    ]
    try:
        run([
            *common, "-pass", "1", "-passlogfile", str(PASSLOG_CRF),
            "-an", "-f", "null", os.devnull, "-y",
        ])
        run([
            *common, "-pass", "2", "-passlogfile", str(PASSLOG_CRF),
            "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2",
            "-y", str(output),
        ])
    finally:
        for path in OUTPUTS.glob(PASSLOG_CRF.name + "*"):
            path.unlink(missing_ok=True)


def encode_700k_single(output: Path) -> None:
    run([
        "ffmpeg", "-hide_banner", "-i", str(SOURCE),
        "-c:v", "libvpx-vp9", "-b:v", "700k",
        *geo_audio_opts(), str(output),
    ])


def encode_700k_aq2_two_pass(output: Path) -> None:
    common = [
        "ffmpeg", "-hide_banner", "-i", str(SOURCE),
        "-c:v", "libvpx-vp9", "-b:v", "700k",
        *geo_video_opts(), "-deadline", "good", "-cpu-used", "0",
        "-aq-mode", "2", "-row-mt", "0",
    ]
    try:
        run([
            *common, "-pass", "1", "-passlogfile", str(PASSLOG_AQ2),
            "-an", "-f", "null", os.devnull, "-y",
        ])
        run([
            *common, "-pass", "2", "-passlogfile", str(PASSLOG_AQ2),
            "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2",
            "-y", str(output),
        ])
    finally:
        for path in OUTPUTS.glob(PASSLOG_AQ2.name + "*"):
            path.unlink(missing_ok=True)


def main() -> None:
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise SystemExit(f"Required executable not found: {binary}")
    if not SOURCE.is_file():
        raise SystemExit(f"Source file is missing: {SOURCE}")

    OUTPUTS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    modes = [
        ("1_crf25_single_pass", OUTPUTS / "mode1_crf25_single_pass.webm", encode_crf25_single),
        ("2_crf25_two_pass", OUTPUTS / "mode2_crf25_two_pass.webm", encode_crf25_two_pass),
        ("3_700k_single_pass", OUTPUTS / "mode3_700k_single_pass.webm", encode_700k_single),
        ("4_700k_aq2_two_pass", OUTPUTS / "mode4_700k_aq2_two_pass.webm", encode_700k_aq2_two_pass),
    ]
    for _, output, _ in modes:
        output.unlink(missing_ok=True)

    for name, output, encoder in modes:
        print(f"\n=== MODE: {name} ===", flush=True)
        encoder(output)
        print(f"{name}: {output.stat().st_size} bytes", flush=True)

    results = {name: probe(output) for name, output, _ in modes}
    report = {
        "test": "four_video_compression_modes_same_source",
        "source": probe(SOURCE),
        "modes": {
            "1_crf25_single_pass": "Current production CRF25 command; one pass.",
            "2_crf25_two_pass": "Same CRF25, bitrate 0 and encoder settings; two passes, first pass without audio.",
            "3_700k_single_pass": "Current production 700k command; one pass.",
            "4_700k_aq2_two_pass": "Current production 700k AQ2 command; two passes, cpu-used=0, aq-mode=2, row-mt=0.",
        },
        "shared_output_settings": {
            "maximum_long_side": 854,
            "even_dimensions": True,
            "pixel_format": "yuv420p",
            "fps": 30,
            "audio_codec": "libvorbis",
            "audio_bitrate": "96k",
            "audio_channels": 1,
            "deadline": "good",
        },
        "outputs": results,
        "ssim_vs_original": {
            name: ssim(SOURCE, output) for name, output, _ in modes
        },
        "ssim_between_modes": {
            f"{left[0]}_vs_{right[0]}": ssim(left[1], right[1])
            for i, left in enumerate(modes)
            for right in modes[i + 1:]
        },
        "production_module_modified": False,
        "note": "The four command profiles are reproduced in this isolated test. The production module is not imported or modified. CRF25 two-pass is an experimental use of the same CRF25/bitrate-0 settings with pass flags.",
    }
    report_path = REPORTS / "four_video_compression_modes_comparison.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n=== COMPARISON REPORT ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
