import os
import tempfile
import unittest

from config import load_templates, save_templates


class TemplateAdvancedOptionsTests(unittest.TestCase):
    def test_round_trips_video_copy_timestamp_fix_and_extra_ffmpeg_options(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "templates.cfg")
            save_templates(
                {
                    "Video copy": {
                        "video_copy": True,
                        "fix_timestamps": False,
                        "extra_ffmpeg_args": '-movflags "+faststart" -metadata comment=100%',
                        "audio_languages": "ita,eng",
                        "include_untagged_audio": True,
                        "rate_control": "bitrate",
                        "video_bitrate": "3.5",
                    },
                    "Timestamp fix": {
                        "video_copy": False,
                        "fix_timestamps": True,
                    }
                },
                path,
            )

            templates = load_templates(path)

        self.assertTrue(templates["Video copy"]["video_copy"])
        self.assertFalse(templates["Video copy"]["fix_timestamps"])
        self.assertEqual(
            templates["Video copy"]["extra_ffmpeg_args"],
            '-movflags "+faststart" -metadata comment=100%',
        )
        self.assertEqual(templates["Video copy"]["audio_languages"], "ita,eng")
        self.assertTrue(templates["Video copy"]["include_untagged_audio"])
        self.assertEqual(templates["Video copy"]["rate_control"], "bitrate")
        self.assertEqual(templates["Video copy"]["video_bitrate"], "3.5")
        self.assertTrue(templates["Timestamp fix"]["fix_timestamps"])


if __name__ == "__main__":
    unittest.main()
