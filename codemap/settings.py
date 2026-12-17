"""Data of the application itself (outside the edited projects): recent projects and saved versions."""
from __future__ import annotations

import json
import os
import tempfile

RECENT_LIMIT = 12


def home() -> str:
    folder = os.environ.get("MAPA_KODU_HOME") or os.path.join(os.path.expanduser("~"), ".mapa-kodu")
    os.makedirs(folder, exist_ok=True)
    return folder


def _path() -> str:
    return os.path.join(home(), "settings.json")


def load() -> dict:
    try:
        with open(_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data: dict) -> None:
    handle, temp = tempfile.mkstemp(prefix="settings_", dir=home())
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
    os.replace(temp, _path())


def recent() -> list:
    return [path for path in load().get("recent", []) if isinstance(path, str) and os.path.isdir(path)]


def remember(path: str) -> None:
    data = load()
    known = [item for item in data.get("recent", []) if item != path]
    data["recent"] = ([path] + known)[:RECENT_LIMIT]
    save(data)
