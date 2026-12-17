"""A project: the files on disk turned into the nodes and links of the map."""
from __future__ import annotations

import json
import keyword
import math
import os
import posixpath
import re
import subprocess
import threading
from dataclasses import dataclass

from . import braces, checks, gittools, history, pyanalysis, textio
from .languages import LANGUAGE_NAMES, MAX_BYTES, SKIP_DIRS, is_code, language_of
from .model import (CALL, CLASS, FILE, FILE_REF, FOLDER, FUNCTION, IMPORT, INHERIT, PROJECT, ROOT_ID, SECTION,
                    SECTION_MARK, USE, VALUE, FileInfo, Link, symbol_id)

NOTES_FILE = ".mapa-kodu.json"
SECTION_LIMIT = 45       # a file or class with more parts than this is divided into sections
SECTION_SIZE = 30
KIND_PRIORITY = {INHERIT: 0, CALL: 1, USE: 2, IMPORT: 3, FILE_REF: 4}
RESERVED = {"function", "const", "let", "var", "return", "if", "else", "for", "while", "class", "new", "this", "null",
            "true", "false", "import", "export", "default", "switch", "case", "break", "continue", "typeof", "delete"}
DOC_ENTRY = re.compile(r"^\s*[-*]\s+`([^`]+)`(?:\s*\([^)]*\))?\s+[–—-]\s+(.*)$")


class ProjectError(Exception):
    pass


@dataclass
class Entry:
    key: tuple
    info: FileInfo
    text: str
    marks: list          # [(line, title)] of section comments


def analyze_text(path: str, text: str) -> FileInfo:
    lang = language_of(path)
    if lang == "python":
        return pyanalysis.analyze(path, text)
    if lang in braces.SPECS:
        return braces.analyze(path, text, lang)
    return FileInfo(path, lang, text.count("\n") + 1)


def section_marks(text: str) -> list:
    marks = []
    for number, line in enumerate(text.split("\n"), 1):
        if len(line) > 200:
            continue
        found = SECTION_MARK.match(line)
        if found and re.search(r"[^\W\d_]", found.group(1)):
            marks.append((number, found.group(1).strip()[:80]))
    return marks


def short_text(text: str, limit: int = 300) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stop = max(cut.rfind(". "), cut.rfind("; "))
    return (cut[: stop + 1] if stop > limit // 3 else cut.rstrip() + "…")


class Project:
    def __init__(self, root: str):
        root = os.path.realpath(os.path.expanduser(root))
        if not os.path.isdir(root):
            raise ProjectError(f"Složka neexistuje: {root}")
        self.root = root
        self.name = os.path.basename(root.rstrip("/\\")) or root
        self.lock = threading.RLock()
        self.cache = {}
        self.version = 0
        self.incoming = {}       # node id -> set of node ids that use it
        self.node_ids = set()
        self.skipped = 0

    # --- files

    def absolute(self, path: str) -> str:
        """Absolute path of a project file; refuses anything outside the project."""
        if not path or path.startswith(("/", "\\")) or ":" in path.split("/")[0]:
            raise ProjectError("Neplatná cesta k souboru.")
        absolute = os.path.realpath(os.path.join(self.root, *path.split("/")))
        if os.path.commonpath([absolute, self.root]) != self.root:
            raise ProjectError("Soubor je mimo složku projektu.")
        return absolute

    def list_files(self) -> list:
        listed = None
        if gittools.is_repo(self.root):
            try:
                done = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-co", "--exclude-standard",
                                       "-z"], cwd=self.root, capture_output=True, timeout=30)
                if done.returncode == 0:
                    listed = [item for item in done.stdout.decode("utf-8", errors="replace").split("\0") if item]
            except (OSError, subprocess.TimeoutExpired):
                listed = None
        if listed is None:
            listed = []
            for folder, folders, names in os.walk(self.root):
                folders[:] = sorted(name for name in folders if name not in SKIP_DIRS)
                for name in sorted(names):
                    full = os.path.join(folder, name)
                    listed.append(os.path.relpath(full, self.root).replace(os.sep, "/"))
        result, self.skipped = [], 0
        for path in sorted(set(listed)):
            parts = path.split("/")
            if any(part in SKIP_DIRS for part in parts[:-1]) or parts[-1] == NOTES_FILE:
                continue
            if not language_of(path):
                self.skipped += 1
                continue
            result.append(path)
        return result

    def load(self) -> dict:
        """Analyses new and changed files; -> {path: Entry}."""
        entries = {}
        for path in self.list_files():
            absolute = os.path.join(self.root, *path.split("/"))
            try:
                stat = os.stat(absolute)
            except OSError:
                continue
            if stat.st_size > MAX_BYTES or not os.path.isfile(absolute):
                self.skipped += 1
                continue
            key = (stat.st_mtime_ns, stat.st_size)
            cached = self.cache.get(path)
            if cached is not None and cached.key == key:
                entries[path] = cached
                continue
            try:
                text = textio.read(absolute).text
            except (textio.NotText, OSError):
                self.skipped += 1
                continue
            entries[path] = Entry(key, analyze_text(path, text), text, section_marks(text))
        self.cache = entries
        return entries

    # --- descriptions

    def notes(self) -> dict:
        try:
            with open(os.path.join(self.root, NOTES_FILE), encoding="utf-8") as handle:
                data = json.load(handle)
            notes = data.get("popisy", {}) if isinstance(data, dict) else {}
            return {key: value for key, value in notes.items() if isinstance(value, str) and value.strip()}
        except (OSError, ValueError):
            return {}

    def set_note(self, node_id: str, text: str) -> None:
        path = os.path.join(self.root, NOTES_FILE)
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        notes = data.setdefault("popisy", {})
        if text.strip():
            notes[node_id] = text.strip()
        else:
            notes.pop(node_id, None)
        payload = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        textio.write_bytes(path, payload.encode("utf-8"))

    def documented(self, entries: dict) -> dict:
        """Descriptions of files and folders written in CLAUDE.md / README.md as "- `path` – text"."""
        found = {}
        for name in ("README.md", "CLAUDE.md"):
            entry = entries.get(name)
            if entry is None:
                continue
            current = None
            for line in entry.text.split("\n"):
                match = DOC_ENTRY.match(line)
                if match:
                    current = match.group(1).strip().rstrip("/")
                    found[current] = match.group(2).strip()
                elif current and line.startswith((" ", "\t")) and line.strip() and not line.lstrip().startswith(
                        ("- ", "* ")):
                    found[current] += " " + line.strip()
                else:
                    current = None
        return {key: short_text(value) for key, value in found.items()}

    # --- the map

    def ready(self) -> None:
        """The map is built on the first question that needs it."""
        if not self.version:
            self.graph()

    def graph(self) -> dict:
        with self.lock:
            entries = self.load()
            infos = {path: entry.info for path, entry in entries.items()}
            notes = self.notes()
            documented = self.documented(entries)
            nodes, index = [], {}

            def add(node: dict) -> None:
                node["note"] = notes.get(node["id"], "")
                index[node["id"]] = len(nodes)
                nodes.append(node)

            add({"id": ROOT_ID, "parent": None, "kind": PROJECT, "name": self.name, "path": "",
                 "desc": documented.get(".", "")})
            self.add_folders(sorted(entries), documented, add)
            for path in sorted(entries):
                entry = entries[path]
                info = entry.info
                folder = posixpath.dirname(path)
                add({"id": path, "parent": self.folder_ids.get(folder, ROOT_ID), "kind": FILE,
                     "name": posixpath.basename(path), "path": path, "lang": info.lang,
                     "langName": LANGUAGE_NAMES.get(info.lang, info.lang), "code": is_code(info.lang),
                     "start": 1, "end": info.line_count, "desc": documented.get(path, "") or info.doc,
                     "problem": info.problem})
                self.add_symbols(path, entry, add)
            links = pyanalysis.PyResolver(infos).links() + braces.BraceResolver(infos).links()
            links += self.file_links(entries)
            merged = {}
            for link in links:
                if link.source not in index or link.target not in index or link.source == link.target:
                    continue
                item = merged.setdefault((link.source, link.target), {"kind": link.kind, "guess": True, "lines": set()})
                if KIND_PRIORITY[link.kind] < KIND_PRIORITY[item["kind"]]:
                    item["kind"] = link.kind
                item["guess"] = item["guess"] and link.guess
                if link.line:
                    item["lines"].add(link.line)
            self.incoming = {}
            edges = []
            for (source, target), item in merged.items():
                self.incoming.setdefault(target, set()).add(source)
                edges.append([index[source], index[target], item["kind"], 1 if item["guess"] else 0,
                              sorted(item["lines"])[:30]])
            self.node_ids = set(index)
            self.version += 1
            return {"version": self.version, "root": self.root, "name": self.name, "nodes": nodes, "edges": edges,
                    "skipped": self.skipped,
                    "problems": [{"path": path, "message": info.problem} for path, info in infos.items()
                                 if info.problem]}

    def add_folders(self, paths: list, documented: dict, add) -> None:
        """Folders as nodes; a chain of folders with nothing else inside is one node."""
        children, has_files = {"": set()}, set()
        for path in paths:
            folder = posixpath.dirname(path)
            has_files.add(folder)
            while folder:
                parent = posixpath.dirname(folder)
                children.setdefault(parent, set()).add(folder)
                children.setdefault(folder, set())
                folder = parent
        self.folder_ids = {"": ROOT_ID}

        def walk(folder: str, parent_id: str, start: str) -> None:
            inner = sorted(children.get(folder, ()))
            if len(inner) == 1 and folder not in has_files and folder:
                self.folder_ids[folder] = parent_id      # only passes through
                walk(inner[0], parent_id, start)
                return
            node_id = ROOT_ID
            if folder:
                node_id = "dir:" + folder
                name = folder[len(start) + 1:] if start else folder
                add({"id": node_id, "parent": parent_id, "kind": FOLDER, "name": name, "path": folder,
                     "desc": documented.get(folder, "")})
                self.folder_ids[folder] = node_id
            for child in inner:
                walk(child, node_id, folder)

        walk("", ROOT_ID, "")

    def add_symbols(self, path: str, entry: Entry, add) -> None:
        info = entry.info
        by_parent = {}
        for symbol in info.symbols:
            by_parent.setdefault(symbol.parent, []).append(symbol)
        parent_ids = {"": path}
        for symbol in info.symbols:
            parent_ids[symbol.qual] = symbol_id(path, symbol.qual)
        section_of = {}
        for parent, symbols in by_parent.items():
            if len(symbols) <= SECTION_LIMIT:
                continue
            ordered = sorted(symbols, key=lambda item: item.start)
            for number, (title, group) in enumerate(self.sections(ordered, entry.marks), 1):
                section_id = symbol_id(path, (parent + "." if parent else "") + f"§{number}")
                names = ", ".join(item.name for item in group[:4]) + ("…" if len(group) > 4 else "")
                add({"id": section_id, "parent": parent_ids[parent], "kind": SECTION,
                     "name": title or f"Část {number}", "path": path, "lang": info.lang,
                     "start": group[0].start, "end": group[-1].end,
                     "desc": f"Řádky {group[0].start}–{group[-1].end}: {names}"})
                for item in group:
                    section_of[item.qual] = section_id
        for symbol in info.symbols:
            add({"id": symbol_id(path, symbol.qual), "parent": section_of.get(symbol.qual, parent_ids[symbol.parent]),
                 "kind": symbol.kind, "name": symbol.name, "path": path, "lang": info.lang, "start": symbol.start,
                 "end": symbol.end, "desc": symbol.doc, "signature": symbol.signature})

    @staticmethod
    def sections(ordered: list, marks: list) -> list:
        """Groups of neighbouring symbols: by section comments, large groups by size. -> [(title, [symbols])]"""
        inside = lambda line: any(item.start <= line <= item.end for item in ordered)   # noqa: E731
        first, last = ordered[0].start, ordered[-1].end
        usable = [(line, title) for line, title in marks if first < line < last and not inside(line)]
        before = [title for line, title in marks if line < first and line >= first - 3]
        groups = [(before[-1] if before else "", [])]
        position = 0
        for symbol in ordered:
            while position < len(usable) and usable[position][0] < symbol.start:
                groups.append((usable[position][1], []))
                position += 1
            groups[-1][1].append(symbol)
        result = []
        for title, group in groups:
            if not group:
                continue
            if len(group) <= SECTION_LIMIT:
                result.append((title, group))
                continue
            count = math.ceil(len(group) / SECTION_SIZE)
            size = math.ceil(len(group) / count)
            for part in range(count):
                chunk = group[part * size: (part + 1) * size]
                if chunk:
                    label = f"{part + 1}/{count} · {title}" if title else ""
                    result.append((label, chunk))
        return result

    def file_links(self, entries: dict) -> list:
        """A file name written in another file (a path in a string, a link in HTML) is a link to that file."""
        by_name = {}
        for path in entries:
            name = posixpath.basename(path)
            if "." in name and len(name) >= 5 and name not in ("__init__.py",):
                by_name.setdefault(name, []).append(path)
        if not by_name:
            return []
        names = sorted(by_name, key=len, reverse=True)
        pattern = re.compile(r"(?<![\w-])([\w./\\-]*?)(" + "|".join(re.escape(name) for name in names) + r")(?![\w-])")
        links = []
        for path, entry in entries.items():
            if entry.info.lang in ("markdown", "text") or len(entry.text) > 600_000 and not is_code(entry.info.lang):
                continue
            starts = None
            for found in pattern.finditer(entry.text):
                candidates = by_name[found.group(2)]
                prefix = found.group(1).replace("\\", "/")
                written = [part for part in (prefix + found.group(2)).split("/") if part not in ("", ".", "..")]
                target = None
                if len(candidates) == 1:
                    target = candidates[0]
                else:
                    scored = []
                    for candidate in candidates:
                        parts = candidate.split("/")
                        score = 0
                        while score < min(len(parts), len(written)) and parts[-1 - score] == written[-1 - score]:
                            score += 1
                        scored.append((score, candidate))
                    scored.sort(reverse=True)
                    if scored[0][0] > 1 and scored[0][0] > scored[1][0]:
                        target = scored[0][1]
                    else:
                        same_folder = posixpath.join(posixpath.dirname(path), found.group(2))
                        target = same_folder if same_folder in entries else None
                if not target or target == path:
                    continue
                if starts is None:
                    starts = [0] + [item.end() for item in re.finditer("\n", entry.text)]
                line = self.line_of(starts, found.start(2))
                links.append(Link(self.symbol_at(path, entry.info, line), target, FILE_REF, line))
        return links

    @staticmethod
    def line_of(starts: list, position: int) -> int:
        low, high = 0, len(starts)
        while low < high:
            middle = (low + high) // 2
            if starts[middle] <= position:
                low = middle + 1
            else:
                high = middle
        return low

    @staticmethod
    def symbol_at(path: str, info: FileInfo, line: int) -> str:
        """Id of the innermost symbol that contains the line (the file itself when none does)."""
        best = None
        for symbol in info.symbols:
            if symbol.start <= line <= symbol.end:
                if best is None or (symbol.end - symbol.start) <= (best.end - best.start):
                    best = symbol
        return symbol_id(path, best.qual) if best else path

    # --- reading, searching

    def source(self, path: str) -> dict:
        absolute = self.absolute(path)
        try:
            file = textio.read(absolute)
        except textio.NotText:
            raise ProjectError("Soubor není textový, nejde zobrazit.")
        except OSError as error:
            raise ProjectError(f"Soubor se nepodařilo přečíst: {error.strerror or error}")
        return {"path": path, "text": file.text, "digest": file.digest, "lang": language_of(path)}

    def search(self, query: str, limit: int = 200) -> list:
        needle = query.strip().lower()
        if len(needle) < 2:
            return []
        self.ready()
        results = []
        with self.lock:
            entries = dict(self.cache)
        for path in sorted(entries):
            entry = entries[path]
            if needle not in entry.text.lower():
                continue
            in_file = 0
            for number, line in enumerate(entry.text.split("\n"), 1):
                if needle in line.lower():
                    results.append({"path": path, "line": number, "text": line.strip()[:220],
                                    "node": self.symbol_at(path, entry.info, number)})
                    in_file += 1
                    if in_file >= 30 or len(results) >= limit:
                        break
            if len(results) >= limit:
                break
        return results

    # --- saving

    def removed_warnings(self, path: str, new_text: str) -> list:
        """Names that the edit removes although other code still uses them."""
        self.ready()
        entry = self.cache.get(path)
        if entry is None:
            return []
        new_info = analyze_text(path, new_text)
        if new_info.problem:
            return []
        kept = {symbol.qual for symbol in new_info.symbols}
        warnings = []
        for symbol in entry.info.symbols:
            if symbol.kind not in (FUNCTION, CLASS, VALUE) or symbol.qual in kept:
                continue
            own = symbol_id(path, symbol.qual)
            users = sorted(user for user in self.incoming.get(own, ()) if not user.startswith(own))
            if not users:
                continue
            shown = ", ".join(user.split("::")[-1] if "::" in user else user for user in users[:3])
            more = f" a další ({len(users) - 3})" if len(users) > 3 else ""
            warnings.append(checks.problem(
                symbol.start, f"Název „{symbol.name}“ po úpravě v souboru chybí, ale používá ho: {shown}{more}. "
                              "Tato místa by přestala fungovat.", severity="warning"))
        return warnings

    def save(self, path: str, start: int, end: int, text: str, digest: str, force: bool = False,
             label: str = "") -> dict:
        """Replaces lines start..end (inclusive, 1-based) of the file by `text`."""
        with self.lock:
            absolute = self.absolute(path)
            try:
                file = textio.read(absolute)
            except (textio.NotText, OSError) as error:
                raise ProjectError(f"Soubor se nepodařilo přečíst: {error}")
            if file.digest != digest:
                return {"ok": False, "conflict": True,
                        "message": "Soubor se mezitím na disku změnil (jiný program nebo stažené novinky). "
                                   "Je potřeba ho načíst znovu; neuložené úpravy zůstanou v editoru ke zkopírování."}
            lines = file.lines
            if not (1 <= start <= len(lines) + 1 and start - 1 <= end <= len(lines)):
                raise ProjectError("Neplatný rozsah řádků.")
            replacement = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            new_text = "\n".join(lines[: start - 1] + replacement + lines[end:])
            if new_text == file.text:
                return {"ok": True, "unchanged": True, "problems": []}
            problems = checks.check(path, new_text)
            if not problems:
                problems = self.removed_warnings(path, new_text)
            # a warning can be confirmed (force), an error in the syntax never
            if problems and (not force or any(item["severity"] == "error" for item in problems)):
                return {"ok": False, "problems": problems}
            history.record(self.root, path, file.text, new_text, label)
            textio.write(absolute, new_text, file.encoding, file.eol)
            return {"ok": True, "problems": problems, "start": start, "end": start + len(replacement) - 1}

    # --- adding new code

    def create_file(self, folder: str, name: str, description: str = "") -> str:
        """Creates a new text file in a folder of the project and returns its path."""
        name = name.strip()
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name) or name.endswith("."):
            raise ProjectError("Název souboru smí obsahovat jen písmena bez háčků a čárek, číslice, tečku, "
                               "pomlčku a podtržítko.")
        lang = language_of(name)
        if not lang:
            raise ProjectError("Název souboru musí končit známou příponou, například .py, .txt nebo .md.")
        path = f"{folder.strip('/')}/{name}" if folder.strip("/") else name
        with self.lock:
            absolute = self.absolute(path)
            if not os.path.isdir(os.path.dirname(absolute)):
                raise ProjectError("Složka, do které má soubor přijít, neexistuje.")
            if os.path.exists(absolute):
                raise ProjectError(f"Soubor {name} v této složce už je.")
            note = " ".join(description.split())
            if lang == "python":
                text = '"""' + (note or name).replace('"', "'") + '"""\n'
            elif lang in ("javascript", "typescript", "kotlin", "java", "csharp", "go", "rust", "swift"):
                text = f"// {note or name}\n"
            elif lang == "markdown":
                text = f"# {os.path.splitext(name)[0]}\n\n{note}\n" if note else f"# {os.path.splitext(name)[0]}\n"
            elif lang == "text":
                text = f"{note}\n" if note else ""
            else:
                text = ""
            history.record(self.root, path, "", text, "Nový soubor")
            textio.write(absolute, text, "utf-8", "\n")
        return path

    def add_part(self, path: str, kind: str, name: str, description: str = "") -> dict:
        """Appends a prepared function or value to the end of a file. Returns {"ok", "id"} or the problems."""
        lang = language_of(path)
        name = name.strip()
        if kind not in ("function", "value"):
            raise ProjectError("Přidat jde funkci nebo hodnotu.")
        if lang not in ("python", "javascript", "typescript"):
            raise ProjectError("V tomto druhu souboru aplikace přidávat neumí. Kód jde dopsat přes „Celý soubor jako text“.")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ProjectError("Název smí obsahovat jen písmena bez háčků a čárek, číslice a podtržítko "
                               "a nesmí začínat číslicí. Například: spocitej_cenu")
        if keyword.iskeyword(name) or name in RESERVED:
            raise ProjectError(f"Slovo „{name}“ má v jazyce vlastní význam, je potřeba zvolit jiný název.")
        source = self.source(path)
        text = source["text"]
        if re.search(rf"^\s*(?:async\s+)?(?:def|class|function|const|let|var)\s+{name}\b|^{name}\s*[:=]", text, re.M):
            raise ProjectError(f"Část s názvem {name} v tomto souboru už je.")
        note = " ".join(description.split())
        if lang == "python":
            if kind == "function":
                doc = (note or "Nová funkce.").replace('"', "'")
                block = f'def {name}():\n    """{doc}"""\n    return None'
            else:
                block = (f"# {note}\n" if note else "") + f"{name} = 0"
            gap = "\n\n" if kind == "function" else "\n"
        else:
            comment = f"// {note}\n" if note else ""
            block = comment + (f"function {name}() {{\n  return null;\n}}" if kind == "function" else f"const {name} = 0;")
            gap = "\n"
        body = text.rstrip("\n")
        new_text = (body + "\n" + gap if body else "") + block + "\n"
        label = f"Nová {'funkce' if kind == 'function' else 'hodnota'} {name}"
        result = self.save(path, 1, len(text.split("\n")), new_text, source["digest"], False, label)
        if result.get("ok"):
            result["id"] = f"{path}::{name}"
        return result

    def restore(self, identifier: str) -> str:
        """Puts a file back to the state before the given save."""
        with self.lock:
            entry = history.find(self.root, identifier)
            if entry is None:
                raise ProjectError("Uložená verze už neexistuje.")
            absolute = self.absolute(entry["path"])
            wanted = history.content(self.root, identifier, "before")
            try:
                file = textio.read(absolute)
                current, encoding, eol = file.text, file.encoding, file.eol
            except (textio.NotText, OSError):
                current, encoding, eol = "", "utf-8", "\n"
            if current == wanted:
                return entry["path"]
            history.record(self.root, entry["path"], current, wanted, "Návrat ke starší verzi")
            textio.write(absolute, wanted, encoding, eol)
            return entry["path"]
