"""What the editor says about an edit and checks before it is written: the values of a part with their roles,
the sentence that describes a change, the other places with the same text, whether the program still loads,
the tests of the project, the search by what a hit is, and a prepared request for an assistant.

This module joins the facts read from the code (pyfacts, changes, pyexplain), the runs of the project's own
Python (runner) and the map of the project (project). Everything it returns goes to the page as JSON.
"""
from __future__ import annotations

import ast
import hashlib
import os
import re
import threading
import time

from . import changes, checks, history, pyexplain, pyfacts, runner, textio
from .languages import is_code, language_of
from .model import CLASS, CODE, FUNCTION, SEP, VALUE, ProjectError as AssistError

SOUGHT = ("key", "lookup")           # roles of a text that other code finds by its exact wording
LINE_PREFIX = re.compile(r"^ř\. \d+: ")
NUMBER_QUERY = re.compile(r"-?\d+(?:[.,]\d+)?")
HIT_LIMITS = {"values": 300, "code": 150, "docs": 80, "tests": 80}
TWIN_LIMIT = 12                      # changed texts whose other places are listed for one edit
BRIEF_LINES = 160
RELATED_DEPTH = 3
KIND_NAMES = {FUNCTION: "funkce", CLASS: "třída", VALUE: "hodnota", CODE: "kód souboru", "file": "soubor"}


def quoted(value: str, limit: int = 60) -> str:
    value = " ".join(str(value).split())
    return "„%s“" % (value if len(value) <= limit else value[: limit - 1] + "…")


def places_text(count: int) -> str:
    return "%d místě" % count if count == 1 else "%d místech" % count


def literal_source(raw: str, value: str):
    """The notation of `value` in the style of the literal `raw`, or None when the literal cannot be
    rewritten mechanically (a text with holes, bytes, a text in triple quotes)."""
    prefix = raw[: len(raw) - len(raw.lstrip("rRuUbBfF"))]
    body = raw[len(prefix):]
    if any(letter in prefix for letter in "fFbB") or len(body) < 2 or body[0] not in "\"'":
        return None
    quote = body[0]
    if body.startswith(quote * 3):
        return None
    escaped = value.replace("\\", "\\\\").replace(quote, "\\" + quote)
    escaped = escaped.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    source = quote + escaped + quote
    try:
        if ast.literal_eval(source) != value:
            return None
    except (ValueError, SyntaxError):
        return None
    return source


def same_number(left: str, right: str) -> bool:
    try:
        return float(left.replace("_", "").replace(",", ".")) == float(right.replace("_", "").replace(",", "."))
    except ValueError:
        return False


class Assist:
    def __init__(self, project):
        self.project = project
        self.lock = threading.RLock()
        self.files_key = None
        self.texts = {}            # path -> text of every Python file
        self.signatures = {}
        self.literals = {}         # path -> literals
        self.literal_keys = {}
        self.index = pyfacts.TextIndex({})
        self.unused = {}           # (path, line) -> why a change of the number set there has no effect
        self.baseline = None       # result of the load check of the files as they are on disk
        self.baseline_key = None
        self.baseline_lock = threading.Lock()
        self.load_results = {}
        self.run = None            # the last run of tests
        self.run_meta = {}
        self.saves = 0
        self.tests_found = None
        self.last_receipt = ""

    # --- facts about the whole project, rebuilt only for the files that changed

    def facts(self) -> "Assist":
        project = self.project
        project.ready()
        with project.lock:
            entries = dict(project.cache)
        with self.lock:
            key = tuple(sorted((path, entry.key) for path, entry in entries.items() if entry.info.lang == "python"))
            if key == self.files_key:
                return self
            self.texts = {path: entries[path].text for path, _ in key}
            self.signatures = pyfacts.signatures(self.texts)
            token = hashlib.sha1(repr(sorted(self.signatures.items())).encode("utf-8")).hexdigest()
            literals, keys = {}, {}
            for path, file_key in key:
                keys[path] = (file_key, token)
                if self.literal_keys.get(path) == keys[path]:
                    literals[path] = self.literals[path]
                else:
                    literals[path] = pyfacts.literals(self.texts[path], self.signatures)
            self.literals, self.literal_keys = literals, keys
            self.index = pyfacts.TextIndex(literals)
            try:
                self.unused = {(item["path"], item["line"]): item["text"]
                               for item in pyexplain.unused_defaults(self.texts)}
            except Exception:      # noqa: BLE001 - a note that cannot be made is left out
                self.unused = {}
            self.files_key = key
            self.tests_found = None
            return self

    def entry(self, path: str):
        return self.project.cache.get(path)

    def node_at(self, path: str, line: int) -> dict:
        """The innermost part of the map that holds a line: its id, name, and whether it opens as code."""
        entry = self.entry(path)
        if entry is None:
            return {"node": path, "part": "", "leaf": False}
        best = None
        for symbol in entry.info.symbols:
            if symbol.start <= line <= symbol.end and (best is None or symbol.end - symbol.start <= best.end - best.start):
                best = symbol
        if best is None:
            return {"node": path, "part": "", "leaf": not entry.info.symbols}
        return {"node": path + SEP + best.qual, "part": best.name, "leaf": best.kind in (FUNCTION, VALUE, CODE)}

    def line_text(self, path: str, line: int, limit: int = 160) -> str:
        entry = self.entry(path)
        if entry is None:
            return ""
        lines = entry.text.split("\n")
        return lines[line - 1].strip()[:limit] if 0 < line <= len(lines) else ""

    def compose(self, path: str, start: int, end: int, text: str):
        """-> (file on disk, the whole new text, the last line of the replaced part in the new text)"""
        project = self.project
        absolute = project.absolute(path)
        try:
            file = textio.read(absolute)
        except (textio.NotText, OSError) as error:
            raise AssistError("Soubor se nepodařilo přečíst: %s" % error)
        lines = file.lines
        if not (1 <= start <= len(lines) + 1 and start - 1 <= end <= len(lines)):
            raise AssistError("Neplatný rozsah řádků.")
        replacement = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        return file, "\n".join(lines[: start - 1] + replacement + lines[end:]), start + len(replacement) - 1

    # --- values of a part

    def values(self, path: str, start: int, end: int, text=None) -> dict:
        if language_of(path) != "python":
            return {"ok": True, "literals": [], "containers": []}
        if text is None:
            full, last = self.project.source(path)["text"], end
        else:
            _, full, last = self.compose(path, start, end, text)
        facts = self.facts()
        found = pyfacts.literals(full, facts.signatures)
        if not found and any(item["severity"] == "error" for item in checks.check(path, full)):
            return {"ok": False, "literals": [], "containers": []}
        own = {}
        for item in found:
            if item["kind"] == "text" and not item["doc"]:
                counts = own.setdefault(item["value"], [0, 0])
                counts[0] += 1
                counts[1] += item["role"] in SOUGHT
        out = []
        for item in found:
            if not start <= item["line"] <= last or item.get("nested"):
                continue
            data = {key: item[key] for key in ("line", "col", "kind", "pieces", "template", "doc", "role", "name",
                                               "group", "comment")}
            if item["kind"] == "text" and not item["doc"]:
                elsewhere = [place for place in facts.index.places(item["value"])
                             if place["path"] != path and not place["test"]]
                counts = own[item["value"]]
                data["same"] = len(elsewhere) + counts[0] - 1
                # a key pairs with every other place of the same text; another text only with the keys
                data["sought"] = data["same"] if item["role"] in SOUGHT else (
                    sum(place["role"] in SOUGHT for place in elsewhere) + counts[1])
                data["internal"] = pyfacts.looks_internal(item["value"])
            if item["kind"] == "number" and text is None and (path, item["line"]) in facts.unused:
                data["note"] = facts.unused[(path, item["line"])]
            out.append(data)
        containers = [item for item in pyfacts.containers(full) if item["line"] <= last and item["end_line"] >= start]
        return {"ok": True, "literals": out, "containers": containers}

    def add_item(self, path: str, start: int, end: int, text: str, line: int, value: str, key=None) -> dict:
        """Adds an item to a list or a dict of the edited text; -> the new text of the edited part."""
        if language_of(path) != "python":
            raise AssistError("Položky umí aplikace přidávat jen v Pythonu.")
        _, full, last = self.compose(path, start, end, text)
        try:
            changed = pyfacts.add_item(full, line, value, key)
        except ValueError as error:
            raise AssistError(str(error))
        before, after = full.split("\n"), changed.split("\n")
        first = 0
        while first < min(len(before), len(after)) and before[first] == after[first]:
            first += 1
        grown = len(after) - len(before)
        return {"text": "\n".join(after[start - 1: last + grown]), "line": first + 1}

    # --- what an edit is

    def twins(self, path: str, change: dict) -> list:
        """For every changed text the other places where the old text is written."""
        facts = self.facts()
        out, seen, skipped = [], set(), 0
        for value in change.get("values") or []:
            if value.get("kind") != "text" or value.get("doc") or value.get("old") == value.get("new"):
                continue
            old, new = value["old"], value["new"]
            if not old or (old, new) in seen:
                continue
            seen.add((old, new))
            if len(out) >= TWIN_LIMIT:
                skipped += 1
                continue
            edited = [item.get("line") for item in change["values"]
                      if item.get("kind") == "text" and item.get("old") == old]
            places, own = [], None
            for place in facts.index.places(old):
                if place["path"] == path and place["line"] in edited:
                    edited.remove(place["line"])
                    own = own or place
                    continue
                source = self.literal_at(place)
                place.update(self.node_at(place["path"], place["line"]))
                place["code"] = self.line_text(place["path"], place["line"])
                # texts in tests are left as they are: a test that expects the old text then says so
                place["replaceable"] = bool(not place["test"] and source
                                            and literal_source(source["raw"], new) is not None
                                            and source["pieces"] == 1 and not source.get("nested"))
                place["context"] = self.context(place["path"], place["line"])
                places.append(place)
            source = self.literal_at(own) if own else None
            comment = (source or {}).get("comment") or value.get("comment") or ""
            for place in places:
                place["linked"] = self.linked(own, comment, place)
            places.sort(key=lambda place: (place["test"], not place["linked"], place["path"], place["line"],
                                           place["col"]))
            out.append({"old": old, "new": new, "line": value.get("line") or 1, "places": places,
                        "role": own["role"] if own else ""})
        if skipped:
            out.append({"old": "", "new": "", "line": 1, "places": [], "role": "", "skipped": skipped})
        return out

    def context(self, path: str, line: int, around: int = 2) -> list:
        """The lines around a place, so that it can be judged without leaving an unsaved edit."""
        lines = self.texts.get(path, "").split("\n")
        if lines and not lines[-1]:
            lines.pop()            # the end of the last line, not a line
        first, last = max(1, line - around), min(len(lines), line + around)
        return [{"line": number, "text": lines[number - 1][:200]} for number in range(first, last + 1)]

    @staticmethod
    def linked(own, comment: str, place: dict) -> str:
        """Why a place with the same text belongs to the edited one, "" when nothing in the code says so.
        Only what is written in the code counts: a lookup, the same named input, the same collection, or
        a collection that the note at the edited value names."""
        if place["test"]:
            return ""
        if place["role"] in SOUGHT:
            return "kód tento text hledá"
        if own is None:
            return ""
        group = place.get("group") or ""
        if own["role"] in ("arg", "named", "default") and place["role"] in ("arg", "named", "default") \
                and own.get("name") and own["name"] == place.get("name"):
            return "stejný vstup „%s“" % own["name"]
        if group and group.isidentifier() and own.get("group") == group and own["role"] == place["role"] == "item":
            return "stejný seznam %s" % group
        if group and group.isidentifier() and re.search(r"\b%s\b" % re.escape(group), comment):
            return "%s je jmenovaný v poznámce u upravovaného vstupu" % group
        return ""

    def literal_at(self, place: dict):
        for item in self.literals.get(place["path"], ()):
            if item["line"] == place["line"] and item["col"] == place["col"] and item["kind"] == "text":
                return item
        return None

    def twin_warnings(self, twins: list, picked: set) -> list:
        """A text that other code finds by its wording is being changed in one place only."""
        warnings = []
        for twin in twins:
            rest = [place for place in twin["places"]
                    if not place["test"] and (place["path"], place["line"], place["col"]) not in picked]
            sought = [place for place in rest if place["role"] in SOUGHT]
            linked = [place for place in rest if place.get("linked")]
            where = ", ".join("%s ř. %d" % (place["path"], place["line"]) for place in (sought or rest)[:3])
            more = " a další" if len(sought or rest) > 3 else ""
            if len(linked) > len(sought):
                listed = ", ".join("%s ř. %d – %s" % (place["path"], place["line"], place["linked"])
                                   for place in linked[:4])
                warnings.append(checks.problem(
                    twin["line"], "Text %s je s tímto místem svázaný ještě na %s (%s%s). Po změně jen tady si "
                                  "přestanou odpovídat." % (quoted(twin["old"]), places_text(len(linked)), listed,
                                                            " a další" if len(linked) > 4 else ""),
                    severity="warning"))
            elif sought:
                warnings.append(checks.problem(
                    twin["line"], "Text %s kód hledá nebo podle něj páruje ještě na %s (%s%s). Po změně jen tady "
                                  "ho tam nenajde." % (quoted(twin["old"]), places_text(len(sought)), where, more),
                    severity="warning"))
            elif twin["role"] in SOUGHT and rest:
                warnings.append(checks.problem(
                    twin["line"], "Text %s je tady klíč nebo hledaný text a stejný text je ještě na %s (%s%s). "
                                  "Po změně jen tady si místa přestanou odpovídat."
                    % (quoted(twin["old"]), places_text(len(rest)), where, more), severity="warning"))
        return warnings

    def describe(self, path: str, old: str, new: str) -> dict:
        try:
            return changes.describe(path, old, new)
        except Exception:      # noqa: BLE001 - the description must never stop a save
            return {"kind": "other", "sentence": "Změna v souboru %s." % path, "values": [], "items": [],
                    "lines": [], "code_lines": []}

    def traps(self, path: str, old: str, new: str) -> list:
        if language_of(path) != "python":
            return []
        facts = self.facts()
        found = []
        try:
            found += changes.traps(path, old, new, facts.signatures, facts.texts)
        except Exception:      # noqa: BLE001 - a hint that fails is left out, the save goes on
            pass
        try:
            written = checks.edit_warnings(old, new)
        except Exception:      # noqa: BLE001
            written = []
        commas = {item["line"] for item in written if "dvě čísla" in item["message"]}
        found = [item for item in found if not ("dvě čísla" in item["message"] and item["line"] in commas)]
        out = []
        for item in sorted(found + written, key=lambda item: item["line"]):
            # the page prints the line itself; the sentence does not repeat it
            out.append(dict(item, message=LINE_PREFIX.sub("", item["message"])))
        return out

    def inside(self, path: str, old: str, new: str, change: dict) -> str:
        """For new lines of code: the sentence about the block they were written into, "" when there is none.
        A new line takes the indentation of the line above it, so it may belong to a condition by accident."""
        lines = change.get("code_lines") or []
        if change.get("kind") != "structure" or not lines or new.count("\n") <= old.count("\n"):
            return ""
        try:
            where = pyexplain.explain(new, lines[0], None, path).get("where") or []
        except Exception:      # noqa: BLE001 - a note that cannot be made is left out
            return ""
        blocks = [item for item in where if not item["text"].startswith(("funkce ", "třída "))]
        if not blocks or blocks[-1]["line"] in (change.get("lines") or []):
            return ""
        block = blocks[-1]
        span = "Řádek %d je odsazený" % lines[0] if len(lines) == 1 else "Řádky %d–%d jsou odsazené" % (lines[0], lines[-1])
        return "%s pod ř. %d (%s), %s tedy jen s ním. Kam řádek patří, určuje počet mezer na jeho začátku." % (
            span, block["line"], block["text"], "provede se" if len(lines) == 1 else "provedou se")

    def assess(self, path: str, start: int, end: int, text: str) -> dict:
        file, new_text, _ = self.compose(path, start, end, text)
        errors = [item for item in checks.check(path, new_text) if item["severity"] == "error"]
        if errors:
            return {"problems": errors[:3], "change": None, "twins": [], "traps": []}
        change = self.describe(path, file.text, new_text)
        python = language_of(path) == "python"
        twins = self.twins(path, change) if python else []
        traps = self.project.removed_warnings(path, new_text) + self.traps(path, file.text, new_text)
        if python:
            change["inside"] = self.inside(path, file.text, new_text, change)
        return {"problems": [], "change": change, "twins": twins, "traps": traps}

    def explain(self, path: str, line: int, start=None, end=None, text=None) -> dict:
        if language_of(path) != "python":
            return {}
        if text is None:
            full = self.project.source(path)["text"]
        else:
            _, full, _ = self.compose(path, int(start), int(end), text)
        facts = self.facts()
        sources = dict(facts.texts)
        sources[path] = full
        try:
            data = pyexplain.explain(full, line, sources, path)
        except Exception:      # noqa: BLE001 - the general explanation of the line stays on the page
            return {}
        for name in data.get("names") or []:
            target = name.get("target")
            if target and target.get("path") in facts.texts:
                target.update(self.node_at(target["path"], target.get("line") or 1))
            elif target:
                name["target"] = None
        call = data.get("call")
        if call and call.get("target"):
            target = call["target"]
            if target.get("path") in facts.texts:
                target.update(self.node_at(target["path"], target.get("line") or 1))
            else:
                call["target"] = None
        return data

    # --- does the program still load

    def load_enabled(self) -> bool:
        return self.project.options().get("nacteni", True) is not False

    def disk_key(self) -> tuple:
        root = self.project.root
        out = []
        for path in sorted(self.texts):
            try:
                stat = os.stat(os.path.join(root, *path.split("/")))
                out.append((path, stat.st_mtime_ns, stat.st_size))
            except OSError:
                out.append((path, 0, 0))
        return tuple(out)

    def load_baseline(self) -> dict:
        self.facts()
        with self.baseline_lock:
            key = self.disk_key()
            if self.baseline is None or self.baseline_key != key:
                self.baseline = runner.load_check(self.project.root)
                self.baseline_key = key
            return self.baseline

    def warm(self) -> None:
        """Prepares the facts and the first load check in the background, so that the first save does not wait."""
        def work():
            try:
                self.facts()
                if self.texts and self.load_enabled():
                    self.load_baseline()
            except Exception:      # noqa: BLE001 - only a preparation
                pass
        threading.Thread(target=work, name="mapa-kodu-warm", daemon=True).start()

    def load_gate(self, changed: dict):
        """-> (result of the load check with the proposed texts, failures the change causes). The result
        carries "unverified": the changed files about which the check says nothing."""
        python = {path: text for path, text in changed.items() if language_of(path) == "python"}
        if not python or not self.load_enabled():
            return None, []
        baseline = self.load_baseline()
        key = hashlib.sha1(repr((self.baseline_key, sorted(python.items()))).encode("utf-8")).hexdigest()
        result = self.load_results.get(key)
        if result is None:
            result = runner.load_check(self.project.root, python)
            try:
                result["unverified"] = runner.unverified(baseline, result)
            except Exception:      # noqa: BLE001 - without the list every changed file counts as not covered
                result["unverified"] = sorted(python)
            self.load_results = {key: result}
        return result, runner.new_failures(baseline, result)

    @staticmethod
    def load_public(result):
        if result is None:
            return None
        failures = [{"module": item.get("module", ""), "path": item.get("path", ""), "line": item.get("line", 0),
                     "text": item.get("text") or item.get("message", "")} for item in result.get("failures", [])]
        return {"status": result.get("status", "skipped"), "modules": result.get("modules", 0),
                "total": result.get("total", 0), "seconds": result.get("seconds", 0), "failures": failures,
                "reason": result.get("reason", ""), "summary": result.get("summary", ""),
                "missing": list(result.get("missing") or []), "unverified": list(result.get("unverified") or [])}

    # --- saving

    def replace_texts(self, path: str, text: str, targets: list) -> str:
        """Rewrites the text literals at [(line, col, old, new)] of one file; all of them or an error."""
        found = {(item["line"], item["col"]): item for item in pyfacts.literals(text, self.signatures)
                 if item["kind"] == "text"}
        starts = [0]
        for line in text.split("\n"):
            starts.append(starts[-1] + len(line) + 1)
        edits = []
        for line, col, old, new in targets:
            item = found.get((line, col))
            source = literal_source(item["raw"], new) if item and item["value"] == old and item["pieces"] == 1 else None
            if source is None:
                raise AssistError("Text %s v souboru %s na řádku %d aplikace sama přepsat neumí (soubor se změnil, "
                                  "nebo jde o složený zápis)." % (quoted(old), path, line))
            edits.append((starts[item["line"] - 1] + item["col"], starts[item["end_line"] - 1] + item["end_col"], source))
        for begin, finish, source in sorted(edits, reverse=True):
            text = text[:begin] + source + text[finish:]
        if any(item["severity"] == "error" for item in checks.check(path, text)):
            raise AssistError("Po přepsání textu by soubor %s nebyl zapsaný správně; nic se neuložilo." % path)
        return text

    def other_places(self, path: str, new_text: str, twins: list, picked: set, end: int, grown: int):
        """Applies the change of a text to the picked other places.
        -> (new text of the edited file, {other path: (file on disk, new text)}, [(path, line)])"""
        by_file, done = {}, []
        wanted = set(picked)
        for twin in twins:
            for place in twin["places"]:
                key = (place["path"], place["line"], place["col"])
                if key not in wanted:
                    continue
                wanted.discard(key)
                by_file.setdefault(place["path"], []).append((place["line"], place["col"], twin["old"], twin["new"]))
                done.append((place["path"], place["line"]))
        if wanted:
            raise AssistError("Některé z označených míst už v kódu není. Stačí uložit znovu.")
        others = {}
        for other, targets in by_file.items():
            if other == path:
                # the places of the index are those on disk; lines below the edited part have moved
                moved = [(line + grown if line > end else line, col, old, new) for line, col, old, new in targets]
                new_text = self.replace_texts(path, new_text, moved)
                continue
            try:
                file = textio.read(self.project.absolute(other))
            except (textio.NotText, OSError) as error:
                raise AssistError("Soubor %s se nepodařilo přečíst: %s" % (other, error))
            others[other] = (file, self.replace_texts(other, file.text, targets))
        return new_text, others, done

    def save(self, path: str, start: int, end: int, text: str, digest: str, force: bool = False, label: str = "",
             also=()) -> dict:
        """Replaces lines start..end (inclusive, 1-based) of a file by `text`, after everything that can be
        checked has been checked. An error of the notation is never saved; a warning needs `force`."""
        project = self.project
        file, new_text, last = self.compose(path, start, end, text)
        if file.digest != digest:
            return {"ok": False, "conflict": True,
                    "message": "Soubor se mezitím na disku změnil (jiný program nebo stažené novinky). "
                               "Je potřeba ho načíst znovu; neuložené úpravy zůstanou v editoru ke zkopírování."}
        if new_text == file.text:
            return {"ok": True, "unchanged": True, "problems": []}
        problems = checks.check(path, new_text)
        if any(item["severity"] == "error" for item in problems):
            return {"ok": False, "problems": problems}
        python = language_of(path) == "python"
        change = self.describe(path, file.text, new_text)
        twins = self.twins(path, change) if python else []
        picked = set()
        for place in also or ():
            try:
                picked.add((str(place["path"]), int(place["line"]), int(place["col"])))
            except (KeyError, TypeError, ValueError):
                raise AssistError("Neplatný seznam dalších míst.")
        warnings = list(problems) + project.removed_warnings(path, new_text) + self.traps(path, file.text, new_text)
        warnings += self.twin_warnings(twins, picked)
        grown = len(new_text.split("\n")) - len(file.text.split("\n"))
        new_text, others, done = self.other_places(path, new_text, twins, picked, end, grown)
        changed = {path: new_text}
        changed.update({other: item[1] for other, item in others.items()})
        load, caused = self.load_gate(changed)
        first_line = (change.get("lines") or [start])[0] if isinstance(change.get("lines"), list) else start
        for failure in caused:
            where = failure.get("path") or failure.get("module") or ""
            line = failure.get("line") or 0
            warnings.append(checks.problem(
                line if where == path and line else first_line,
                "Program by se s touto změnou nenačetl: %s%s" % (
                    failure.get("text") or failure.get("message") or "chyba při načtení",
                    " (%s ř. %d)" % (where, line) if where and line else ""), severity="warning"))
        if warnings and not force:
            return {"ok": False, "problems": warnings, "twins": [twin for twin in twins if twin["places"]]}
        sentence = change.get("sentence") or ""
        with project.lock:
            for other, (other_file, _) in others.items():
                if textio.read(project.absolute(other)).digest != other_file.digest:
                    raise AssistError("Soubor %s se mezitím změnil; nic se neuložilo." % other)
            if textio.read(project.absolute(path)).digest != digest:
                raise AssistError("Soubor se mezitím změnil; nic se neuložilo.")
            entry = history.record(project.root, path, file.text, new_text,
                                   (("%s: " % label if label else "") + sentence)[:300])
            textio.write(project.absolute(path), new_text, file.encoding, file.eol)
            for other, (other_file, other_text) in others.items():
                history.record(project.root, other, other_file.text, other_text,
                               ("Zároveň se změnou v %s: %s" % (path, sentence))[:300])
                textio.write(project.absolute(other), other_text, other_file.encoding, other_file.eol)
        self.saves += 1
        if load is not None:
            with self.baseline_lock:
                self.baseline, self.baseline_key = load, None
        remaining = []
        for twin in twins:
            rest = [place for place in twin["places"] if (place["path"], place["line"], place["col"]) not in picked]
            remaining.append(dict(twin, places=rest))
        self.last_receipt = sentence
        return {"ok": True, "problems": warnings, "start": start, "end": last, "change": change, "twins": remaining,
                "load": self.load_public(load), "history": entry["id"],
                "also": ", ".join("%s ř. %d" % item for item in done), "runs": is_code(language_of(path))}

    def adopt_baseline(self) -> None:
        """After a save and the reload of the map: the load check of the saved texts is the new baseline."""
        with self.baseline_lock:
            if self.baseline is not None and self.baseline_key is None:
                self.facts()
                self.baseline_key = self.disk_key()

    # --- tests

    def tests_info(self) -> dict:
        self.facts()
        if self.tests_found is None:
            with self.project.lock:
                paths = sorted(self.project.cache)
            found = runner.detect_tests(self.project.root, paths)
            self.tests_found = {"runner": found.get("runner", ""), "reason": found.get("reason", ""),
                                "count": found.get("count_files", 0)}
        return dict(self.tests_found)

    def related_tests(self, node_id: str) -> list:
        """Files of tests that use the part directly or through at most RELATED_DEPTH other parts."""
        project = self.project
        project.ready()
        path = node_id.split(SEP)[0]
        if node_id.startswith("dir:") or node_id == "/" or path not in project.cache:
            return []
        if pyfacts.is_test_path(path):
            return [path]
        inner = (node_id + ".", node_id + SEP)
        level = {item for item in project.node_ids if item == node_id or item.startswith(inner)}
        seen, found = set(level), set()
        for _ in range(RELATED_DEPTH):
            following = set()
            for item in level:
                for user in project.incoming.get(item, ()):
                    if user in seen:
                        continue
                    seen.add(user)
                    user_path = user.split(SEP)[0]
                    if pyfacts.is_test_path(user_path):
                        found.add(user_path)
                    else:
                        following.add(user)
            level = following
        return sorted(found)

    def tests_related(self, node_id: str) -> dict:
        info = self.tests_info()
        return {"count": len(self.related_tests(node_id)) if info["runner"] else 0}

    def tests_start(self, scope: str, node_id: str = "") -> dict:
        info = self.tests_info()
        if not info["runner"]:
            raise AssistError(info["reason"] or "V projektu nejsou testy.")
        select = None
        if scope == "part":
            select = self.related_tests(node_id)
            if not select:
                raise AssistError("K této části aplikace žádné testy nenašla.")
        with self.lock:
            if self.run is not None and self.run.state()["state"] == "running":
                raise AssistError("Testy už běží.")
            self.run = runner.TestRun(self.project.root, info["runner"], select)
            self.run_meta = {"scope": "part" if select else "all", "started": time.time(), "saves": self.saves,
                             "files": len(select or [])}
            self.run.start()
        return self.tests_state()

    def tests_cancel(self) -> dict:
        if self.run is not None:
            self.run.cancel()
        return self.tests_state()

    def tests_state(self) -> dict:
        info = self.tests_info()
        run = self.run
        if run is None:
            return {"state": "idle", "info": info}
        state = run.state()
        groups = []
        for group in state.get("groups") or runner.group_failures(state.get("failures") or []):
            place = group.get("place")
            if place and place.get("path") in self.project.cache:
                place = dict(place, **self.node_at(place["path"], place.get("line") or 1))
            groups.append({"kind": group.get("kind", ""), "text": group.get("text", ""), "place": place,
                           "tests": [str(name) for name in group.get("tests", [])]})
        meta = self.run_meta
        return {"state": state["state"], "seconds": state.get("seconds", 0), "summary": state.get("summary", ""),
                "passed": state.get("passed", 0), "failed": state.get("failed", 0), "total": state.get("total", 0),
                "message": state.get("message", ""), "groups": groups, "scope": meta.get("scope", "all"),
                "files": meta.get("files", 0), "finished": meta.get("started", 0) + state.get("seconds", 0),
                "stale": self.saves != meta.get("saves"), "info": info}

    # --- search

    def search(self, query: str) -> dict:
        needle = " ".join(query.split())
        number = bool(NUMBER_QUERY.fullmatch(needle.replace(" ", "")))
        if len(needle) < 2 and not number:
            return {"groups": []}
        if number:
            needle = needle.replace(" ", "")
        low = needle.lower()
        variants = {low, low.replace(",", "."), low.replace(".", ",")} if number else {low}
        facts = self.facts()
        project = self.project
        with project.lock:
            entries = dict(project.cache)
        values, taken = [], set()
        for path in sorted(facts.literals):
            if pyfacts.is_test_path(path):
                continue
            for item in facts.literals[path]:
                if item["doc"] or item["kind"] == "flag" or item.get("nested"):
                    continue
                if item["kind"] == "number":
                    if not number or not same_number(item["value"], needle):
                        continue
                    rank = 0
                else:
                    text = item["value"].lower()
                    # the text as typed first, then the same letters in another case, then longer texts
                    if text == low:
                        rank = 0 if item["value"] == needle else 1
                    elif text.startswith(low):
                        rank = 2 if item["value"].startswith(needle) else 3
                    elif any(variant in text for variant in variants):
                        rank = 4
                    else:
                        continue
                taken.add((path, item["line"]))
                values.append((rank, path, item["line"], {
                    "path": path, "line": item["line"], "node": self.node_at(path, item["line"])["node"],
                    "value": item["value"][:200], "kind": item["kind"], "role": item["role"], "name": item["name"],
                    "comment": item["comment"][:120]}))
        values.sort(key=lambda hit: hit[:3])
        lines = {"code": [], "docs": [], "tests": []}
        for path in sorted(entries):
            entry = entries[path]
            lowered = entry.text.lower()
            if not any(variant in lowered for variant in variants):
                continue
            lang = entry.info.lang
            key = "docs" if not is_code(lang) else "tests" if pyfacts.is_test_path(path) else "code"
            for number_of_line, line in enumerate(entry.text.split("\n"), 1):
                if (key == "code" and (path, number_of_line) in taken) or len(line) > 2000:
                    continue
                if any(variant in line.lower() for variant in variants):
                    lines[key].append({"path": path, "line": number_of_line, "text": line.strip()[:220],
                                       "node": self.node_at(path, number_of_line)["node"]})
        groups = [{"key": "values", "total": len(values), "hits": [hit[3] for hit in values[:HIT_LIMITS["values"]]]}]
        for key in ("code", "docs", "tests"):
            groups.append({"key": key, "total": len(lines[key]), "hits": lines[key][:HIT_LIMITS[key]]})
        return {"groups": [group for group in groups if group["total"]]}

    # --- a request for an assistant

    def brief(self, node_id: str, line: int = 0, wish: str = "", sentence: str = "", edit=None) -> dict:
        """A text for an AI assistant or a programmer: the wish, the place, its code and what is around it.
        Nothing is sent anywhere; the user copies the text."""
        project = self.project
        project.ready()
        path = node_id.split(SEP)[0]
        entry = self.entry(path)
        if entry is None:
            raise AssistError("Tato část v projektu není.")
        symbol = next((item for item in entry.info.symbols if path + SEP + item.qual == node_id), None)
        full = entry.text
        unsaved = False
        if edit:
            try:
                _, full, _ = self.compose(path, int(edit["start"]), int(edit["end"]), str(edit["text"]))
                unsaved = full != entry.text
            except (AssistError, KeyError, TypeError, ValueError):
                full = entry.text
        lines = full.split("\n")
        first, last = (symbol.start, symbol.end) if symbol and not unsaved else (1, len(lines))
        if unsaved and symbol:
            first, last = int(edit["start"]), int(edit["start"]) + str(edit["text"]).count("\n")
        line = line if first <= line <= last else 0
        out = ["# Zadání změny v projektu %s" % project.name, "", "## Co má být jinak", "",
               wish.strip() or "(doplnit: co program dělá teď a co má dělat)", ""]
        out += ["## Místo v kódu", ""]
        what = "%s `%s`" % (KIND_NAMES.get(symbol.kind, "část"), symbol.qual) if symbol else "celý soubor"
        out.append("- Soubor `%s`, %s, řádky %d–%d." % (path, what, first, last))
        if symbol and symbol.doc:
            doc = " ".join(symbol.doc.split())
            out.append("- Popis části: %s" % (doc if len(doc) <= 300 else doc[:299].rstrip() + "…"))
        if line:
            out.append("- Jde o řádek %d: `%s`" % (line, lines[line - 1].strip()[:200]))
        if sentence:
            out.append("- %s úprava v editoru: %s" % ("Rozpracovaná (neuložená)" if unsaved else "Poslední uložená", sentence))
        if unsaved:
            try:
                judged = self.assess(path, int(edit["start"]), int(edit["end"]), str(edit["text"]))
            except Exception:      # noqa: BLE001 - the assignment is written without the editor's remarks
                judged = {"problems": [], "traps": [], "twins": [], "change": None}
            said = ["ř. %d: %s" % (item["line"], item["message"]) for item in judged["problems"] + judged["traps"]]
            said += [item["message"] for item in self.twin_warnings(judged["twins"], set())]
            if (judged.get("change") or {}).get("inside"):
                said.append(judged["change"]["inside"])
            if said:
                out += ["", "Editor k rozpracované úpravě hlásí:"] + ["- %s" % text for text in said[:12]]
        out.append("")
        shown_first, shown_last = first, last
        if last - first + 1 > BRIEF_LINES:
            middle = line or first
            shown_first = max(first, middle - BRIEF_LINES // 2)
            shown_last = min(last, shown_first + BRIEF_LINES - 1)
        note = "" if (shown_first, shown_last) == (first, last) else " (výřez řádků %d–%d z %d–%d)" % (
            shown_first, shown_last, first, last)
        out += ["## Kód%s%s" % (" s neuloženou úpravou" if unsaved else "", note), "",
                "```%s" % (entry.info.lang or ""), "\n".join(lines[shown_first - 1: shown_last]), "```", ""]
        inner = (node_id + ".", node_id + SEP)
        own = {item for item in project.node_ids if item == node_id or item.startswith(inner)}
        users = sorted({user for item in own for user in project.incoming.get(item, ()) if user not in own})
        used = sorted({target for target, sources in project.incoming.items()
                       if target not in own and any(source in own for source in sources)})
        for title, items in (("Kde se tato část používá", users), ("Co sama používá", used)):
            program = [item for item in items if not pyfacts.is_test_path(item.split(SEP)[0])]
            if program:
                out += ["## %s" % title, ""] + ["- `%s`" % item for item in program[:25]]
                if len(program) > 25:
                    out.append("- a dalších %d" % (len(program) - 25))
                out.append("")
        tests = self.related_tests(node_id)
        info = self.tests_info()
        out += ["## Testy", ""]
        if tests:
            out += ["- `%s`" % item for item in tests[:15]]
        else:
            out.append("- K této části aplikace žádné testy nenašla." if info["runner"] else
                       "- %s" % (info["reason"] or "V projektu nejsou testy."))
        state = self.tests_state()
        if state["state"] == "done":
            out.append("- Poslední běh testů%s: %s" % (" (před poslední uloženou změnou)" if state["stale"] else "",
                                                     state["summary"]))
            for group in state["groups"][:5]:
                place = group["place"]
                out.append("  - %s%s" % (group["text"], " (%s ř. %s)" % (place["path"], place["line"]) if place else ""))
        out += ["", "## Pokyny", "",
                "- Změnu udělat co nejmenší a držet se stylu a pravidel projektu (CLAUDE.md, README.md).",
                "- Doplnit nebo upravit testy, které změnu hlídají, a spustit je.",
                "- Na závěr popsat běžnými slovy, co se změnilo, kde se to v programu projeví a jak to vyzkoušet. "
                "Zadavatel kód nečte.", ""]
        return {"text": "\n".join(out)}
