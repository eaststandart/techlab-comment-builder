#!/usr/bin/env python3
"""Изолированные эксперименты VP9 700k без запуска режима CRF рабочего модуля."""

from __future__ import annotations

import argparse
from array import array
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "video"
SOURCE = DATA / "source" / "VID_20261205_113626.mp4"
HANDBRAKE = DATA / "source" / "730633879-0a99069c-7da2-4819-b9fd-8a6b2edf2b5d.webm"
OUTPUTS = DATA / "results"
REPORTS = DATA / "reports"
FILTER = "bwdif=mode=send_frame:parity=auto:deint=interlaced,scale=720:480:flags=lanczos,setsar=853/720"


def run(args: list[str]) -> str:
    p = subprocess.run(args, check=True, text=True, capture_output=True)
    return (p.stdout + "\n" + p.stderr).strip()


def probe(path: Path) -> dict:
    p = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,sample_aspect_ratio,display_aspect_ratio,avg_frame_rate,sample_rate,channels,color_range",
        "-of", "json", str(path)
    ], check=True, text=True, capture_output=True)
    data = json.loads(p.stdout)
    return {"file": path.name, "size_bytes": path.stat().st_size,
            "size_kib": round(path.stat().st_size / 1024, 2),
            "duration_seconds": float(data.get("format", {}).get("duration", 0)),
            "streams": data.get("streams", [])}


def ssim(reference: Path, candidate: Path) -> str:
    filt = ("[0:v]scale=853:480:flags=lanczos,fps=30000/1001,setsar=1,setpts=PTS-STARTPTS[a];"
            "[1:v]scale=853:480:flags=lanczos,fps=30000/1001,setsar=1,setpts=PTS-STARTPTS[b];[a][b]ssim")
    output = run(["ffmpeg", "-hide_banner", "-i", str(reference), "-i", str(candidate),
                  "-filter_complex", filt, "-an", "-f", "null", "-"])
    return next((line.strip() for line in output.splitlines() if "SSIM" in line), "SSIM unavailable")


def encode_two_pass(output: Path, *, aq_mode: int, row_mt: int, bitrate: int = 700) -> None:
    passlog = OUTPUTS / f".passlog-{output.stem}"
    base = ["ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE), "-map", "0:v:0",
            "-vf", FILTER, "-pix_fmt", "yuv420p", "-r", "30000/1001",
            "-c:v", "libvpx-vp9", "-b:v", f"{bitrate}k", "-deadline", "good",
            "-cpu-used", "0", "-color_range", "tv", "-aq-mode", str(aq_mode),
            "-row-mt", str(row_mt)]
    try:
        run([*base, "-pass", "1", "-passlogfile", str(passlog), "-an", "-f", "null", os.devnull])
        run([*base, "-pass", "2", "-passlogfile", str(passlog), "-map", "0:a:0?",
             "-c:a", "libopus", "-b:a", "96k", "-ac", "1", "-f", "webm", str(output)])
    finally:
        for p in OUTPUTS.glob(passlog.name + "*"):
            p.unlink(missing_ok=True)


def encode_controlled(output: Path, *, tuned: bool) -> None:
    """Одинаковый формат выхода; различается только режим кодирования VP9."""
    passlog = OUTPUTS / f".passlog-{output.stem}"
    common = [
        "ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE), "-map", "0:v:0",
        "-vf", FILTER, "-pix_fmt", "yuv420p", "-r", "30000/1001",
        "-color_range", "tv", "-c:v", "libvpx-vp9", "-b:v", "700k",
        "-deadline", "good",
    ]
    audio = ["-map", "0:a:0?", "-c:a", "libopus", "-b:a", "96k", "-ac", "1"]
    if tuned:
        video = ["-cpu-used", "0", "-aq-mode", "2", "-row-mt", "0"]
        try:
            run([*common, *video, "-pass", "1", "-passlogfile", str(passlog),
                 "-an", "-f", "null", os.devnull])
            run([*common, *video, "-pass", "2", "-passlogfile", str(passlog),
                 *audio, "-f", "webm", str(output)])
        finally:
            for p in OUTPUTS.glob(passlog.name + "*"):
                p.unlink(missing_ok=True)
    else:
        # Не задаём aq-mode и row-mt: остаются значения FFmpeg/libvpx по умолчанию.
        video = ["-cpu-used", "2"]
        run([*common, *video, *audio, "-f", "webm", str(output)])


def encode_module_700k(output: Path) -> None:
    """Точно воспроизводит только 700k-команду из media_compressor_video.py."""
    geo_audio_opts = [
        "-vf", "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "libvorbis",
        "-b:a", "96k",
        "-ac", "1",
        "-strict", "-2",
        "-deadline", "good",
        "-cpu-used", "2",
        "-y",
    ]
    command = [
        "ffmpeg", "-i", str(SOURCE),
        "-c:v", "libvpx-vp9", "-b:v", "700k",
        *geo_audio_opts, str(output),
    ]
    print("[test-compress-video] Запускается только ветка 700k из media_compressor_video.py.")
    print("[test-compress-video] Ветка CRF 25 не вызывается.")
    run(command)


def encode_module_geometry(output: Path, *, tuned: bool) -> None:
    """Сравнивает два VP9 700k профиля на геометрии рабочего модуля."""
    geo = [
        "-vf", "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2",
        "-deadline", "good",
    ]
    video = ["-c:v", "libvpx-vp9", "-b:v", "700k"]
    if not tuned:
        run(["ffmpeg", "-y", "-i", str(SOURCE), *video, *geo, "-cpu-used", "2", str(output)])
        return

    passlog = OUTPUTS / f".passlog-{output.stem}"
    base = ["ffmpeg", "-y", "-i", str(SOURCE), "-an", *video,
            "-vf", geo[1], "-pix_fmt", "yuv420p", "-r", "30",
            "-deadline", "good", "-cpu-used", "0", "-aq-mode", "2", "-row-mt", "0"]
    try:
        run([*base, "-pass", "1", "-passlogfile", str(passlog), "-f", "null", os.devnull])
        run(["ffmpeg", "-y", "-i", str(SOURCE), *video,
             "-vf", geo[1], "-pix_fmt", "yuv420p", "-r", "30",
             "-deadline", "good", "-cpu-used", "0", "-aq-mode", "2", "-row-mt", "0",
             "-pass", "2", "-passlogfile", str(passlog),
             "-c:a", "libvorbis", "-b:a", "96k", "-ac", "1", "-strict", "-2", str(output)])
    finally:
        for p in OUTPUTS.glob(passlog.name + "*"):
            p.unlink(missing_ok=True)



def audio_quality_metrics(reference: Path, candidate: Path) -> dict:
    """Сравнивает декодированный звук с оригиналом по SI-SDR и RMS-ошибке."""
    def decode(path: Path) -> array:
        p = subprocess.run([
            "ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0",
            "-vn", "-ac", "1", "-ar", "48000", "-f", "f32le", "pipe:1"
        ], check=True, capture_output=True)
        samples = array("f")
        samples.frombytes(p.stdout)
        return samples

    ref = decode(reference)
    test = decode(candidate)
    count = min(len(ref), len(test))
    if count == 0:
        raise RuntimeError(f"Не удалось получить аудиосэмплы: {reference.name}, {candidate.name}")
    ref = ref[:count]
    test = test[:count]
    ref_energy = sum(float(x) * float(x) for x in ref)
    err_energy = sum((float(x) - float(y)) ** 2 for x, y in zip(ref, test))
    dot = sum(float(x) * float(y) for x, y in zip(ref, test))
    scale = dot / ref_energy if ref_energy else 0.0
    residual = sum((float(y) - scale * float(x)) ** 2 for x, y in zip(ref, test))
    si_sdr = 10 * math.log10((scale * scale * ref_energy) / residual) if residual > 0 and ref_energy > 0 else None
    rms_error = math.sqrt(err_energy / count)
    return {
        "metric": "SI-SDR (higher is closer to reference; not a perceptual listening test)",
        "si_sdr_db": round(si_sdr, 3) if si_sdr is not None else None,
        "rms_error": round(rms_error, 8),
        "compared_samples": count,
        "sample_rate_hz": 48000,
        "channels_compared": 1,
    }


def audio_packet_size(path: Path) -> int:
    output = run([
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "packet=size", "-of", "csv=p=0", str(path)
    ])
    return sum(int(line) for line in output.splitlines() if line.strip().isdigit())


def encode_audio_codec_comparison(outputs: list[Path]) -> dict:
    """Один и тот же VP9-поток мультиплексируется с Vorbis и Opus."""
    video_only = OUTPUTS / ".vp9_700k_aq2_video_only.webm"
    passlog = OUTPUTS / ".passlog-audio-codec"
    geometry_filter = "scale='if(gte(iw,ih),854,-1)':'if(gte(iw,ih),-1,854)',scale=trunc(iw/2)*2:trunc(ih/2)*2"
    video_base = [
        "ffmpeg", "-y", "-hide_banner", "-i", str(SOURCE), "-map", "0:v:0",
        "-vf", geometry_filter, "-pix_fmt", "yuv420p", "-r", "30",
        "-c:v", "libvpx-vp9", "-b:v", "700k", "-deadline", "good",
        "-cpu-used", "0", "-aq-mode", "2", "-row-mt", "0",
    ]
    try:
        run([*video_base, "-pass", "1", "-passlogfile", str(passlog),
             "-an", "-f", "null", os.devnull])
        run([*video_base, "-pass", "2", "-passlogfile", str(passlog),
             "-an", "-f", "webm", str(video_only)])

        for codec, output in (("libvorbis", outputs[0]), ("libopus", outputs[1])):
            run([
                "ffmpeg", "-y", "-hide_banner", "-i", str(video_only), "-i", str(SOURCE),
                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                "-c:a", codec, "-b:a", "96k", "-ac", "1", "-ar", "48000",
                "-shortest", "-f", "webm", str(output),
            ])
    finally:
        video_only.unlink(missing_ok=True)
        for path in OUTPUTS.glob(passlog.name + "*"):
            path.unlink(missing_ok=True)

    return {
        "shared_video_stream": "Both files contain the exact same VP9 bitstream; video is encoded once and copied during muxing.",
        "audio_packet_bytes": {path.name: audio_packet_size(path) for path in outputs},
        "audio_quality_vs_source": {
            path.name: audio_quality_metrics(SOURCE, path) for path in outputs
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--experiment", choices=("aq", "row-mt", "module-700k", "controlled-700k", "module-geometry-700k", "audio-codec"), required=True)
    args = parser.parse_args()
    for binary in ("ffmpeg", "ffprobe"):
        if not shutil.which(binary):
            raise SystemExit(f"Required executable not found: {binary}")
    for path in (SOURCE, HANDBRAKE):
        if not path.is_file():
            raise SystemExit(f"Required input is missing: {path}")
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)

    if args.experiment == "audio-codec":
        vorbis = OUTPUTS / "vp9_700k_aq2_vorbis_96k_mono.webm"
        opus = OUTPUTS / "vp9_700k_aq2_opus_96k_mono.webm"
        report_path = REPORTS / "audio_codec_vorbis_vs_opus_96k.json"
        outputs = [vorbis, opus]
        for output in outputs:
            output.unlink(missing_ok=True)
        audio_comparison = encode_audio_codec_comparison(outputs)
        fixed_parameters = {
            "video_codec": "libvpx-vp9",
            "video_bitrate": "700k",
            "video_passes": 2,
            "cpu_used": 0,
            "aq_mode": 2,
            "row_mt": 0,
            "geometry": "same scaling expression as media_compressor_video.py; long side 854, even dimensions",
            "fps": "30",
            "pixel_format": "yuv420p",
            "audio_bitrate": "96k",
            "audio_channels": 1,
            "audio_sample_rate": "48000 Hz",
            "only_variable": "audio codec: Vorbis vs Opus",
            "comparison_method": "encode video once; copy identical VP9 stream into both WebM files; encode only the audio track differently",
        }
        name = "vp9_700k_aq2_audio_codec_vorbis_vs_opus"
    elif args.experiment == "module-geometry-700k":
        one_pass = OUTPUTS / "vp9_700k_module_geometry_one_pass.webm"
        tuned = OUTPUTS / "vp9_700k_module_geometry_two_pass_aq2.webm"
        report_path = REPORTS / "video_700k_module_geometry_comparison.json"
        for output in (one_pass, tuned):
            output.unlink(missing_ok=True)
        encode_module_geometry(one_pass, tuned=False)
        encode_module_geometry(tuned, tuned=True)
        outputs = [one_pass, tuned]
        fixed_parameters = {
            "common_output_geometry": "same scaling expression as media_compressor_video.py; long side 854, even dimensions",
            "common_fps": "30",
            "common_pixel_format": "yuv420p",
            "common_audio": "Vorbis 96k mono",
            "common_video": "VP9 700k, deadline good",
            "one_pass": {"passes": 1, "cpu_used": 2, "aq_mode": "default", "row_mt": "default"},
            "two_pass": {"passes": 2, "cpu_used": 0, "aq_mode": 2, "row_mt": 0},
        }
        name = "vp9_700k_module_geometry_one_pass_vs_two_pass_aq2"
    elif args.experiment == "module-700k":
        output = OUTPUTS / "vp9_700k_media_compressor_module.webm"
        report_path = REPORTS / "video_700k_media_compressor_module.json"
        output.unlink(missing_ok=True)
        encode_module_700k(output)
        outputs = [output]
        fixed_parameters = {
            "source_module": "_actions/media_compressor_video.py",
            "branch": "cmd_bit only; cmd_crf is not executed",
            "video_codec": "libvpx-vp9",
            "video_bitrate": "700k",
            "passes": 1,
            "cpu_used": 2,
            "deadline": "good",
            "geometry": "long side <=854; even dimensions",
            "fps": "30",
            "pixel_format": "yuv420p",
            "audio_codec": "libvorbis",
            "audio_bitrate": "96k",
            "audio_channels": 1,
            "aq_mode": "FFmpeg default",
            "row_mt": "FFmpeg default",
        }
        name = "vp9_700k_exact_module_bitrate_branch"
    elif args.experiment == "controlled-700k":
        report_path = REPORTS / "video_700k_controlled_comparison.json"
        one_pass = OUTPUTS / "vp9_700k_controlled_one_pass_module_settings.webm"
        two_pass = OUTPUTS / "vp9_700k_controlled_two_pass_aq2_rowmt0.webm"
        for output in (one_pass, two_pass):
            output.unlink(missing_ok=True)
        encode_controlled(one_pass, tuned=False)
        encode_controlled(two_pass, tuned=True)
        outputs = [one_pass, two_pass]
        fixed_parameters = {
            "common_output": {
                "geometry": "720x480 storage, SAR 853:720",
                "fps": "30000/1001",
                "pixel_format": "yuv420p",
                "color_range": "tv",
                "audio": "Opus 96k mono",
                "video_codec": "libvpx-vp9",
                "target_video_bitrate": "700k",
                "deadline": "good",
            },
            "one_pass_module_encoding": {
                "passes": 1, "cpu_used": 2,
                "aq_mode": "FFmpeg default", "row_mt": "FFmpeg default"
            },
            "two_pass_tuned_encoding": {
                "passes": 2, "cpu_used": 0, "aq_mode": 2, "row_mt": 0
            },
            "only_differences": "encoding pass mode and VP9 encoder options; output format settings are held constant"
        }
        name = "vp9_700k_controlled_one_pass_vs_two_pass"
    else:
        config = json.loads((HERE / "config" / "video_700k.json").read_text(encoding="utf-8"))
        if args.experiment == "aq":
            cases = [(mode, config["row_mt"]) for mode in range(4)]
            report_path = REPORTS / "video_700k_aq.json"
            name = "vp9_700k_two_pass_aq_mode_sweep"
        else:
            cases = [(config["aq_mode"], value) for value in (0, 1)]
            report_path = REPORTS / "video_700k_row_mt.json"
            name = "vp9_700k_two_pass_row_mt_comparison"
        outputs = []
        for first, second in cases:
            tag = f"aq{first}" if args.experiment == "aq" else f"aq{first}_row-mt{second}"
            path = OUTPUTS / f"vp9_700k_{tag}.webm"
            path.unlink(missing_ok=True)
            encode_two_pass(path, aq_mode=first, row_mt=second)
            outputs.append(path)
        fixed_parameters = {
            "video_codec": "libvpx-vp9", "target_video_bitrate": "700k",
            "passes": 2, "cpu_used": 0, "deadline": "good",
            "geometry": "720x480 storage, SAR 853:720", "fps": "30000/1001",
            "color_range": "tv", "audio": "Opus 96k mono",
            "aq_mode": config["aq_mode"] if args.experiment == "row-mt" else "0,1,2,3",
            "row_mt": config["row_mt"] if args.experiment == "aq" else "0,1",
            "only_variable": args.experiment,
        }

    report = {
        "test": name,
        **({"audio_comparison": audio_comparison} if args.experiment == "audio-codec" else {}),
        "source": probe(SOURCE),
        "handbrake_reference": probe(HANDBRAKE),
        "fixed_parameters": fixed_parameters,
        "outputs": [probe(p) for p in outputs],
        "ssim_vs_source": {p.name: ssim(SOURCE, p) for p in [HANDBRAKE, *outputs]},
        "ssim_vs_handbrake": {p.name: ssim(HANDBRAKE, p) for p in outputs},
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
