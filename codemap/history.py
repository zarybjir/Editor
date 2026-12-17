"""Saved versions: every save keeps the file as it was before and after, so any save can be
shown and taken back. Stored outside the project (folder of the application in the user profile)."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import time

from . import settings

KEEP = 300


def folder(root: str) -> str:
    key = hashlib.sha1(os.path.normcase(os.path.realpath(root)).encode("utf-8")).hexdigest()[:16]
    path = os.path.join(settings.home(), "history", key)
    os.makedirs(path, exist_ok=True)
    return path


def _index(root: str) -> str:
    return os.path.join(folder(root), "index.jsonl")


def entries(root: str) -> list:
    try:
        with open(_index(root), encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
    except (OSError, ValueError):
        return []
    return rows


def record(root: str, path: str, before: str, after: str, label: str = "") -> dict:
    store = folder(root)
    stamp = time.time()
    identifier = f"{int(stamp * 1000):x}"
    while os.path.exists(os.path.join(store, f"{identifier}.before")):
        identifier += "0"
    for suffix, text in (("before", before), ("after", after)):
        with open(os.path.join(store, f"{identifier}.{suffix}"), "w", encoding="utf-8", newline="") as out:
            out.write(text)
    entry = {"id": identifier, "time": stamp, "path": path, "label": label}
    rows = entries(root) + [entry]
    for old in rows[:-KEEP]:
        for suffix in ("before", "after"):
            try:
                os.unlink(os.path.join(store, f"{old['id']}.{suffix}"))
            except OSError:
                pass
    with open(_index(root), "w", encoding="utf-8") as out:
        for row in rows[-KEEP:]:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    return entry


def listing(root: str, path: str = "") -> list:
    rows = [row for row in entries(root) if not path or row.get("path") == path]
    return list(reversed(rows))


def find(root: str, identifier: str):
    return next((row for row in entries(root) if row.get("id") == identifier), None)


def content(root: str, identifier: str, which: str) -> str:
    if which not in ("before", "after") or not identifier.isalnum():
        raise ValueError("unknown version")
    with open(os.path.join(folder(root), f"{identifier}.{which}"), encoding="utf-8", newline="") as handle:
        return handle.read()


def diff_lines(before: str, after: str, context: int = 3) -> list:
    """Rows for display: {"kind": "same" | "add" | "del" | "gap", "old": n, "new": n, "text": ...}."""
    old, new = before.split("\n"), after.split("\n")
    rows = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for group in matcher.get_grouped_opcodes(context):
        if rows:
            rows.append({"kind": "gap", "old": 0, "new": 0, "text": ""})
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for offset in range(i2 - i1):
                    rows.append({"kind": "same", "old": i1 + offset + 1, "new": j1 + offset + 1,
                                 "text": old[i1 + offset]})
                continue
            for index in range(i1, i2):
                rows.append({"kind": "del", "old": index + 1, "new": 0, "text": old[index]})
            for index in range(j1, j2):
                rows.append({"kind": "add", "old": 0, "new": index + 1, "text": new[index]})
    return rows
