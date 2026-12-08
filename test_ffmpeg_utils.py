import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ffmpeg_utils import extract_first_frame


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


if __name__ == "__main__":
    unittest.main()
