import math
import os
import re
import shutil
import subprocess
from typing import List, Optional, Set

if __package__:
    from .config import AUDIO_BITRATE, AUDIO_CODEC_OPTIONS, CODEC_BY_VALUE, RESOLUTION_PRESETS
else:
    from config import AUDIO_BITRATE, AUDIO_CODEC_OPTIONS, CODEC_BY_VALUE, RESOLUTION_PRESETS


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def estimate_output_size_mb(
    duration_minutes: float,
    video_bitrate_mbps: float,
    audio_bitrate_kbps: float,
    audio_track_count: int,
) -> float:
    bitrates = (duration_minutes, video_bitrate_mbps, audio_bitrate_kbps)
    if not all(math.isfinite(value) and value > 0 for value in bitrates):
        raise ValueError("Duration and bitrates must be greater than zero.")
    if audio_track_count < 0:
        raise ValueError("Audio track count cannot be negative.")

    video_size_mb = video_bitrate_mbps * duration_minutes * 60 / 8
    audio_size_mb = estimate_audio_size_mb(
        duration_minutes,
        audio_bitrate_kbps,
        audio_track_count,
    )
    return video_size_mb + audio_size_mb


def estimate_audio_size_mb(
    duration_minutes: float,
    audio_bitrate_kbps: float,
    audio_track_count: int,
) -> float:
    if not math.isfinite(duration_minutes) or duration_minutes <= 0:
        raise ValueError("Duration must be greater than zero.")
    if not math.isfinite(audio_bitrate_kbps) or audio_bitrate_kbps <= 0:
        raise ValueError("Audio bitrate must be greater than zero.")
    if audio_track_count < 0:
        raise ValueError("Audio track count cannot be negative.")
    return audio_bitrate_kbps * audio_track_count * duration_minutes * 60 / 8000


def parse_video_bitrate_mbps(value: str) -> float:
    normalized = value.strip().lower().replace(" ", "").replace(",", ".")
    units = {
        "kbits/s": 0.001,
        "kbit/s": 0.001,
        "kbps": 0.001,
        "kb/s": 0.001,
        "kbits": 0.001,
        "kbit": 0.001,
        "k": 0.001,
        "mbits/s": 1.0,
        "mbit/s": 1.0,
        "mbps": 1.0,
        "mb/s": 1.0,
        "mbits": 1.0,
        "mbit": 1.0,
        "m": 1.0,
    }
    multiplier = 1.0
    for unit, unit_multiplier in units.items():
        if normalized.endswith(unit):
            normalized = normalized[:-len(unit)]
            multiplier = unit_multiplier
            break
    if not re.fullmatch(r"(?:\d+(?:\.\d*)?|\.\d+)", normalized):
        raise ValueError(
            "Inserisci il bitrate video in Mbps o kbit/s, ad esempio 5,5 o 850k."
        )

    bitrate = float(normalized) * multiplier
    if not math.isfinite(bitrate) or bitrate <= 0:
        raise ValueError("Il bitrate video deve essere un numero maggiore di zero.")
    return bitrate


def format_video_bitrate_ffmpeg(bitrate_mbps: float) -> str:
    if not math.isfinite(bitrate_mbps) or bitrate_mbps <= 0:
        raise ValueError("Il bitrate video deve essere un numero maggiore di zero.")
    if bitrate_mbps < 1:
        return f"{bitrate_mbps * 1000:g}k"
    return f"{bitrate_mbps:g}M"


def get_media_duration(input_path: str):
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        return None

    command = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nokey=1:noprint_wrappers=1",
        input_path,
    ]
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode != 0:
            return None
        duration = float(result.stdout.strip())
        return duration if duration > 0 else None
    except (OSError, ValueError):
        return None


def get_encoder_name(
    codec_value: str,
    use_qsv: bool,
    hardware_encoder: Optional[str] = None,
) -> str:
    profile = CODEC_BY_VALUE[codec_value]
    selected_hardware = hardware_encoder or ("qsv" if use_qsv else "software")
    hardware_mappings = {
        "qsv": {
            "av1": "av1_qsv",
            "h264": "h264_qsv",
            "h265": "hevc_qsv",
        },
        "nvenc": {
            "av1": "av1_nvenc",
            "h264": "h264_nvenc",
            "h265": "hevc_nvenc",
        },
        "amd": {
            "av1": "av1_amf",
            "h264": "h264_amf",
            "h265": "hevc_amf",
        },
    }
    if selected_hardware == "software":
        software_mapping = {
            "av1": "libsvtav1",
            "h264": "libx264",
            "h265": "libx265",
            "vp9": "libvpx-vp9",
        }
        return software_mapping.get(codec_value, profile.encoder)

    if selected_hardware not in hardware_mappings:
        raise ValueError(f"Unsupported hardware encoder: {selected_hardware}")
    if selected_hardware == "qsv" and not profile.qsv_supported:
        raise ValueError(f"QSV does not support codec: {codec_value}")
    encoder = hardware_mappings[selected_hardware].get(codec_value)
    if encoder is None:
        raise ValueError(f"{selected_hardware.upper()} does not support codec: {codec_value}")
    return encoder


def get_encoder_display_name(codec_value: str, hardware_encoder: str) -> str:
    if hardware_encoder == "qsv":
        return "Intel QuickSync"
    if hardware_encoder == "nvenc":
        return "NVIDIA NVENC"
    if hardware_encoder == "amd":
        return "AMD AMF"
    if hardware_encoder != "software":
        raise ValueError(f"Unsupported hardware encoder: {hardware_encoder}")

    return {
        "av1": "SVT-AV1",
        "h264": "x264",
        "h265": "x265",
        "vp9": "VP9 (libvpx)",
    }[codec_value]


def get_supported_pixel_formats(encoder: str) -> Set[str]:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise ValueError("FFmpeg non trovato nel PATH del sistema.")

    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-h", f"encoder={encoder}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    match = re.search(r"Supported pixel formats:\s*(.+)", result.stdout)
    if match is None:
        raise ValueError(
            f"Impossibile verificare i formati pixel supportati da {encoder}."
        )
    return set(match.group(1).split())


def get_ten_bit_pixel_format(hardware_encoder: str) -> str:
    return "yuv420p10le" if hardware_encoder == "software" else "p010le"


def validate_ten_bit_support(codec_value: str, hardware_encoder: str) -> str:
    encoder = get_encoder_name(
        codec_value,
        hardware_encoder == "qsv",
        hardware_encoder,
    )
    pixel_format = get_ten_bit_pixel_format(hardware_encoder)
    if pixel_format not in get_supported_pixel_formats(encoder):
        raise ValueError(
            f"{encoder} non supporta l'output 10-bit "
            f"({pixel_format}) in questa build di FFmpeg."
        )
    return pixel_format


def normalize_preset(preset: str) -> str:
    normalized = preset.strip().lower()
    aliases = {
        "veryfast": "fast",
        "faster": "fast",
        "fast": "fast",
        "medium": "medium",
        "slow": "slow",
        "slower": "slow",
    }
    try:
        return aliases[normalized]
    except KeyError as error:
        raise ValueError(f"Unsupported video preset: {preset}") from error


def _preset_options(
    hardware_encoder: str,
    codec_value: str,
    preset: str,
) -> List[str]:
    preset = normalize_preset(preset)
    if hardware_encoder == "nvenc":
        preset_mapping = {
            "fast": "p2",
            "medium": "p4",
            "slow": "p6",
        }
        return ["-preset", preset_mapping.get(preset, "p4")]
    if hardware_encoder == "amd":
        quality_mapping = {
            "fast": "speed",
            "medium": "balanced",
            "slow": "quality",
        }
        return ["-quality", quality_mapping.get(preset, "balanced")]
    if hardware_encoder == "software" and codec_value == "av1":
        svt_av1_presets = {"fast": "10", "medium": "7", "slow": "4"}
        return ["-preset", svt_av1_presets[preset]]
    if hardware_encoder == "software" and codec_value == "vp9":
        cpu_used_values = {"fast": "5", "medium": "2", "slow": "0"}
        return ["-deadline", "good", "-cpu-used", cpu_used_values[preset]]
    return ["-preset", preset]


def extract_first_frame(input_path: str, output_path: str, width: int = 320) -> bool:
    for seek_time in (300, 1, 0):
        command = [
            "ffmpeg",
            "-y",
            "-ss",
            str(seek_time),
            "-i",
            input_path,
            "-frames:v",
            "1",
            "-vf",
            f"scale={width}:-1:force_original_aspect_ratio=decrease",
            "-q:v",
            "2",
            output_path,
        ]

        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 0:
            return True

    return False


def build_ffmpeg_command(
    input_path: str,
    output_path: str,
    codec_value: str,
    crf: int,
    preset: str,
    use_qsv: bool,
    audio_codec: str,
    audio_bitrate: str,
    include_subtitles: bool,
    force_fps: int = 25,
    resolution: str = "Originale",
    rate_control: str = "quality",
    video_bitrate: str = "5M",
    hardware_encoder: Optional[str] = None,
    ten_bit: bool = False,
) -> List[str]:
    if rate_control not in {"quality", "bitrate"}:
        raise ValueError(f"Unsupported video rate control mode: {rate_control}")

    profile = CODEC_BY_VALUE[codec_value]
    selected_hardware = hardware_encoder or ("qsv" if use_qsv else "software")
    if selected_hardware not in {"software", "qsv", "nvenc", "amd"}:
        raise ValueError(f"Unsupported hardware encoder: {selected_hardware}")
    use_qsv = selected_hardware == "qsv"
    encoder = get_encoder_name(codec_value, use_qsv, selected_hardware)
    command = ["ffmpeg", "-y"]

    if use_qsv and profile.qsv_supported and os.name == "nt":
        command += ["-init_hw_device", "qsv=hw"]

    command += ["-i", input_path]
    command += ["-map", "0:v:0"]

    audio_encoder = AUDIO_CODEC_OPTIONS[audio_codec]
    if audio_encoder != "none":
        command += ["-map", "0:a?"]
    else:
        command += ["-an"]

    if include_subtitles:
        command += ["-map", "0:s?"]

    dimensions = RESOLUTION_PRESETS.get(resolution)
    if dimensions is not None:
        width, height = dimensions
        scale_filter = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            "scale=trunc(iw/2)*2:trunc(ih/2)*2"
        )
    else:
        scale_filter = "scale=trunc(iw/2)*2:trunc(ih/2)*2"

    if use_qsv and profile.qsv_supported:
        command += [
            "-vf",
            scale_filter,
            "-fps_mode",
            "cfr",
            "-r",
            str(force_fps),
        ]
    else:
        command += [
            "-vf",
            scale_filter,
            "-r",
            str(force_fps),
        ]

    command += ["-c:v", encoder]
    if ten_bit:
        command += ["-pix_fmt", get_ten_bit_pixel_format(selected_hardware)]

    preset_options = _preset_options(selected_hardware, codec_value, preset)
    if rate_control == "bitrate":
        if selected_hardware == "nvenc":
            command += ["-rc", "vbr"]
        elif selected_hardware == "amd":
            command += ["-rc", "vbr_peak"]
        command += ["-b:v", video_bitrate] + preset_options
    elif selected_hardware == "qsv":
        command += ["-global_quality", str(crf)] + preset_options
    elif selected_hardware == "nvenc":
        command += ["-rc", "vbr", "-cq", str(crf), "-b:v", "0"] + preset_options
    elif selected_hardware == "amd":
        command += ["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
        if codec_value in {"av1", "h264"}:
            command += ["-qp_b", str(crf)]
        command += preset_options
    elif codec_value in {"av1", "h264", "h265", "vp9"}:
        if codec_value == "vp9":
            command += ["-b:v", "0"] + preset_options + ["-crf", str(crf)]
        else:
            command += preset_options + ["-crf", str(crf)]

    if audio_encoder == "copy":
        command += ["-c:a", "copy"]
    elif audio_encoder != "none":
        command += ["-c:a", audio_encoder]
        if audio_encoder != "flac":
            command += ["-b:a", audio_bitrate]

    if include_subtitles:
        subtitle_codec = "copy" if output_path.lower().endswith(".mkv") else "srt"
        command += ["-c:s", subtitle_codec]

    command += ["-progress", "pipe:2", "-nostats", output_path]
    return command


def run_ffmpeg(command: List[str]):
    return subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
