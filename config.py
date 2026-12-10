import configparser
import os
import shutil
import sys
from dataclasses import dataclass
from typing import Any, Dict, List

from i18n import get_resource_directory


@dataclass(frozen=True)
class CodecProfile:
    value: str
    label: str
    encoder: str
    default_crf: int
    min_crf: int
    max_crf: int
    preset_values: List[str]
    qsv_supported: bool = False


CODECS: List[CodecProfile] = [
    CodecProfile(
        value="av1",
        label="AV1",
        encoder="av1",
        default_crf=28,
        min_crf=18,
        max_crf=35,
        preset_values=["fast", "medium", "slow"],
        qsv_supported=True,
    ),
    CodecProfile(
        value="h264",
        label="H.264",
        encoder="h264",
        default_crf=22,
        min_crf=18,
        max_crf=30,
        preset_values=["fast", "medium", "slow"],
        qsv_supported=True,
    ),
    CodecProfile(
        value="h265",
        label="H.265 / HEVC",
        encoder="hevc",
        default_crf=24,
        min_crf=18,
        max_crf=32,
        preset_values=["fast", "medium", "slow"],
        qsv_supported=True,
    ),
    CodecProfile(
        value="vp9",
        label="VP9",
        encoder="vp9",
        default_crf=30,
        min_crf=20,
        max_crf=40,
        preset_values=["fast", "medium", "slow"],
        qsv_supported=False,
    ),
]

CODEC_BY_VALUE = {codec.value: codec for codec in CODECS}
CODEC_BY_LABEL = {codec.label.lower(): codec for codec in CODECS}
OUTPUT_FORMATS = ["mkv", "mp4", "mov", "webm"]
AUDIO_CODEC_OPTIONS = {
    "AAC": "aac",
    "MP3": "libmp3lame",
    "Opus": "libopus",
    "AC-3": "ac3",
    "FLAC": "flac",
    "Copia": "copy",
    "Nessuno": "none",
}
AUDIO_BITRATES = ["96k", "128k", "160k", "192k", "256k", "320k"]
AUDIO_BITRATE = "160k"
RESOLUTION_PRESETS = {
    "Originale": None,
    "480p (SD)": (854, 480),
    "720p (HD)": (1280, 720),
    "1080p (Full HD)": (1920, 1080),
    "1440p (QHD)": (2560, 1440),
    "2160p (4K UHD)": (3840, 2160),
}

def _get_template_file() -> str:
    if not getattr(sys, "frozen", False) and globals().get("__compiled__") is None:
        return os.path.join(os.path.dirname(__file__), "templates.cfg")

    app_data = os.environ.get("APPDATA", os.path.expanduser("~"))
    template_directory = os.path.join(app_data, "Convertino_Modulare")
    os.makedirs(template_directory, exist_ok=True)
    template_file = os.path.join(template_directory, "templates.cfg")
    bundled_template_file = os.path.join(get_resource_directory(), "templates.cfg")
    if not os.path.exists(template_file) and os.path.isfile(bundled_template_file):
        shutil.copy2(bundled_template_file, template_file)
    return template_file


TEMPLATE_FILE = _get_template_file()


def _get_output_directory_file() -> str:
    app_data = os.environ.get("APPDATA", os.path.expanduser("~"))
    settings_directory = os.path.join(app_data, "Convertino_Modulare")
    os.makedirs(settings_directory, exist_ok=True)
    return os.path.join(settings_directory, "output_directory.txt")


OUTPUT_DIRECTORY_FILE = _get_output_directory_file()


def load_output_directory(path: str = OUTPUT_DIRECTORY_FILE) -> str:
    try:
        with open(path, "r", encoding="utf-8") as settings_file:
            return settings_file.read().strip()
    except FileNotFoundError:
        return ""


def save_output_directory(directory: str, path: str = OUTPUT_DIRECTORY_FILE) -> None:
    settings_directory = os.path.dirname(path)
    if settings_directory:
        os.makedirs(settings_directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as settings_file:
        settings_file.write(directory)


def normalize_codec_value(value: str) -> str:
    cleaned = value.strip().lower()
    if cleaned in CODEC_BY_VALUE:
        return cleaned
    if cleaned in {codec.label.lower() for codec in CODECS}:
        return CODEC_BY_LABEL[cleaned].value
    return "av1"


def build_standard_templates() -> Dict[str, Dict[str, Any]]:
    return {
        "AV1 - Qualità massima": {
            "codec": "AV1",
            "output": "mkv",
            "qsv": True,
            "audio": True,
            "audio_codec": "AAC",
            "audio_bitrate": AUDIO_BITRATE,
            "subtitles": True,
            "crf": 28,
            "preset": "slow",
        },
        "AV1 - Equilibrato": {
            "codec": "AV1",
            "output": "mkv",
            "qsv": True,
            "audio": True,
            "audio_codec": "AAC",
            "audio_bitrate": "192k",
            "subtitles": True,
            "crf": 30,
            "preset": "medium",
        },
        "AV1 - Streaming": {
            "codec": "AV1",
            "output": "mp4",
            "qsv": True,
            "audio": True,
            "audio_codec": "AAC",
            "audio_bitrate": "160k",
            "subtitles": False,
            "crf": 32,
            "preset": "fast",
        },
        "H.264 - Compatibilità": {
            "codec": "H.264",
            "output": "mp4",
            "qsv": True,
            "audio": True,
            "audio_codec": "AAC",
            "audio_bitrate": AUDIO_BITRATE,
            "subtitles": True,
            "crf": 22,
            "preset": "medium",
        },
        "H.264 - Compressione leggera": {
            "codec": "H.264",
            "output": "mp4",
            "qsv": True,
            "audio": True,
            "audio_codec": "AAC",
            "audio_bitrate": "128k",
            "subtitles": False,
            "crf": 25,
            "preset": "fast",
        },
        "H.265 - Archivio": {
            "codec": "H.265",
            "output": "mkv",
            "qsv": True,
            "audio": True,
            "audio_codec": "AAC",
            "audio_bitrate": "160k",
            "subtitles": False,
            "crf": 24,
            "preset": "slow",
        },
        "H.265 - Equilibrato": {
            "codec": "H.265",
            "output": "mkv",
            "qsv": True,
            "audio": True,
            "audio_codec": "AAC",
            "audio_bitrate": "192k",
            "subtitles": True,
            "crf": 27,
            "preset": "slow",
        },
        "VP9 - Streaming": {
            "codec": "VP9",
            "output": "webm",
            "qsv": False,
            "audio": True,
            "audio_codec": "Opus",
            "audio_bitrate": "128k",
            "subtitles": False,
            "crf": 30,
            "preset": "medium",
        },
        "VP9 - Web": {
            "codec": "VP9",
            "output": "webm",
            "qsv": False,
            "audio": True,
            "audio_codec": "Opus",
            "audio_bitrate": "96k",
            "subtitles": False,
            "crf": 32,
            "preset": "fast",
        },
    }


def _normalize_template(template_data: Dict[str, Any]) -> Dict[str, Any]:
    audio_enabled = bool(template_data.get("audio", True))
    codec_value = normalize_codec_value(str(template_data.get("codec", "AV1")))
    legacy_hardware = "qsv" if bool(template_data.get("qsv", True)) else "software"
    hardware_encoder = str(
        template_data.get("hardware_encoder", legacy_hardware)
    ).lower()
    if hardware_encoder not in {"software", "qsv", "nvenc", "amd"}:
        hardware_encoder = legacy_hardware
    if codec_value == "vp9":
        hardware_encoder = "software"
    return {
        "codec": str(template_data.get("codec", "AV1")),
        "output": str(template_data.get("output", "mkv")),
        "qsv": hardware_encoder == "qsv",
        "hardware_encoder": hardware_encoder,
        "audio": audio_enabled,
        "audio_codec": str(template_data.get("audio_codec", "AAC" if audio_enabled else "Nessuno")),
        "audio_bitrate": str(template_data.get("audio_bitrate", AUDIO_BITRATE)),
        "audio_languages": str(template_data.get("audio_languages", "")),
        "include_untagged_audio": bool(
            template_data.get("include_untagged_audio", True)
        ),
        "subtitles": bool(template_data.get("subtitles", True)),
        "resolution": str(template_data.get("resolution", "Originale")),
        "crf": int(template_data.get("crf", 28)),
        "preset": str(template_data.get("preset", "slow")),
        "rate_control": str(template_data.get("rate_control", "quality")),
        "video_bitrate": str(template_data.get("video_bitrate", "5")),
        "ten_bit": bool(template_data.get("ten_bit", False)),
        "video_copy": bool(template_data.get("video_copy", False)),
        "fix_timestamps": bool(template_data.get("fix_timestamps", False)),
        "extra_ffmpeg_args": str(template_data.get("extra_ffmpeg_args", "")),
    }


def load_templates(path: str = TEMPLATE_FILE) -> Dict[str, Dict[str, Any]]:
    default_templates = {
        name: _normalize_template(template)
        for name, template in build_standard_templates().items()
    }
    parser = configparser.ConfigParser(interpolation=None)
    if not os.path.exists(path):
        return default_templates

    parser.read(path, encoding="utf-8")
    result: Dict[str, Dict[str, Any]] = {}
    for section in parser.sections():
        section_data = parser[section]
        result[section] = _normalize_template({
            "codec": section_data.get("codec", "AV1"),
            "output": section_data.get("output", "mkv"),
            "qsv": section_data.getboolean("qsv", True),
            "hardware_encoder": section_data.get("hardware_encoder", ""),
            "audio": section_data.getboolean("audio", True),
            "audio_codec": section_data.get("audio_codec", "AAC"),
            "audio_bitrate": section_data.get("audio_bitrate", AUDIO_BITRATE),
            "audio_languages": section_data.get("audio_languages", ""),
            "include_untagged_audio": section_data.getboolean(
                "include_untagged_audio",
                True,
            ),
            "subtitles": section_data.getboolean("subtitles", True),
            "resolution": section_data.get("resolution", "Originale"),
            "crf": section_data.getint("crf", 28),
            "preset": section_data.get("preset", "slow"),
            "rate_control": section_data.get("rate_control", "quality"),
            "video_bitrate": section_data.get("video_bitrate", "5"),
            "ten_bit": section_data.getboolean("ten_bit", False),
            "video_copy": section_data.getboolean("video_copy", False),
            "fix_timestamps": section_data.getboolean("fix_timestamps", False),
            "extra_ffmpeg_args": section_data.get("extra_ffmpeg_args", ""),
        })

    return {**default_templates, **result} if result else default_templates


def save_templates(templates: Dict[str, Dict[str, Any]], path: str = TEMPLATE_FILE) -> None:
    parser = configparser.ConfigParser(interpolation=None)
    for name, template in sorted(templates.items()):
        normalized = _normalize_template(template)
        parser[name] = {
            "codec": normalized["codec"],
            "output": normalized["output"],
            "qsv": str(normalized["qsv"]).lower(),
            "hardware_encoder": normalized["hardware_encoder"],
            "audio": str(normalized["audio"]).lower(),
            "audio_codec": normalized["audio_codec"],
            "audio_bitrate": normalized["audio_bitrate"],
            "audio_languages": normalized["audio_languages"],
            "include_untagged_audio": str(
                normalized["include_untagged_audio"]
            ).lower(),
            "subtitles": str(normalized["subtitles"]).lower(),
            "resolution": normalized["resolution"],
            "crf": str(normalized["crf"]),
            "preset": normalized["preset"],
            "rate_control": normalized["rate_control"],
            "video_bitrate": normalized["video_bitrate"],
            "ten_bit": str(normalized["ten_bit"]).lower(),
            "video_copy": str(normalized["video_copy"]).lower(),
            "fix_timestamps": str(normalized["fix_timestamps"]).lower(),
            "extra_ffmpeg_args": normalized["extra_ffmpeg_args"],
        }

    directory = os.path.dirname(path)
    if directory and not os.path.exists(directory):
        os.makedirs(directory, exist_ok=True)

    with open(path, "w", encoding="utf-8") as config_file:
        parser.write(config_file)


TEMPLATE_PRESETS = load_templates()
