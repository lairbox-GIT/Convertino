import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import (
    VideoConverterApp,
    find_supported_video_files,
    get_unique_output_path,
)
from config import TEMPLATE_PRESETS, load_output_directory, save_output_directory


class FindSupportedVideoFilesTests(unittest.TestCase):
    def test_returns_sorted_video_files_and_ignores_other_entries(self):
        with tempfile.TemporaryDirectory() as directory:
            filenames = ("zeta.MKV", "alpha.mp4", "notes.txt")
            for filename in filenames:
                with open(os.path.join(directory, filename), "w", encoding="utf-8"):
                    pass
            os.mkdir(os.path.join(directory, "folder.avi"))

            expected = sorted(
                os.path.join(directory, filename)
                for filename in filenames[:2]
            )
            progress = []
            self.assertEqual(
                find_supported_video_files(
                    directory,
                    lambda processed, total: progress.append((processed, total)),
                ),
                expected,
            )
            self.assertEqual(progress[-1], (4, 4))


class OutputDirectoryTests(unittest.TestCase):
    def test_saves_and_loads_default_output_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            settings_path = os.path.join(directory, "settings", "output_directory.txt")
            save_output_directory(r"C:\conversioni", settings_path)

            self.assertEqual(load_output_directory(settings_path), r"C:\conversioni")

    def test_unique_output_names_avoid_existing_and_reserved_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            existing_path = os.path.join(directory, "movie.mkv")
            with open(existing_path, "w", encoding="utf-8"):
                pass

            reserved_paths = set()
            second_path = get_unique_output_path(
                directory,
                "movie",
                "mkv",
                reserved_paths,
            )
            self.assertEqual(os.path.basename(second_path), "movie (2).mkv")
            reserved_paths.add(os.path.normcase(os.path.abspath(second_path)))

            third_path = get_unique_output_path(
                directory,
                "movie",
                "mkv",
                reserved_paths,
            )
            self.assertEqual(os.path.basename(third_path), "movie (3).mkv")


class QueueTemplateTests(unittest.TestCase):
    def test_assigning_template_applies_to_the_entire_queue(self):
        template_name = next(iter(TEMPLATE_PRESETS))
        app = SimpleNamespace(
            queue_paths=["movie.mkv", "episode.mkv"],
            queue_records={
                "movie.mkv": {
                    "template_name": "Old template",
                    "template": {"codec": "h264"},
                    "output_path": "old-output.mkv",
                },
                "episode.mkv": {
                    "template_name": "Old template",
                    "template": {"codec": "h265"},
                    "output_path": "old-episode.mkv",
                },
            },
            file_status={
                "movie.mkv": {"percent": 100, "state": "Completato"},
                "episode.mkv": {"percent": 35, "state": "In corso"},
            },
            cmb_queue_template=SimpleNamespace(get=lambda: template_name),
            _template_key=lambda value: value,
            _save_conversion_queue=Mock(),
            build_file_status_rows=Mock(),
        )

        VideoConverterApp.assign_template_to_queue(app)

        for path in app.queue_paths:
            self.assertEqual(app.queue_records[path]["template_name"], template_name)
            self.assertEqual(
                app.queue_records[path]["template"],
                TEMPLATE_PRESETS[template_name],
            )
            self.assertIsNone(app.queue_records[path]["output_path"])
        self.assertEqual(
            app.file_status["movie.mkv"],
            {"percent": 0, "state": "In attesa"},
        )
        self.assertEqual(
            app.file_status["episode.mkv"],
            {"percent": 35, "state": "In corso"},
        )
        app._save_conversion_queue.assert_called_once_with()
        app.build_file_status_rows.assert_called_once_with()

    def test_saved_queue_entries_include_template_and_retry_output_path(self):
        entry = {
            "path": "movie.mkv",
            "template_name": "Archive",
            "template": {"codec": "h265"},
            "output_path": "output/movie.mkv",
        }
        app = SimpleNamespace(
            queue_paths=["movie.mkv"],
            queue_records={"movie.mkv": entry},
            file_status={
                "movie.mkv": {
                    "percent": 35,
                    "state": "In corso",
                }
            },
            queue_save_error_shown=False,
        )
        with patch("app.save_conversion_queue") as save:
            VideoConverterApp._save_conversion_queue(app)

        save.assert_called_once_with(
            [
                {
                    "path": "movie.mkv",
                    "template_name": "Archive",
                    "template": {"codec": "h265"},
                    "output_path": "output/movie.mkv",
                    "percent": 35,
                    "state": "In corso",
                }
            ]
        )

    def test_assigning_same_template_keeps_completed_state_and_output_path(self):
        template_name = next(iter(TEMPLATE_PRESETS))
        app = SimpleNamespace(
            queue_paths=["movie.mkv"],
            queue_records={
                "movie.mkv": {
                    "template_name": template_name,
                    "template": dict(TEMPLATE_PRESETS[template_name]),
                    "output_path": "output/movie.mkv",
                }
            },
            file_status={"movie.mkv": {"percent": 100, "state": "Completato"}},
            cmb_queue_template=SimpleNamespace(get=lambda: template_name),
            _template_key=lambda value: value,
            _save_conversion_queue=Mock(),
            build_file_status_rows=Mock(),
        )

        VideoConverterApp.assign_template_to_queue(app)

        self.assertEqual(
            app.file_status["movie.mkv"],
            {"percent": 100, "state": "Completato"},
        )
        self.assertEqual(
            app.queue_records["movie.mkv"]["output_path"],
            "output/movie.mkv",
        )
        app._save_conversion_queue.assert_not_called()
        app.build_file_status_rows.assert_not_called()


if __name__ == "__main__":
    unittest.main()
