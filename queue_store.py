import json
import os
import tempfile
from typing import Any, Dict, List


def _default_queue_file() -> str:
    app_data = os.environ.get("APPDATA", os.path.expanduser("~"))
    return os.path.join(
        app_data,
        "Convertino_Modulare",
        "conversion_queue.json",
    )


QUEUE_FILE = _default_queue_file()
_COMPLETED_STATES = {"Completato", "Completato (software)"}


def load_conversion_queue(path: str = QUEUE_FILE) -> List[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as queue_file:
            entries = json.load(queue_file)
    except FileNotFoundError:
        return []
    except json.JSONDecodeError as error:
        raise ValueError(f"Il file della coda non contiene JSON valido: {path}") from error

    if not isinstance(entries, list):
        raise ValueError(f"Il file della coda non contiene una lista: {path}")

    loaded_entries = []
    seen_paths = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"Elemento non valido nel file della coda: {path}")
        source_path = entry.get("path")
        template_name = entry.get("template_name")
        template = entry.get("template")
        output_path = entry.get("output_path")
        state = entry.get("state")
        percent = entry.get("percent")
        if (
            not isinstance(source_path, str)
            or not source_path
            or not isinstance(template_name, str)
            or not template_name
            or not isinstance(template, dict)
            or (
                output_path is not None
                and (
                    not isinstance(output_path, str)
                    or not output_path
                )
            )
            or not isinstance(state, str)
            or not isinstance(percent, int)
            or isinstance(percent, bool)
            or percent < 0
            or percent > 100
        ):
            raise ValueError(f"Elemento non valido nel file della coda: {path}")

        normalized_path = os.path.abspath(source_path)
        normalized_key = os.path.normcase(normalized_path)
        if normalized_key in seen_paths:
            raise ValueError(f"Percorso duplicato nel file della coda: {source_path}")
        seen_paths.add(normalized_key)

        if state in _COMPLETED_STATES:
            restored_state = state
            restored_percent = 100
        else:
            restored_state = "In attesa"
            restored_percent = 0

        loaded_entries.append(
            {
                "path": normalized_path,
                "template_name": template_name,
                "template": template,
                "output_path": (
                    os.path.abspath(output_path)
                    if output_path is not None
                    else None
                ),
                "state": restored_state,
                "percent": restored_percent,
            }
        )

    return loaded_entries


def save_conversion_queue(
    entries: List[Dict[str, Any]],
    path: str = QUEUE_FILE,
) -> None:
    absolute_path = os.path.abspath(path)
    directory = os.path.dirname(absolute_path)
    os.makedirs(directory, exist_ok=True)

    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".conversion_queue_",
            suffix=".tmp",
            delete=False,
        ) as queue_file:
            temporary_path = queue_file.name
            json.dump(entries, queue_file, ensure_ascii=False, indent=2)
            queue_file.write("\n")
        os.replace(temporary_path, absolute_path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except FileNotFoundError:
                pass
