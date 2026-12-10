import os
import tempfile
import unittest

from queue_store import load_conversion_queue, save_conversion_queue


class ConversionQueueStoreTests(unittest.TestCase):
    def test_round_trips_queue_and_resets_interrupted_items_for_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "queue.json")
            save_conversion_queue(
                [
                    {
                        "path": os.path.join(directory, "completed.mkv"),
                        "output_path": os.path.join(directory, "out", "completed.mkv"),
                        "template_name": "Italiano + English",
                        "template": {"audio_languages": "ita,eng"},
                        "state": "Completato",
                        "percent": 100,
                    },
                    {
                        "path": os.path.join(directory, "interrupted.mkv"),
                        "output_path": os.path.join(directory, "out", "interrupted.mkv"),
                        "template_name": "Archivio",
                        "template": {"codec": "H.265"},
                        "state": "In corso",
                        "percent": 47,
                    },
                ],
                path,
            )

            restored = load_conversion_queue(path)

        self.assertEqual(restored[0]["state"], "Completato")
        self.assertEqual(restored[0]["percent"], 100)
        self.assertEqual(
            restored[1]["output_path"],
            os.path.join(directory, "out", "interrupted.mkv"),
        )
        self.assertEqual(restored[0]["template"]["audio_languages"], "ita,eng")
        self.assertEqual(restored[1]["state"], "In attesa")
        self.assertEqual(restored[1]["percent"], 0)
        self.assertEqual(restored[1]["template_name"], "Archivio")

    def test_missing_queue_file_returns_an_empty_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "missing.json")

            self.assertEqual(load_conversion_queue(path), [])

    def test_invalid_queue_data_is_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "queue.json")
            with open(path, "w", encoding="utf-8") as queue_file:
                queue_file.write("{")

            with self.assertRaisesRegex(ValueError, "JSON valido"):
                load_conversion_queue(path)


if __name__ == "__main__":
    unittest.main()
