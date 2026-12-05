#!/usr/bin/env python3
"""Изолированное сравнение вариантов сжатия на основе media_compressor_video.py."""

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
REPORT = ROOT / "test_ffmpeg_comparison.json"

# Геометрия и аудио из рабочего media_compressor_video.py.
MODULE_FILTER = (
    "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',"
    "scale=trunc(iw/2)*2:trunc(ih/2)*2"
)
MODULE_COMMON = [
    "-vf", MODULE_FILTER,
    "-pix_fmt", "yuv420p",
    "-r", "30",
    "-c:a", "libvorbis",
    "-b:a", "96k",
    "-ac", "1",
    "-strict", "-2",
    "-deadline", "good",
    "-cpu-used", "2",
]
HB_FILTER = (
    "bwdif=mode=send_frame:parity=auto:deint=interlaced,"
    "scale=720:480:flags=lanczos,setsar=853/720"
)
HB_COMMON = [
    "-vf", HB_FILTER,
    "-pix_fmt", "yuv420p",
    "-r", "30000/1001",
    "-deadline", "good",
    "-cpu-used", "2",
    "-c:a", "libopus",
    "-b:a", "96k",
    "-ac", "1",
    "-color_range", "tv",
]

OUTPUTS = {
    "module_crf25": ROOT / "test_module_crf25.webm",
    "module_700k": ROOT / "test_module_700k.webm",
    "hb_profile_crf25": ROOT / "test_hb_profile_crf25.webm",
    "hb_2pass_600k_slower": ROOT / "test_hb_2pass_600k_slower.webm",
    "hb_2pass_700k_slower": ROOT / "test_hb_2pass_700k_slower.webm",
    "hb_2pass_800k_slower": ROOT / "test_hb_2pass_800k_slower.webm",
    "hb_2pass_700k_turbo_first": ROOT / "test_hb_2pass_700k_turbo_first.webm",
}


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
        "format_bit_rate": data.get("format", {}).get("bit_rate"),
        "streams": data.get("streams", []),
    }


def encode_single_pass(output: Path, video_options: list[str], common: list[str]) -> None:
    run([
        "ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE),
        "-map", "0:v:0", "-map", "0:a:0?",
        *video_options, *common,
        str(output),
    ])


def encode_two_pass(
    output: Path,
    bitrate_k: int,
    first_pass_cpu_used: int = 0,
    second_pass_cpu_used: int = 0,
) -> None:
    passlog = ROOT / f"test_passlog_{output.stem}"
    common_video = [
        "-vf", HB_FILTER,
        "-pix_fmt", "yuv420p",
        "-r", "30000/1001",
        "-c:v", "libvpx-vp9",
        "-b:v", f"{bitrate_k}k",
        "-deadline", "good",
        "-color_range", "tv",
    ]
    try:
        # Slower в HandBrake для VP9 соответствует cpu-used=0.
        # Turbo first pass отдельно моделируем cpu-used=4, не предполагая,
        # что HandBrake применяет эту оптимизацию к VP9.
        run([
            "ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE),
            "-map", "0:v:0", *common_video,
            "-cpu-used", str(first_pass_cpu_used),
            "-an", "-pass", "1", "-passlogfile", str(passlog),
            "-f", "null", os.devnull,
        ])
        run([
            "ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE),
            "-map", "0:v:0", "-map", "0:a:0?",
            *common_video,
            "-cpu-used", str(second_pass_cpu_used),
            "-c:a", "libopus", "-b:a", "96k", "-ac", "1",
            "-pass", "2", "-passlogfile", str(passlog),
            "-f", "webm", str(output),
        ])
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
    for path in (SOURCE, HANDBRAKE, OLD_FFMPEG):
        if not path.is_file():
            raise SystemExit(f"Required input is missing: {path}")

    for output in OUTPUTS.values():
        output.unlink(missing_ok=True)

    try:
        # Контрольные варианты: точная логика двух режимов рабочего модуля.
        encode_single_pass(
            OUTPUTS["module_crf25"],
            ["-c:v", "libvpx-vp9", "-crf", "25", "-b:v", "0"],
            MODULE_COMMON,
        )
        encode_single_pass(
            OUTPUTS["module_700k"],
            ["-c:v", "libvpx-vp9", "-b:v", "700k"],
            MODULE_COMMON,
        )

        # Те же CQ-настройки, но с геометрией и аудио HandBrake.
        encode_single_pass(
            OUTPUTS["hb_profile_crf25"],
            ["-c:v", "libvpx-vp9", "-crf", "25", "-b:v", "0"],
            HB_COMMON,
        )

        # Полный slower-проход на трёх битрейтах.
        for bitrate in (600, 700, 800):
            encode_two_pass(
                OUTPUTS[f"hb_2pass_{bitrate}k_slower"],
                bitrate,
                first_pass_cpu_used=0,
                second_pass_cpu_used=0,
            )

        # Отдельная проверка turbo-подобного ускоренного первого прохода.
        encode_two_pass(
            OUTPUTS["hb_2pass_700k_turbo_first"],
            700,
            first_pass_cpu_used=4,
            second_pass_cpu_used=0,
        )

        generated = list(OUTPUTS.values())
        module_winner = min(
            (OUTPUTS["module_crf25"], OUTPUTS["module_700k"]),
            key=lambda path: path.stat().st_size,
        )
        report = {
            "test": "isolated_module_baseline_and_vp9_multipass_bitrate_sweep",
            "source": probe(SOURCE),
            "module_logic": {
                "geometry": "maximum side 854, even dimensions",
                "fps": "30",
                "audio": "Vorbis 96k mono",
                "video_modes": ["VP9 CRF 25 with -b:v 0", "VP9 target bitrate 700k"],
                "deadline": "good",
                "cpu_used": 2,
                "selection": "smaller output of CRF25 and 700k",
            },
            "test_variants": {
                "module_crf25": "Exact CRF mode copied from the working module.",
                "module_700k": "Exact 700k mode copied from the working module.",
                "hb_profile_crf25": "CQ25 with HandBrake storage geometry, SAR, fps and Opus audio.",
                "hb_2pass_600k_slower": "Two-pass VP9 600k, cpu-used=0 in both passes (HandBrake Slower mapping).",
                "hb_2pass_700k_slower": "Two-pass VP9 700k, cpu-used=0 in both passes (HandBrake Slower mapping).",
                "hb_2pass_800k_slower": "Two-pass VP9 800k, cpu-used=0 in both passes (HandBrake Slower mapping).",
                "hb_2pass_700k_turbo_first": "Two-pass VP9 700k, cpu-used=4 on pass 1 and cpu-used=0 on pass 2; turbo-like approximation, not assumed to be HandBrake's VP9 implementation.",
            },
            "handbrake_reference": probe(HANDBRAKE),
            "previous_ffmpeg_reference": probe(OLD_FFMPEG),
            "module_control_winner": probe(module_winner),
            "outputs": [probe(path) for path in generated],
            "ssim_vs_source": {
                path.name: ssim(SOURCE, path)
                for path in [HANDBRAKE, OLD_FFMPEG, *generated]
            },
            "ssim_vs_handbrake": {
                path.name: ssim(HANDBRAKE, path)
                for path in generated
            },
        }
        REPORT.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        for path in ROOT.glob("test_passlog_*"):
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
