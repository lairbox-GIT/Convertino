import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ffmpeg_utils import (
    build_ffmpeg_command,
    extract_first_frame,
    get_audio_stream_indexes,
    parse_audio_languages,
)


def build_command(**overrides):
    options = {
        "input_path": "input.mkv",
        "output_path": "output.mkv",
        "codec_value": "h264",
        "crf": 22,
        "preset": "medium",
        "use_qsv": False,
        "audio_codec": "Copia",
        "audio_bitrate": "160k",
        "include_subtitles": False,
        "hardware_encoder": "software",
    }
    options.update(overrides)
    return build_ffmpeg_command(**options)


class ExtractFirstFrameTests(unittest.TestCase):
    def test_prefers_five_minute_frame_and_falls_back_for_short_video(
        self,
    ):
        with patch("ffmpeg_utils.os.path.getsize", return_value=1), \
                patch("ffmpeg_utils.os.path.exists", return_value=True), \
                patch("ffmpeg_utils.subprocess.run") as run:
            run.side_effect = [
                SimpleNamespace(returncode=1),
                SimpleNamespace(returncode=0),
            ]

            self.assertTrue(extract_first_frame("input.mp4", "preview.png"))
            seek_times = [
                call.args[0][call.args[0].index("-ss") + 1]
                for call in run.call_args_list
            ]
            self.assertEqual(seek_times, ["300", "1"])


class BuildFFmpegCommandTests(unittest.TestCase):
    def test_selected_audio_streams_are_mapped_by_global_stream_index(self):
        command = build_command(audio_stream_indexes=[1, 4])

        mapped_streams = [
            command[index + 1]
            for index, value in enumerate(command[:-1])
            if value == "-map" and command[index + 1].startswith("0:")
        ]
        self.assertEqual(mapped_streams, ["0:v:0", "0:1", "0:4"])

    def test_empty_audio_selection_disables_audio_instead_of_mapping_everything(self):
        command = build_command(audio_stream_indexes=[])

        self.assertIn("-an", command)
        self.assertNotIn("0:a?", command)

    def test_default_preserves_source_frame_rate_and_resolution(self):
        command = build_command()

        self.assertEqual(
            command[command.index("-fps_mode") + 1],
            "passthrough",
        )
        self.assertNotIn("-r", command)
        self.assertNotIn("-vf", command)

    def test_resolution_preset_scales_video(self):
        command = build_command(resolution="720p (HD)")

        self.assertIn("-vf", command)
        self.assertIn("scale=1280:720", command[command.index("-vf") + 1])

    def test_explicit_frame_rate_can_still_be_forced(self):
        command = build_command(force_fps=25)

        self.assertEqual(command[command.index("-fps_mode") + 1], "cfr")
        self.assertEqual(command[command.index("-r") + 1], "25")

    def test_audio_copy_maps_all_tracks_without_reencoding(self):
        command = build_command()

        self.assertIn("0:a?", command)
        self.assertEqual(command[command.index("-c:a") + 1], "copy")

    def test_video_copy_skips_filters_and_encoding_options(self):
        command = build_command(video_copy=True)

        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        self.assertNotIn("-vf", command)
        self.assertNotIn("-r", command)
        self.assertNotIn("-crf", command)

    def test_timestamp_fix_adds_input_pts_and_audio_resampling_filters(self):
        command = build_command(audio_codec="AAC", fix_timestamps=True)

        self.assertLess(command.index("-fflags"), command.index("-i"))
        self.assertEqual(command[command.index("-fflags") + 1], "+genpts")
        self.assertIn("setpts=PTS-STARTPTS", command[command.index("-vf") + 1])
        self.assertEqual(
            command[command.index("-af") + 1],
            "aresample=async=1:first_pts=0",
        )

    def test_timestamp_fix_rejects_audio_and_video_copy_conflicts(self):
        with self.assertRaisesRegex(ValueError, "audio copy"):
            build_command(fix_timestamps=True)
        with self.assertRaisesRegex(ValueError, "Video copy"):
            build_command(video_copy=True, fix_timestamps=True)

    def test_extra_ffmpeg_options_are_split_and_added_before_output(self):
        command = build_command(extra_ffmpeg_args='-movflags "+faststart"')

        option_index = command.index("-movflags")
        self.assertEqual(command[option_index:option_index + 2], ["-movflags", "+faststart"])
        self.assertLess(option_index, command.index("-progress"))
        self.assertEqual(command[-1], "output.mkv")

    def test_unmatched_quote_in_extra_options_is_reported(self):
        with self.assertRaisesRegex(ValueError, "Invalid additional FFmpeg options"):
            build_command(extra_ffmpeg_args='"-movflags')


class AudioLanguageSelectionTests(unittest.TestCase):
    def test_language_aliases_normalize_to_iso_639_2(self):
        self.assertEqual(parse_audio_languages("it, English"), {"ita", "eng"})

    def test_selects_requested_languages_and_untagged_tracks(self):
        ffprobe_result = SimpleNamespace(
            returncode=0,
            stdout=(
                '{"streams": ['
                '{"index": 1, "tags": {"language": "ita"}},'
                '{"index": 2, "tags": {"language": "eng"}},'
                '{"index": 3, "tags": {"language": "jpn"}},'
                '{"index": 4},'
                '{"index": 5, "tags": {"language": "und"}}'
                ']}'
            ),
            stderr="",
        )
        with patch("ffmpeg_utils.shutil.which", return_value="ffprobe"), \
                patch("ffmpeg_utils.subprocess.run", return_value=ffprobe_result):
            indexes = get_audio_stream_indexes("input.mkv", "ita,eng")

        self.assertEqual(indexes, [1, 2, 4, 5])

    def test_unknown_languages_can_be_excluded(self):
        ffprobe_result = SimpleNamespace(
            returncode=0,
            stdout=(
                '{"streams": ['
                '{"index": 1, "tags": {"language": "ita"}},'
                '{"index": 2}'
                ']}'
            ),
            stderr="",
        )
        with patch("ffmpeg_utils.shutil.which", return_value="ffprobe"), \
                patch("ffmpeg_utils.subprocess.run", return_value=ffprobe_result):
            indexes = get_audio_stream_indexes(
                "input.mkv",
                "ita",
                include_untagged=False,
            )

        self.assertEqual(indexes, [1])


if __name__ == "__main__":
    unittest.main()
