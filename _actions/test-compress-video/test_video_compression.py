#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
@module  test_video_compression.py
@about   Универсальное сравнение параметров сжатия видео.
@purpose Запускает заданные конфигурацией режимы на 1–3 исходных файлах и формирует общий отчёт.
@author  TechLab
@version 1.0.0
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "video"
CONFIG_PATH = HERE / "config" / "video_compression.json"
OUTPUTS = DATA / "results"
REPORTS = DATA / "reports"
PASSLOG_DIR = OUTPUTS / ".passlogs"


def run(command: list[str]) -> str:
    result = subprocess.run(command, check=True, text=True, capture_output=True)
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
            f"SSIM failed for {reference.name} vs {candidate.name}: "
            f"{result.stderr[-3000:]}"
        )
    return next((line.strip() for line in output.splitlines() if "SSIM" in line), "SSIM unavailable")


def encode(source: Path, output: Path, mode: dict, geometry: dict, audio: dict) -> None:
    base = ["ffmpeg", "-hide_banner", "-i", str(source), "-c:v", "libvpx-vp9"]
    video = base + mode["video_options"] + [
        "-vf", geometry["filter"],
        "-pix_fmt", audio["pixel_format"],
        "-r", str(audio["fps"]),
    ]
    audio_options = [
        "-c:a", audio["audio_codec"],
        "-b:a", audio["audio_bitrate"],
        "-ac", str(audio["audio_channels"]),
        "-strict", "-2",
    ]
    if mode["passes"] == 1:
        run(video + audio_options + ["-y", str(output)])
        return

    PASSLOG_DIR.mkdir(parents=True, exist_ok=True)
    passlog = PASSLOG_DIR / f"{source.stem}_{output.stem}"
    try:
        run(video + [
            "-pass", "1", "-passlogfile", str(passlog),
            "-an", "-f", "null", "-y", os.devnull,
        ])
        run(video + [
            "-pass", "2", "-passlogfile", str(passlog),
        ] + audio_options + ["-y", str(output)])
    finally:
        for path in PASSLOG_DIR.glob(passlog.name + "*"):
            path.unlink(missing_ok=True)


def main() -> None:
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise SystemExit(f"Required executable not found: {binary}")

    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    sources = [DATA / "source" / name for name in config["source_files"]]
    if not 1 <= len(sources) <= 3:
        raise SystemExit("В конфигурации должно быть от 1 до 3 исходных видео.")
    for source in sources:
        if not source.is_file():
            raise SystemExit(f"Исходное видео не найдено: {source}")

    OUTPUTS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    results = {}

    for source in sources:
        source_key = source.stem
        source_report = {
            "source": probe(source),
            "variants": {},
        }
        for geometry_name, geometry in config["geometries"].items():
            for mode_name, mode in config["modes"].items():
                output = OUTPUTS / f"{source.stem}__{mode_name}__{geometry_name}.webm"
                output.unlink(missing_ok=True)
                print(f"\n=== {source.name} | {mode_name} | {geometry_name} ===", flush=True)
                encode(source, output, mode, geometry, config["output"])
                item = {
                    "mode_label": mode["label"],
                    "geometry": geometry["description"],
                    **probe(output),
                    "ssim_vs_source": ssim(source, output),
                }
                source_report["variants"][f"{mode_name}__{geometry_name}"] = item
                print(f"{output.name}: {item['size_bytes']} bytes | {item['ssim_vs_source']}", flush=True)
        results[source_key] = source_report

    production_source = OUTPUTS / "production_module_source.mp4"
    production_output = OUTPUTS / "production_module_check.webm"
    shutil.copy2(sources[0], production_source)
    production_output.unlink(missing_ok=True)
    module_path = HERE.parent / "media_compressor_video.py"
    spec = importlib.util.spec_from_file_location("media_compressor_video", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load production module: {module_path}")
    production_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(production_module)
    try:
        production_result = production_module.compress_video_to_webm(
            str(production_source), str(production_output)
        )
        if production_result is not True or not production_output.is_file():
            raise RuntimeError(
                f"Production module check failed: result={production_result!r}"
            )
        production_check = {
            "source": sources[0].name,
            "result": production_result,
            **probe(production_output),
        }
    finally:
        production_source.unlink(missing_ok=True)
        for temporary in OUTPUTS.glob("tmp_*"):
            if temporary.is_file():
                temporary.unlink(missing_ok=True)

    report = {
        "test": "configurable_multi_source_video_compression",
        "configuration": config,
        "results_by_source": results,
        "production_module_check": production_check,
        "production_module_modified": False,
        "note": "The production module is imported and exercised once on the first configured source; comparison variants are encoded independently from JSON.",
    }
    report_path = REPORTS / "video_compression_comparison.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n=== COMPARISON REPORT ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
