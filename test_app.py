import os
import tempfile
import unittest

from app import find_supported_video_files, get_unique_output_path
from config import load_output_directory, save_output_directory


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


if __name__ == "__main__":
    unittest.main()
