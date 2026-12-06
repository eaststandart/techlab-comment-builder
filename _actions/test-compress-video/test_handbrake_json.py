#!/usr/bin/env python3
"""FFmpeg experiment based on the HandBrake video_CRF25.json preset.

The production compressor is not imported or modified.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "video"
SOURCE = DATA / "source" / "CRF25" / "handybrake_original.mp4"
PRESET = HERE / "config" / "video_CRF25.json"
OUTPUTS = DATA / "results"
REPORTS = DATA / "reports"


def command(args: list[str]) -> str:
    result = subprocess.run(args, check=True, text=True, capture_output=True)
    return (result.stdout + "\n" + result.stderr).strip()


def probe(path: Path) -> dict:
    raw = command([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,sample_aspect_ratio,display_aspect_ratio,avg_frame_rate,sample_rate,channels,color_range",
        "-of", "json", str(path),
    ])
    data = json.loads(raw)
    return {
        "file": path.name,
        "size_bytes": path.stat().st_size,
        "size_mib": round(path.stat().st_size / (1024 * 1024), 3),
        "duration_seconds": float(data.get("format", {}).get("duration", 0)),
        "streams": data.get("streams", []),
    }


def source_geometry() -> tuple[str, bool]:
    raw = command([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,sample_aspect_ratio,avg_frame_rate",
        "-of", "json", str(SOURCE),
    ])
    stream = json.loads(raw)["streams"][0]
    width, height = int(stream["width"]), int(stream["height"])
    sar = stream.get("sample_aspect_ratio", "1:1")
    sar_fraction = Fraction(sar.replace(":", "/")) if sar not in ("N/A", "0:1") else Fraction(1, 1)
    dar = Fraction(width, height) * sar_fraction
    # Keep HandBrake's configured maximum storage size and preserve source DAR
    # through the output sample aspect ratio (PicturePAR=auto).
    output_sar = dar * Fraction(480, 720)
    rate = stream.get("avg_frame_rate", "0/1")
    source_fps = Fraction(rate) if rate != "0/0" else Fraction(0, 1)
    cap_filter = source_fps > 30
    return f"scale=720:480:flags=lanczos,setsar={output_sar.numerator}/{output_sar.denominator}" + (",fps=30" if cap_filter else ""), cap_filter


def encode_crf25(output: Path, vf: str) -> None:
    command([
        "ffmpeg", "-hide_banner", "-y", "-i", str(SOURCE),
        "-vf", vf,
        "-c:v", "libvpx-vp9", "-crf", "25", "-b:v", "0",
        "-deadline", "good", "-cpu-used", "0",
        "-pix_fmt", "yuv420p", "-color_range", "tv",
        "-fps_mode", "vfr",
        "-c:a", "libopus", "-b:a", "96k", "-ac", "1",
        "-application", "audio", "-f", "webm", str(output),
    ])


def encode_700k(output: Path, vf: str) -> None:
    passlog = OUTPUTS / "handbrake_json_700k_pass"
    common = [
        "-vf", vf, "-c:v", "libvpx-vp9", "-b:v", "700k",
        "-deadline", "good", "-cpu-used", "0",
        "-pix_fmt", "yuv420p", "-color_range", "tv",
    ]
    command([
        "ffmpeg", "-hide_banner", "-y", "-i", str(SOURCE),
        *common, "-pass", "1", "-passlogfile", str(passlog),
        "-an", "-f", "webm", "/dev/null",
    ])
    command([
        "ffmpeg", "-hide_banner", "-y", "-i", str(SOURCE),
        *common, "-pass", "2", "-passlogfile", str(passlog),
        "-fps_mode", "vfr",
        "-c:a", "libopus", "-b:a", "96k", "-ac", "1",
        "-application", "audio", "-f", "webm", str(output),
    ])


def main() -> None:
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise SystemExit(f"Required executable not found: {binary}")
    if not SOURCE.is_file() or not PRESET.is_file():
        raise SystemExit(f"Required source or preset is missing: {SOURCE} / {PRESET}")

    preset = json.loads(PRESET.read_text(encoding="utf-8"))["PresetList"][0]
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    crf_output = OUTPUTS / "handbrake_json_crf25.webm"
    bitrate_output = OUTPUTS / "handbrake_json_700k_2pass.webm"
    for path in (crf_output, bitrate_output):
        path.unlink(missing_ok=True)

    vf, capped = source_geometry()
    encode_crf25(crf_output, vf)
    encode_700k(bitrate_output, vf)

    settings = {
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
        "PictureKeepRatio": preset.get("PictureKeepRatio"),
        "PicturePAR": preset.get("PicturePAR"),
        "PictureUseMaximumSize": preset.get("PictureUseMaximumSize"),
        "PictureAllowUpscaling": preset.get("PictureAllowUpscaling"),
        "VideoColorRange": preset.get("VideoColorRange"),
        "VideoScaler": preset.get("VideoScaler"),
        "AudioEncoder": preset.get("AudioList", [{}])[0].get("AudioEncoder"),
        "AudioBitrate": preset.get("AudioList", [{}])[0].get("AudioBitrate"),
        "AudioMixdown": preset.get("AudioList", [{}])[0].get("AudioMixdown"),
    }
    report = {
        "test": "ffmpeg_reproduction_of_handbrake_json_settings",
        "source": probe(SOURCE),
        "preset_json_settings": settings,
        "ffmpeg_mapping": {
            "video_codec": "libvpx-vp9",
            "quality_mode": "CRF 25 with bitrate target 0",
            "bitrate_mode": "700 kbps, two-pass",
            "preset_mapping": "HandBrake slower approximated with libvpx-vp9 cpu-used 0; not a guaranteed bit-for-bit equivalent",
            "audio_mapping": "libopus 96 kbps mono",
            "picture_filter": vf,
            "frame_rate": "PFR approximation: preserve source rate unless above 30 fps, then cap at 30",
            "color_range": "limited (tv)",
            "multipass_note": "The JSON multipass flags are metadata for the RF25 preset; CRF mode is kept single-pass. Two-pass is applied to the separate 700 kbps comparison.",
        },
        "pfr_cap_applied": capped,
        "outputs": {
            "CRF25_handbrake_json": probe(crf_output),
            "700k_two_pass_handbrake_json": probe(bitrate_output),
        },
        "limitations": [
            "FFmpeg does not import the HandBrake preset JSON directly.",
            "HandBrake's internal VP9 preset mapping and filtering may differ from this FFmpeg approximation.",
            "The 700 kbps two-pass file is a comparison mode, not a literal second output specified by the RF25 preset.",
        ],
        "production_module_modified": False,
    }
    report_path = REPORTS / "handbrake_json_ffmpeg_comparison.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
