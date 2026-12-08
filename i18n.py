import gettext
import os
import sys


LANGUAGE_NAMES = {
    "it": "Italiano",
    "en": "English",
    "es": "Español",
    "fr": "Français",
    "de": "Deutsch",
}
LANGUAGE_CODES_BY_NAME = {name: code for code, name in LANGUAGE_NAMES.items()}
_translation = gettext.NullTranslations()


def _language_file():
    app_data = os.environ.get("APPDATA", os.path.expanduser("~"))
    settings_directory = os.path.join(app_data, "Convertino_Modulare")
    os.makedirs(settings_directory, exist_ok=True)
    return os.path.join(settings_directory, "language.txt")


def load_language():
    try:
        with open(_language_file(), "r", encoding="utf-8") as language_file:
            language = language_file.read().strip()
    except FileNotFoundError:
        return "it"
    return language if language in LANGUAGE_NAMES else "it"


def save_language(language):
    if language not in LANGUAGE_NAMES:
        raise ValueError(f"Unsupported language: {language}")
    with open(_language_file(), "w", encoding="utf-8") as language_file:
        language_file.write(language)


def get_resource_directory():
    compiled_info = globals().get("__compiled__")
    if compiled_info is not None:
        runtime_directory = getattr(compiled_info, "python_runtime_dir", None)
        if runtime_directory:
            return os.fspath(runtime_directory)

        containing_directory = getattr(compiled_info, "containing_dir", None)
        if containing_directory:
            return os.fspath(containing_directory)

    pyinstaller_directory = getattr(sys, "_MEIPASS", None)
    if pyinstaller_directory:
        return os.fspath(pyinstaller_directory)

    return os.path.dirname(os.path.abspath(__file__))


def _locale_directory():
    return os.path.join(get_resource_directory(), "locale")


def set_language(language):
    global _translation
    if language not in LANGUAGE_NAMES:
        raise ValueError(f"Unsupported language: {language}")

    _translation = gettext.translation(
        "convertino",
        localedir=_locale_directory(),
        languages=[language],
        fallback=True,
    )


def _(message):
    return _translation.gettext(message)


def ngettext(singular, plural, count):
    return _translation.ngettext(singular, plural, count).format(count=count)
