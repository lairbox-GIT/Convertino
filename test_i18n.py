import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import VideoConverterApp
from config import TEMPLATE_PRESETS, build_standard_templates
import i18n


class I18nTests(unittest.TestCase):
    def setUp(self):
        self.app_data = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"APPDATA": self.app_data.name})
        self.environment.start()
        self.original_language = i18n.load_language()

    def tearDown(self):
        i18n.set_language(self.original_language)
        self.environment.stop()
        self.app_data.cleanup()

    def test_language_preference_is_persisted_and_invalid_values_fall_back(self):
        self.assertEqual(i18n.load_language(), "it")

        i18n.save_language("de")
        self.assertEqual(i18n.load_language(), "de")
        with self.assertRaises(ValueError):
            i18n.save_language("xx")

        with open(i18n._language_file(), "w", encoding="utf-8") as language_file:
            language_file.write("xx")
        self.assertEqual(i18n.load_language(), "it")

    def test_locale_directory_resolves_for_source_and_nuitka_bundle(self):
        source_locale = Path(i18n.__file__).resolve().parent / "locale"
        self.assertEqual(Path(i18n._locale_directory()), source_locale)
        self.assertTrue((source_locale.parent / "convertino.ico").is_file())

        bundle_directory = Path(self.app_data.name) / "bundle"
        shutil.copytree(source_locale, bundle_directory / "locale")
        shutil.copy2(source_locale.parent / "convertino.ico", bundle_directory)
        compiled_info = SimpleNamespace(
            python_runtime_dir=str(bundle_directory),
            containing_dir=self.app_data.name,
        )
        with patch.dict(i18n.__dict__, {"__compiled__": compiled_info}):
            self.assertEqual(
                Path(i18n._locale_directory()),
                bundle_directory / "locale",
            )
            self.assertTrue(
                (Path(i18n.get_resource_directory()) / "convertino.ico").is_file()
            )
            i18n.set_language("es")
            self.assertEqual(
                i18n._("Convertitore Video Modulare"),
                "Convertidor de vídeo modular",
            )

        standalone_directory = Path(self.app_data.name) / "standalone"
        shutil.copytree(source_locale, standalone_directory / "locale")
        compiled_info = SimpleNamespace(containing_dir=str(standalone_directory))
        with patch.dict(i18n.__dict__, {"__compiled__": compiled_info}):
            self.assertEqual(
                Path(i18n._locale_directory()),
                standalone_directory / "locale",
            )

    def test_all_supported_catalogs_load_and_format_translations(self):
        expected_titles = {
            "it": "Convertitore Video Modulare",
            "en": "Modular Video Converter",
            "es": "Convertidor de vídeo modular",
            "fr": "Convertisseur vidéo modulaire",
            "de": "Modularer Videokonverter",
        }
        expected_plural = {
            "it": "2 file",
            "en": "2 files",
            "es": "2 archivos",
            "fr": "2 fichiers",
            "de": "2 Dateien",
        }
        expected_queue_button = {
            "it": "Applica a tutta la coda",
            "en": "Apply to the entire queue",
            "es": "Aplicar a toda la cola",
            "fr": "Appliquer à toute la file",
            "de": "Auf ganze Warteschlange",
        }
        expected_calculator_bitrates = {
            "it": "Bitrate video per il calcolo (Mbps o kbit/s, es. 850k):",
            "en": "Video bitrate for calculation (Mbps or kbit/s, e.g. 850k):",
            "es": "Tasa de bits de vídeo para el cálculo (Mbps o kbit/s, p. ej. 850k):",
            "fr": "Débit vidéo pour le calcul (Mbps ou kbit/s, ex. 850k) :",
            "de": "Video-Bitrate für die Berechnung (Mbit/s oder kbit/s, z. B. 850k):",
        }

        for language, expected_title in expected_titles.items():
            with self.subTest(language=language):
                i18n.set_language(language)
                self.assertEqual(i18n._("Convertitore Video Modulare"), expected_title)
                self.assertEqual(
                    i18n._("Bitrate video per il calcolo (Mbps o kbit/s, es. 850k):"),
                    expected_calculator_bitrates[language],
                )
                self.assertEqual(
                    i18n.ngettext("{count} file", "{count} files", 2),
                    expected_plural[language],
                )
                self.assertEqual(
                    i18n._("Applica a tutta la coda"),
                    expected_queue_button[language],
                )
                formatted_estimate = i18n._(
                    "~{size:.0f} MB ({gigabytes:.2f} GB), "
                    "di cui {audio_size:.1f} MB per l'audio"
                ).format(size=10, gigabytes=0.01, audio_size=2)
                self.assertIn("10", formatted_estimate)
                self.assertNotIn("{size", formatted_estimate)

    def test_translated_choice_labels_map_back_to_canonical_values(self):
        i18n.set_language("en")
        standard_names = set(build_standard_templates())
        ui = SimpleNamespace(
            _template_names=lambda: list(TEMPLATE_PRESETS),
            _standard_template_names=lambda: standard_names,
        )
        ui._template_display_name = lambda name: VideoConverterApp._template_display_name(ui, name)
        ui._audio_codec_display_name = (
            lambda codec: VideoConverterApp._audio_codec_display_name(ui, codec)
        )

        canonical_template = "AV1 - Qualità massima"
        translated_template = VideoConverterApp._template_display_name(
            ui, canonical_template
        )
        self.assertNotEqual(translated_template, canonical_template)
        self.assertEqual(
            VideoConverterApp._template_key(ui, translated_template),
            canonical_template,
        )
        self.assertEqual(
            VideoConverterApp._audio_codec_value(ui, i18n._("Nessuno")),
            "Nessuno",
        )
        self.assertEqual(
            VideoConverterApp._audio_codec_value(ui, i18n._("Copia")),
            "Copia",
        )
        self.assertEqual(
            VideoConverterApp._resolution_value(ui, i18n._("Originale")),
            "Originale",
        )

    def test_language_selection_can_be_changed_again_before_restart(self):
        i18n.set_language("it")
        ui = SimpleNamespace(
            selected_language_code="it",
            language_selector=Mock(),
        )
        with patch("app.save_language") as save_language:
            with patch("app.messagebox.showinfo"):
                VideoConverterApp.cambia_lingua(ui, "English")
                VideoConverterApp.cambia_lingua(ui, "Italiano")

        self.assertEqual(ui.selected_language_code, "it")
        self.assertEqual(save_language.call_count, 2)


if __name__ == "__main__":
    unittest.main()
