#!/usr/bin/env python3
"""Сравнение трёх режимов рабочего видеокомпрессора на исходнике из CRF25."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "video"
SOURCE = DATA / "source" / "CRF25" / "handybrake_original.mp4"
BASELINES = {
    "700k_existing": DATA / "source" / "CRF25" / "700k.webm",
    "CRF25_existing": DATA / "source" / "CRF25" / "CRF25.webm",
}
HANDBRAKE_PRESET = HERE / "config" / "video_CRF25.json"
OUTPUTS = DATA / "results"
REPORTS = DATA / "reports"


def run(args: list[str]) -> str:
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return (result.stdout + "\n" + result.stderr).strip()


def probe(path: Path) -> dict:
    result = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,sample_aspect_ratio,display_aspect_ratio,avg_frame_rate,sample_rate,channels,color_range",
        "-of", "json", str(path)
    ], check=True, text=True, capture_output=True)
    data = json.loads(result.stdout)
    return {
        "file": path.name,
        "size_bytes": path.stat().st_size,
        "size_mib": round(path.stat().st_size / (1024 * 1024), 3),
        "duration_seconds": float(data.get("format", {}).get("duration", 0)),
        "streams": data.get("streams", []),
    }


def ssim(reference: Path, candidate: Path) -> str:
    filt = (
        "[0:v]scale=853:480:flags=lanczos,fps=30000/1001,setsar=1,setpts=PTS-STARTPTS[a];"
        "[1:v]scale=853:480:flags=lanczos,fps=30000/1001,setsar=1,setpts=PTS-STARTPTS[b];[a][b]ssim"
    )
    output = run([
        "ffmpeg", "-hide_banner", "-i", str(reference), "-i", str(candidate),
        "-filter_complex", filt, "-an", "-f", "null", "-"
    ])
    return next((line.strip() for line in output.splitlines() if "SSIM" in line), "SSIM unavailable")


def encode_crf25(output: Path) -> None:
    geo_audio_opts = [
        "-vf", "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2",
        "-deadline", "good", "-cpu-used", "2", "-y",
    ]
    run([
        "ffmpeg", "-i", str(SOURCE), "-c:v", "libvpx-vp9",
        "-crf", "25", "-b:v", "0", *geo_audio_opts, str(output)
    ])


def encode_700k(output: Path) -> None:
    geo_audio_opts = [
        "-vf", "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2",
        "-deadline", "good", "-cpu-used", "2", "-y",
    ]
    run([
        "ffmpeg", "-i", str(SOURCE), "-c:v", "libvpx-vp9",
        "-b:v", "700k", *geo_audio_opts, str(output)
    ])


def encode_700k_aq2(output: Path) -> None:
    passlog = OUTPUTS / ".passlog-crf25-source-aq2"
    video_opts = [
        "-vf", "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-pix_fmt", "yuv420p", "-r", "30",
    ]
    encoder_opts = [
        "-c:v", "libvpx-vp9", "-b:v", "700k", "-deadline", "good",
        "-cpu-used", "0", "-aq-mode", "2", "-row-mt", "0",
    ]
    try:
        run([
            "ffmpeg", "-i", str(SOURCE), *encoder_opts, *video_opts,
            "-pass", "1", "-passlogfile", str(passlog),
            "-an", "-f", "null", "-y", os.devnull
        ])
        run([
            "ffmpeg", "-i", str(SOURCE), *encoder_opts, *video_opts,
            "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2",
            "-pass", "2", "-passlogfile", str(passlog), "-y", str(output)
        ])
    finally:
        for path in OUTPUTS.glob(passlog.name + "*"):
            path.unlink(missing_ok=True)


def main() -> None:
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise SystemExit(f"Required executable not found: {binary}")
    required = [SOURCE, HANDBRAKE_PRESET, *BASELINES.values()]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise SystemExit("Required input is missing: " + ", ".join(missing))

    OUTPUTS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    generated = {
        "CRF25_test": OUTPUTS / "crf25_source_test_crf25.webm",
        "700k_test": OUTPUTS / "crf25_source_test_700k.webm",
        "700k_AQ2_test": OUTPUTS / "crf25_source_test_700k_aq2.webm",
    }
    for path in generated.values():
        path.unlink(missing_ok=True)

    encode_crf25(generated["CRF25_test"])
    encode_700k(generated["700k_test"])
    encode_700k_aq2(generated["700k_AQ2_test"])

    preset = json.loads(HANDBRAKE_PRESET.read_text(encoding="utf-8"))["PresetList"][0]
    preset_summary = {
        "VideoEncoder": preset.get("VideoEncoder"),
        "VideoQualityType": preset.get("VideoQualityType"),
        "VideoQualitySlider": preset.get("VideoQualitySlider"),
        "VideoAvgBitrate": preset.get("VideoAvgBitrate"),
        "VideoMultiPass": preset.get("VideoMultiPass"),
        "VideoTurboMultiPass": preset.get("VideoTurboMultiPass"),
        "VideoPreset": preset.get("VideoPreset"),
        "VideoFramerate": preset.get("VideoFramerate"),
        "VideoFramerateMode": preset.get("VideoFramerateMode"),
        "PictureWidth": preset.get("PictureWidth"),
        "PictureHeight": preset.get("PictureHeight"),
        "AudioEncoder": preset.get("AudioList", [{}])[0].get("AudioEncoder"),
        "AudioBitrate": preset.get("AudioList", [{}])[0].get("AudioBitrate"),
        "AudioMixdown": preset.get("AudioList", [{}])[0].get("AudioMixdown"),
    }

    all_candidates = {**BASELINES, **generated}
    report = {
        "test": "same_source_three_module_modes_vs_existing_outputs",
        "source": probe(SOURCE),
        "handbrake_preset_settings": preset_summary,
        "baseline_outputs": {name: probe(path) for name, path in BASELINES.items()},
        "new_outputs": {name: probe(path) for name, path in generated.items()},
        "ssim_vs_original": {
            name: ssim(SOURCE, path) for name, path in all_candidates.items()
        },
        "encoding_modes": {
            "CRF25_test": "Exact cmd_crf branch from media_compressor_video.py",
            "700k_test": "Exact cmd_bit branch from media_compressor_video.py",
            "700k_AQ2_test": "Exact two-pass AQ2 branch from media_compressor_video.py",
        },
        "note": "The HandBrake JSON is recorded as preset metadata; the three new encodes reproduce the three FFmpeg modes in the working module. The production module is not imported or modified.",
    }
    report_path = REPORTS / "crf25_source_three_modes_comparison.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
