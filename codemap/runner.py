"""Runs the project's own Python to learn two facts about a change: does the program still load, and do
its tests pass. Both always happen in a subprocess with a time limit, never in the editor's process, and
the result is put into plain Czech sentences that state what was found (they never promise anything).

load_check() imports every module of the project's packages (with a proposed text instead of a file, nothing is
written), new_failures() keeps what a change caused, unverified() names the changed files that the check says
nothing about; detect_tests() and TestRun run pytest or unittest,
group_failures() and summarize() put the result into findings and one sentence; explain_error() is the table
of sentences for errors of Python."""
from __future__ import annotations

import ast
import atexit
import codecs
import json
import keyword
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tokenize
import uuid
import xml.etree.ElementTree as ElementTree

# folders that are never part of the program itself
SKIP_DIRS = {"tests", "test", "venv", "node_modules", "build", "dist", "__pycache__", "site-packages"}
TEST_DIRS = {"tests", "test"}
SKIP_MODULES = {"__main__", "conftest", "setup"}
# how deep below the project folder a package may start (src/package, tools/x/package)
PACKAGE_DEPTH = 2
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

NO_PACKAGES = "Projekt nemá balíčky Pythonu, načtení se nezkouší."
NO_TESTS = "V projektu nejsou testy."
NO_PYTEST = "Testy projektu potřebují balíček pytest; v tomto Pythonu není."
NO_PYTHON = "Python se nepodařilo spustit."
NO_FOLDER = "Složka projektu neexistuje."
# colours and other terminal marks that a project's settings may switch on in the output of its tests
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


# ---------------------------------------------------------------------------------------------- Czech

def plural(count: int, one: str, few: str, many: str) -> str:
    """The Czech form that goes with a number: 1 test, 2-4 testy, 0 and 5+ testů."""
    if count == 1:
        return one
    if 2 <= count <= 4:
        return few
    return many


def _number(value: float) -> str:
    text = ("%.1f" % value).rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _quoted(value: str) -> str:
    return "„" + value + "“"


def _plain(value: str) -> str:
    """The text inside a Python repr of a string ('Status' -> Status); other values stay as they are."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1].replace("\\'", "'").replace('\\"', '"').replace("\\\\", "\\")
    return value


def _cut(value: str, limit: int = 80) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[:limit - 1].rstrip() + "…"


def _sentence_end(text: str) -> str:
    """A quoted foreign text as the end of a sentence: exactly one closing mark."""
    text = text.rstrip()
    return text if text.endswith((".", "…", "?")) else text.rstrip("!:;, ") + "."


def _shown(value: str) -> str:
    """A compared value for a sentence: texts in Czech quotation marks, numbers and the rest as printed."""
    value = value.strip()
    plain = _plain(value)
    return _quoted(_cut(plain)) if plain != value else _cut(value)


# ---------------------------------------------------------------------------------------------- errors

# kind of value: (who, with whom)
VALUE_KINDS = {
    "NoneType": ("prázdná hodnota", "prázdnou hodnotou"),
    "int": ("číslo", "číslem"),
    "float": ("číslo", "číslem"),
    "Decimal": ("číslo", "číslem"),
    "decimal.Decimal": ("číslo", "číslem"),
    "str": ("text", "textem"),
    "list": ("seznam", "seznamem"),
    "tuple": ("seznam", "seznamem"),
    "dict": ("slovník", "slovníkem"),
    "bool": ("hodnota ano/ne", "hodnotou ano/ne"),
    "datetime.datetime": ("datum", "datem"),
    "datetime.date": ("datum", "datem"),
    "datetime": ("datum", "datem"),
    "date": ("datum", "datem"),
}


def _compare_sentence(found: re.Match) -> str:
    first, second = VALUE_KINDS.get(found.group(2)), VALUE_KINDS.get(found.group(3))
    if not first or not second:
        return "Porovnávají se hodnoty, které porovnat nejdou (%s a %s)." % (found.group(2), found.group(3))
    preposition = "se" if second[1][0] in "sz" else "s"
    return "Porovnává se %s %s %s." % (first[0], preposition, second[1])


def _operand_sentence(found: re.Match) -> str:
    if "NoneType" in (found.group(2), found.group(3)):
        return "Počítá se s prázdnou hodnotou."
    first, second = VALUE_KINDS.get(found.group(2)), VALUE_KINDS.get(found.group(3))
    if first and second:
        return "Počítá se s hodnotami, které k sobě nepatří: %s a %s." % (first[0], second[0])
    return "Počítá se s hodnotami, které spolu počítat nejdou (%s a %s)." % (found.group(2), found.group(3))


def _kind_name(type_name: str) -> str:
    kind = VALUE_KINDS.get(type_name)
    return kind[0] if kind else type_name


def _not_usable_sentence(found: re.Match) -> str:
    kind, use = _kind_name(found.group(1)), found.group(2)
    if use == "subscriptable":
        return "Vybírá se položka z hodnoty, která položky nemá (%s)." % kind
    if use == "iterable":
        return "Prochází se hodnota, která není seznam (%s)." % kind
    return "Jako funkce se volá hodnota, která funkcí není (%s)." % kind


def _missing_inputs_sentence(found: re.Match) -> str:
    names = ", ".join(_quoted(name) for name in re.findall(r"'(\w+)'", found.group(2)))
    return "Funkce %s nedostala všechny vstupy; chybí %s." % (_quoted(found.group(1)), names or found.group(2))


# (types, pattern in the original message, sentence with the groups of the pattern or a function of the match)
ERROR_SENTENCES = [
    (("ValueError",), r"^(.+) is not in list$", "Program hledá „{0}“ v seznamu a nenachází ho."),
    (("ValueError",), r"list\.remove\(x\): x not in list", "Ze seznamu se odebírá položka, která v něm není."),
    (("ValueError",), r"(?:list|tuple)\.index\(x\): x not in (?:list|tuple)",
     "Program hledá v seznamu položku a nenachází ji."),
    (("ValueError",), r"month must be in 1\.\.12", "Měsíc je mimo rozsah 1–12."),
    (("ValueError",), r"day is out of range for month|day \d+ must be in range",
     "Den je mimo rozsah daného měsíce."),
    (("ValueError",), r"year -?\d+ is out of range", "Rok je mimo rozsah."),
    (("ValueError",), r"invalid literal for int\(\) with base \d+: (.+)$",
     "Text „{0}“ nejde převést na celé číslo."),
    (("ValueError",), r"could not convert string to float: (.+)$", "Text „{0}“ nejde převést na číslo."),
    (("ValueError",), r"time data (.+) does not match format (.+)$",
     "Datum „{0}“ nemá očekávaný tvar „{1}“."),
    (("ValueError",), r"not enough values to unpack \(expected (\d+), got (\d+)\)",
     "Počet hodnot nesouhlasí: očekává se {0}, je jich {1}."),
    (("ValueError",), r"too many values to unpack \(expected (\d+)",
     "Počet hodnot nesouhlasí: očekává se {0}, je jich víc."),
    (("ValueError",), r"substring not found", "Program hledá v textu část a nenachází ji."),
    (("TypeError",), r"'(\S+)' not supported between instances of '([\w.]+)' and '([\w.]+)'", _compare_sentence),
    (("TypeError",), r"unsupported operand type\(s\) for (\S+): '([\w.]+)' and '([\w.]+)'", _operand_sentence),
    (("TypeError",), r"can only concatenate str \(not \"[\w.]+\"\) to str",
     "K textu se připojuje hodnota, která není text."),
    (("TypeError",), r"'NoneType' object is not subscriptable", "Z prázdné hodnoty se vybírá položka."),
    (("TypeError",), r"'NoneType' object is not iterable", "Prochází se prázdná hodnota místo seznamu."),
    (("TypeError",), r"'NoneType' object is not callable", "Prázdná hodnota se volá jako funkce."),
    (("TypeError",), r"argument of type 'NoneType' is not iterable", "Hledá se uvnitř prázdné hodnoty."),
    (("TypeError",), r"argument must be a string.* or a (?:real )?number, not 'NoneType'",
     "Na číslo se převádí prázdná hodnota."),
    (("TypeError",), r"'([\w.]+)' object is not (subscriptable|iterable|callable)", _not_usable_sentence),
    (("TypeError",), r"([\w.]+)\(\) missing \d+ required (?:positional|keyword-only) arguments?: (.+)$",
     _missing_inputs_sentence),
    (("TypeError",), r"([\w.]+)\(\) takes (?:from \d+ to )?\d+ positional arguments? but \d+ (?:was|were) given",
     "Funkce „{0}“ dostala víc vstupů, než přijímá."),
    (("TypeError",), r"([\w.]+)\(\) got an unexpected keyword argument '(\w+)'",
     "Funkce „{0}“ nemá vstup jménem „{1}“."),
    (("UnboundLocalError",), r"local variable '(\w+)'", "Název „{0}“ se používá dřív, než dostal hodnotu."),
    (("NameError",), r"name '(\w+)' is not defined",
     "Název „{0}“ program nezná (překlep, nebo chybí načtení)."),
    (("KeyError",), r"^(.+)$", "Ve slovníku chybí klíč „{0}“."),
    (("AttributeError",), r"'NoneType' object has no attribute '(\w+)'",
     "Prázdná hodnota nemá nic jménem „{0}“."),
    (("AttributeError",), r"module '([\w.]+)' has no attribute '(\w+)'", "V „{0}“ není nic jménem „{1}“."),
    (("AttributeError",), r"has no attribute '(\w+)'", "Část nemá nic jménem „{0}“."),
    (("ImportError", "ModuleNotFoundError"), r"No module named '?([\w.]+)'?",
     "Chybí soubor nebo balíček „{0}“."),
    (("ImportError",), r"cannot import name '(\w+)' from partially initialized module '([\w.]+)'",
     "Soubory se načítají navzájem v kruhu; „{1}“ ještě nemá připravené „{0}“."),
    (("ImportError",), r"cannot import name '(\w+)' from '([\w.]+)'", "V „{1}“ není nic jménem „{0}“."),
    (("ZeroDivisionError",), r"", "Dělí se nulou."),
    (("IndexError",), r"", "Sahá se na položku seznamu, která neexistuje."),
    (("SyntaxError", "IndentationError", "TabError"), r"", "Chyba v zápisu kódu."),
    (("FileNotFoundError",), r": ('.*'|\".*\")$", "Soubor „{0}“ neexistuje."),
    (("FileNotFoundError",), r"", "Soubor neexistuje."),
    (("PermissionError",), r": ('.*'|\".*\")$", "K souboru „{0}“ není přístup."),
    (("PermissionError",), r"", "K souboru není přístup."),
    (("UnicodeDecodeError", "UnicodeEncodeError"), r"", "Text má jiné kódování znaků, než program čeká."),
    (("RecursionError",), r"", "Funkce volá sama sebe bez konce."),
    (("OperationalError",), r"no such column: (\S+)", "V databázi chybí sloupec „{0}“."),
    (("OperationalError",), r"no such table: (\S+)", "V databázi chybí tabulka „{0}“."),
    (("SystemExit",), r"", "Program se sám ukončil."),
    # pytest.raises: the test wanted an error and none came
    (("Failed",), r"DID NOT RAISE (?:<class '([\w.]+)'>|(\S.*))", "Test čekal chybu {0}{1}; žádná nenastala."),
]


def explain_error(type_name: str, message: str) -> str:
    """A Czech sentence for a runtime error of Python; an unknown error stays as "<Type>: <message>"."""
    type_name = str(type_name or "").strip()
    message = str(message or "").strip()
    short = type_name.rsplit(".", 1)[-1]
    try:
        if short == "AssertionError":
            sentence = _assert_sentence(message)
            if sentence:
                return sentence
        for types, pattern, sentence in ERROR_SENTENCES:
            if short not in types:
                continue
            found = re.search(pattern, message, re.S)
            if not found:
                continue
            if callable(sentence):
                return sentence(found)
            return sentence.format(*[_cut(_plain(group or ""), 120) for group in found.groups()])
    except Exception:       # an odd message must not stop the caller; it is shown as it is
        pass
    lines = [line.strip() for line in message.splitlines() if line.strip()]
    if len(lines) > 1:
        message = lines[0].rstrip(".:… ") + " …"     # one line stands for a text of many
    if type_name and message:
        return type_name + ": " + message
    return type_name or message


def _split_top(text: str, separator: str, state: dict | None = None) -> list:
    """Splits at a separator that is outside quotation marks and brackets (values are printed by repr).

    `state` receives "open": True when a quotation mark stays open at the end (a value printed shortened)."""
    parts, depth, quote, start, index = [], 0, "", 0, 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0 and text.startswith(separator, index):
            parts.append(text[start:index])
            index += len(separator)
            start = index
            continue
        index += 1
    parts.append(text[start:])
    if state is not None:
        state["open"] = bool(quote)
    return parts


def _unwrap(text: str) -> str:
    """pytest prints "assert (a == b and c == d" + details + ")": the outer bracket is not part of a value."""
    text = text.strip()
    if not text.startswith("("):
        return text
    depth, quote, index = 0, "", 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0:
                return text[1:index].strip() if index == len(text) - 1 else text
        index += 1
    return text[1:].strip()


# what pytest prints when the tested value itself is the failed condition
FALSY = {"False", "None", "0", "0.0", "''", '""', "[]", "{}", "()", "set()"}
UNITTEST_FORMS = [
    (r"^(.+) not found in (.+)$", "in"),
    (r"^(.+) unexpectedly found in (.+)$", "not in"),
    (r"^unexpectedly None$", "is not None"),
    (r"^(.+) is not None$", "is None"),
    (r"^(.+) is not (?:true|false)$", "plain"),
    (r"^([A-Za-z_][\w.]*) not raised(?: by .+)?$", "raises"),
]
# assertGreater and its relatives: "2 not greater than 5" is the failed condition 2 > 5
UNITTEST_ORDER = re.compile(r"^(.+) not (greater|less) than( or equal to)? (.+)$", re.S)
# words that unittest adds around the two compared values
UNITTEST_HEAD = re.compile(r"^(?:Lists|Tuples|Sequences) differ: ")
UNITTEST_TAIL = re.compile(r" within \S+ (?:places|delta) \(.+ difference\)$")


def _sides(text: str, separator: str):
    """The two sides of a comparison as it was printed, or None."""
    state = {}
    sides = _split_top(text, separator, state)
    if len(sides) != 2 and (state.get("open") or "..." in text) and text.count(separator) == 1:
        sides = text.split(separator)       # in a value printed shortened ('abc...) quotation marks do not pair
    if len(sides) == 2 and sides[0].strip() and sides[1].strip():
        return sides[0].strip(), sides[1].strip()
    return None


def _assert_form(message: str):
    """What a failed assert says, as a dict, or None when the message has no known form.

    form: "==", "!=", "in", "not in", "is None", "is not None", "not" (a value that should be empty), "order"
    (a failed < or > of unittest, whole in left), "raises" (an error that did not come, its name in left) or "plain";
    left, right: the values as printed; note: the text the author gave to the assert.
    style "pytest": "assert A == B" in the order of the test's code; operands = how many parts of "x and y and z"
    pytest printed (the last one is the part that failed).
    style "unittest": "A != B" of assertEqual and its relatives, which have no usual order."""
    lines = [line.strip() for line in message.splitlines() if line.strip()]
    if not lines:
        return None
    if lines[0].startswith("AssertionError: "):
        lines[0] = lines[0][len("AssertionError: "):]
    condition = next((line for line in lines if line.startswith("assert ")), None)
    note = "" if lines[0].startswith("assert ") else lines[0]
    if condition is None:
        first = _split_top(lines[0], " : ")[0].strip()
        first = UNITTEST_TAIL.sub("", UNITTEST_HEAD.sub("", first))
        result = {"form": "==", "left": "", "right": "", "style": "unittest", "operands": 1, "note": ""}
        sides = _sides(first, " != ")
        if sides:
            return dict(result, left=sides[0], right=sides[1])
        sides = _sides(first, " == ")
        if sides and sides[0] == sides[1]:      # assertNotEqual; other texts with == are somebody's own words
            return dict(result, form="!=", left=sides[0], right=sides[1])
        found = UNITTEST_ORDER.match(first)
        if found:
            sign = (">" if found.group(2) == "greater" else "<") + ("=" if found.group(3) else "")
            return dict(result, form="order", left="%s %s %s" % (found.group(1), sign, found.group(4)))
        for pattern, form in UNITTEST_FORMS:
            found = re.match(pattern, first, re.S)
            if found:
                groups = found.groups() + ("", "")
                return dict(result, form=form, left=groups[0], right=groups[1])
        return None
    operands = _split_top(_unwrap(condition[len("assert "):]), " and ")
    part = operands[-1].strip()
    result = {"form": "plain", "left": part, "right": "", "style": "pytest", "operands": len(operands), "note": note}
    if part.startswith("not "):
        rest = part[4:].strip()
        sides = _sides(rest, " in ")
        if sides:
            result.update({"form": "not in", "left": sides[0], "right": sides[1]})
        elif rest != "True" and not any(_sides(rest, separator) for separator in (" == ", " != ", " not in ")):
            result.update({"form": "not", "left": rest})
        return result
    for separator in (" == ", " != ", " not in ", " in "):
        sides = _sides(part, separator)
        if sides:
            result.update({"form": separator.strip(), "left": sides[0], "right": sides[1]})
            return result
    for ending in (" is not None", " is None"):
        if part.endswith(ending) and part[:-len(ending)].strip():
            result.update({"form": ending.strip(), "left": part[:-len(ending)].strip()})
            return result
    return result


def _form_sentence(form: dict, expected: str = "right", source: str = "") -> str:
    """The Czech sentence for a failed assert. `expected` = which side of == the test expects ("" = not known);
    `source` = the condition as it stands in the test, for a condition that pytest prints only as False."""
    kind, left, right = form["form"], form["left"], form["right"]
    if kind == "==":
        known = expected if form["style"] == "pytest" else ""
        if form.get("more"):
            return _length_sentence(form, known)
        detail = form.get("detail", "")     # which item of a long value differs
        if left == right and not detail:
            # long or unusual values may be printed the same although they differ
            return "Test porovnával dvě hodnoty, které se vypisují stejně (%s); neshodují se." % _shown(left)
        if not known:
            return "Test porovnával %s a %s; neshodují se%s." % (_shown(left), _shown(right), detail)
        wanted, got = (right, left) if known == "right" else (left, right)
        return "Test čekal %s, vyšlo %s%s." % (_shown(wanted), _shown(got), detail)
    if kind == "order":
        return "Podmínka testu neplatí: %s." % _cut(left, 120)
    if kind == "raises":
        return "Test čekal chybu %s; žádná nenastala." % _cut(left, 120)
    if kind == "in":
        return "Test hledal %s v %s a nenašel." % (_shown(left), _shown(right))
    if kind == "not in":
        return "Test čekal, že %s nebude v %s; je tam." % (_shown(left), _shown(right))
    if kind == "is None":
        return "Test čekal prázdnou hodnotu, vyšlo %s." % _shown(left)
    if kind == "is not None" and left in ("None", ""):
        return "Test čekal hodnotu, vyšla prázdná."
    if kind == "not":
        return "Test čekal prázdnou hodnotu, vyšlo %s." % _shown(left)
    if kind == "!=" and left == right:
        return "Test čekal dvě různé hodnoty; obě jsou %s." % _shown(left)
    if form["note"]:
        # the text the author gave to the assert says more than the values printed below it
        return "Podmínka neplatí: %s" % _sentence_end(_cut(form["note"], 160))
    if kind == "plain" and (left in FALSY or left == "not True" or form["style"] == "unittest"):
        if source:
            return "Podmínka testu neplatí: %s." % _cut(source, 120)
        # "not True": the test wanted the value not to hold
        return "Podmínka testu neplatí (vyšlo %s)." % _cut(left[4:] if left == "not True" else left, 60)
    text = left if kind == "plain" else "%s %s %s" % (left, kind, right)
    return "Podmínka testu neplatí: %s." % _cut(text.strip(), 120)


def _length_sentence(form: dict, expected: str) -> str:
    """Two lists of different length: "more" = the side that is longer, "count" = by how many, "item" = the first
    item it has in addition."""
    count = form["count"]
    by = "%d %s" % (count, plural(count, "položku", "položky", "položek"))
    item = _shown(form["item"])
    if not expected:
        which = "první" if form["more"] == "left" else "druhý"
        return "Test porovnával dva seznamy; %s je o %s delší (navíc je %s)." % (which, by, item)
    if form["more"] == expected:
        return "Vyšel seznam o %s kratší, než test čekal (chybí %s)." % (by, item)
    return "Vyšel seznam o %s delší, než test čekal (navíc je %s)." % (by, item)


def _program_error(type_name: str, message: str) -> str:
    """The sentence for an error raised by the program itself: its assert is not what a test expects."""
    if str(type_name).rsplit(".", 1)[-1] != "AssertionError":
        return explain_error(type_name, message)
    first = next((line.strip() for line in str(message or "").splitlines() if line.strip()), "")
    text = "Podmínka, kterou si program sám hlídá, neplatí"
    return text + (": " + _sentence_end(_cut(first, 160)) if first else ".")


def _assert_sentence(message: str) -> str:
    form = _assert_form(message)
    if form:
        # tests are written "assert result == expected" and pytest prints the sides in that order
        return _form_sentence(form)
    first = next((line.strip() for line in message.splitlines() if line.strip()), "")
    if first.startswith("AssertionError: "):
        first = first[len("AssertionError: "):]
    if not first:
        # a bare "assert" may stand in the program as well as in a test
        return "Podmínka neplatí."
    return "Podmínka neplatí: %s" % _sentence_end(_cut(first, 160))


# ---------------------------------------------------------------------------------------------- processes

def _child_env() -> dict:
    env = dict(os.environ)
    # no window of the program may open and nothing may be written next to its files
    env.update({"QT_QPA_PLATFORM": "offscreen", "MPLBACKEND": "Agg", "PYTHONDONTWRITEBYTECODE": "1",
                "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"})
    return env


def _spawn(command: list, cwd: str, stdin: int = subprocess.DEVNULL) -> subprocess.Popen:
    options = {}
    if os.name == "nt":
        options["creationflags"] = NO_WINDOW
    else:
        options["start_new_session"] = True     # own process group: the whole tree can be stopped at once
    return subprocess.Popen(command, cwd=cwd, env=_child_env(), stdin=stdin, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, **options)


def _kill_tree(proc: subprocess.Popen) -> None:
    """Stops the process and everything it started (tests may start their own processes)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=10,
                           creationflags=NO_WINDOW)
        elif proc.returncode is None:
            # only while the process has not been collected: afterwards its number may belong to somebody else
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def _own_python() -> str:
    """The Python that runs the editor; the windowless pythonw.exe is replaced by python.exe next to it."""
    folder, name = os.path.split(sys.executable or "python")
    if name.lower() == "pythonw.exe" and os.path.isfile(os.path.join(folder, "python.exe")):
        return os.path.join(folder, "python.exe")
    return sys.executable or "python"


def _decode(data: bytes) -> str:
    return ANSI.sub("", (data or b"").decode("utf-8", errors="replace")).replace("\r\n", "\n")


# ---------------------------------------------------------------------------------------------- paths

def _is_name(name: str) -> bool:
    return name.isidentifier() and not keyword.iskeyword(name)


def _is_test_file(name: str) -> bool:
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def _is_test_path(path: str) -> bool:
    parts = path.replace("\\", "/").split("/")
    return any(part in TEST_DIRS for part in parts[:-1]) or _is_test_file(parts[-1]) or parts[-1] == "conftest.py"


def _skipped_folder(name: str) -> bool:
    return name.startswith(".") or name in SKIP_DIRS


def _relative(root: str, filename: str) -> str:
    """Project-relative path with forward slashes; "" for a file outside the project or in installed packages."""
    try:
        filename = str(filename)
        if filename.startswith("<"):
            return ""
        full = filename if os.path.isabs(filename) else os.path.join(root, filename)
        relative = os.path.relpath(os.path.realpath(full), root)
    except (ValueError, OSError, TypeError):
        return ""
    relative = relative.replace(os.sep, "/")
    parts = relative.split("/")
    if parts[0] == ".." or os.path.isabs(relative):
        return ""
    if any(part.startswith(".") or part in ("site-packages", "venv", "node_modules") for part in parts[:-1]):
        return ""
    return relative


def _project_modules(root: str):
    """(modules as [(dotted name, relative path)], folders to add to sys.path, names that belong to the project)."""
    modules, entries, tops, scripts = [], [root], set(), set()

    def walk(folder: str, package: str, depth: int) -> None:
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            return
        for name in names:
            full = os.path.join(folder, name)
            if os.path.isdir(full):
                if _skipped_folder(name) or not _is_name(name):
                    continue
                is_package = os.path.isfile(os.path.join(full, "__init__.py"))
                if package:
                    if is_package:
                        walk(full, package + "." + name, depth)
                elif is_package:
                    if name in tops:
                        continue        # the same name twice: only the first one can be imported
                    tops.add(name)
                    if folder not in entries:
                        entries.append(folder)
                    walk(full, name, depth)
                elif depth < PACKAGE_DEPTH:
                    walk(full, "", depth + 1)
            elif name.endswith(".py"):
                stem = name[:-3]
                if not package:
                    if depth == 0 and _is_name(stem):
                        scripts.add(stem)
                    continue
                relative = os.path.relpath(full, root).replace(os.sep, "/")
                if stem == "__init__":
                    modules.append((package, relative))
                elif _is_name(stem) and stem not in SKIP_MODULES and not _is_test_file(name):
                    modules.append((package + "." + stem, relative))

    walk(root, "", 0)
    modules.sort()
    return modules, entries, tops | scripts


# ---------------------------------------------------------------------------------------------- loading

# started as "python -c": the program text travels on stdin, so no quoting of the command line is involved.
# The current folder leaves sys.path first: a file of the project named like a module of Python (json.py) must
# not be taken for the one that the check itself needs.
BOOT = ("import sys; sys.path[:] = [entry for entry in sys.path if entry]; import json; "
        "job = json.loads(sys.stdin.buffer.read().decode('utf-8')); "
        "exec(compile(job['code'], '<mapa-kodu>', 'exec'), {'job': job, '__name__': '__mapa_kodu__'})")

# Runs in the project's Python (it may be older than the editor's): plain syntax only.
LOAD_CHILD = r'''
import importlib, importlib.machinery, importlib.util, io, json, os, sys, tokenize

sys.dont_write_bytecode = True
out = os.dup(1)
marker = job["marker"]


def emit(kind, text):
    data = ("\n%s%s:%s%s\n" % (marker, kind, text, marker)).encode("ascii", "backslashreplace")
    while data:
        data = data[os.write(out, data):]


def key(path):
    try:
        return os.path.normcase(os.path.realpath(path))
    except Exception:
        return str(path)


def encoded(text):
    data = text.encode("utf-8", "replace")
    try:
        name = tokenize.detect_encoding(io.BytesIO(data).readline)[0]
        if name not in ("utf-8", "utf-8-sig"):
            data = text.encode(name, "replace")
    except Exception:
        pass
    return data


changed = dict((key(path), (path, encoded(text))) for path, text in job["changed"].items())
virtual = job["virtual"]
Loader = importlib.machinery.SourceFileLoader
disk_data, disk_stats = Loader.get_data, Loader.path_stats
used = set()


def get_data(self, path):
    found = changed.get(key(path))
    if found is None:
        return disk_data(self, path)
    used.add(found[0])
    return found[1]


def path_stats(self, path):
    if key(path) in changed:
        raise OSError("the proposed text has no stored bytecode")
    return disk_stats(self, path)


class NewFiles(object):
    @staticmethod
    def find_spec(name, path=None, target=None):
        filename = virtual.get(name)
        if filename is None:
            return None
        return importlib.util.spec_from_file_location(name, filename, loader=Loader(name, filename))


if changed:
    Loader.get_data, Loader.path_stats = get_data, path_stats
if virtual:
    sys.meta_path.insert(0, NewFiles)

# the project's own folders come first, as when the program is started from its folder
own = [job["root"]] + [p for p in job["paths"] if p != job["root"]]
sys.path[:] = own + [p for p in sys.path if p != "" and p not in own]
project = set(job["project"])


def third_party(error):
    name = getattr(error, "name", None)
    if not isinstance(error, ImportError) or not name:
        return ""
    top = name.split(".")[0]
    if top in project:
        return ""
    if not isinstance(error, ModuleNotFoundError):
        # an installed package that cannot be loaded on this computer ("DLL load failed while importing ...");
        # "cannot import name" is a wrong name in the code and stays a failure
        return "" if str(error).startswith("cannot import name") else top
    try:
        return "" if importlib.util.find_spec(top) is not None else top
    except Exception:
        return ""


imported, failures = 0, []
for name in job["modules"]:
    emit("M", json.dumps(name))
    try:
        importlib.import_module(name)
        imported += 1
    except BaseException as error:
        frames, tb = [], error.__traceback__
        while tb is not None:
            frames.append([tb.tb_frame.f_code.co_filename, tb.tb_lineno])
            tb = tb.tb_next
        try:
            message = str(error)
            if isinstance(error, SyntaxError):
                message = str(error.msg)
                if error.filename:
                    frames.append([error.filename, error.lineno or 0])
        except Exception:
            message = ""
        failures.append({"module": name, "type": type(error).__name__, "message": message, "frames": frames,
                         "missing": third_party(error)})
emit("R", json.dumps({"imported": imported, "failures": failures, "used": sorted(used)}))
os._exit(0)     # threads or exit handlers of the program must not keep the check waiting
'''


def load_check(root: str, changed: dict[str, str] | None = None, timeout: float = 30.0,
               python: str | None = None) -> dict:
    """Imports every module of the project's packages in one subprocess and reports what does not load.

    `changed` maps project-relative paths to a proposed text: the subprocess sees that text instead of the file
    on disk and nothing is written. Never raises; a check that could not be done has status "skipped"."""
    started = time.monotonic()
    result = {"status": "skipped", "modules": 0, "total": 0, "seconds": 0.0, "failures": [], "missing": [],
              "blocked": [], "changed": [], "unchecked": [], "reason": "", "summary": ""}
    try:
        folder = str(root or "")
        limit = float(timeout)
        if not limit > 0:
            limit = 30.0
        if not folder or not os.path.isdir(folder):
            # an empty path would otherwise mean the folder the editor was started from
            result["reason"] = NO_PACKAGES
        else:
            _load_check(result, os.path.realpath(folder), changed or {}, limit, python or _own_python())
    except Exception as error:      # whatever the project or the system does, the caller gets a result
        result.update({"status": "skipped", "failures": [], "reason": "Kontrola načtení se nedokončila.",
                       "detail": str(error)})
    result["seconds"] = round(time.monotonic() - started, 2)
    result["summary"] = _load_summary(result)
    return result


def _load_summary(result: dict) -> str:
    """What a load check found, in Czech: what was loaded, and which changed files it says nothing about."""
    if result["status"] == "skipped":
        return result["reason"]
    text = _loaded_sentence(result)
    names = result["unchecked"]
    if len(names) == 1:
        text += " Změna v souboru %s se tím neověřila." % names[0]
    elif names:
        text += " Změny v souborech %s se tím neověřily." % _listed(names, 3)
    return text


def _loaded_sentence(result: dict) -> str:
    failures = result["failures"]
    if len(failures) == 1:
        where = _at(failures[0]["path"], failures[0]["line"])
        # an error that the table does not know keeps its own words: they may come without a full stop
        return "Načtení programu končí chybou%s: %s" % (" na " + where if where else "",
                                                        _sentence_end(failures[0]["text"]))
    if failures:
        return "Načtení programu končí chybou na %d místech." % len(failures)
    count, total = result["modules"], result["total"]
    files = plural(count, "soubor", "soubory", "souborů")
    if count == total:
        if count == 1:
            return "Načetl se 1 soubor programu."
        return "%s %d %s programu." % (plural(count, "", "Načetly se všechny", "Načetlo se všech"), count, files)
    rest = total - count
    text = "%s %d z %d souborů programu" % (plural(count, "Načetl se", "Načetly se", "Načetlo se"), count, total)
    names = result["missing"]
    if not names:
        return text + "."
    # they were tried and stopped at the import of the package: "not tried" would not be true
    return "%s; %d se %s, protože v tomto Pythonu chybí %s %s." % (
        text, rest, plural(rest, "nenačetl", "nenačetly", "nenačetlo"),
        "balíček" if len(names) == 1 else "balíčky", _listed(names))


def _listed(names: list, limit: int = 0) -> str:
    """"a, b a c"; with a limit the names over it are given by their number ("a, b, c a 2 dalších")."""
    names = [str(name) for name in names]
    if limit and len(names) > limit:
        rest = len(names) - limit
        return "%s a %d %s" % (", ".join(names[:limit]), rest, plural(rest, "dalším", "dalších", "dalších"))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " a " + names[-1]


def _converse(proc: subprocess.Popen, data: bytes, timeout: float, start: bytes, end: bytes):
    """Sends `data` to the process and reads what it prints until `end` follows `start`, the output ends or the
    time is over; then stops the process with everything it started. -> (output, True when the time was over)

    The reading does not wait for the end of the output: a program that leaves a process running behind it
    would keep the output open until the time limit."""
    buffer, lock, done = bytearray(), threading.Lock(), threading.Event()

    def feed() -> None:
        try:
            proc.stdin.write(data)
        except (OSError, ValueError):
            pass
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass

    def read() -> None:
        begin = -1
        try:
            while True:
                piece = os.read(proc.stdout.fileno(), 65536)
                if not piece:
                    break
                with lock:
                    scan = max(0, len(buffer) - len(start))
                    buffer.extend(piece)
                    if begin < 0:
                        begin = buffer.find(start, scan)
                    if begin >= 0 and buffer.find(end, begin + len(start)) >= 0:
                        break
        except (OSError, ValueError):
            pass
        finally:
            done.set()

    for work in (feed, read):
        threading.Thread(target=work, name="mapa-kodu-load", daemon=True).start()
    finished = done.wait(timeout)
    if finished and os.name == "nt":
        # the check ends by itself right after its result; starting taskkill every time would cost more
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
    if proc.returncode is None:
        _kill_tree(proc)
    if not finished:
        done.wait(2)        # what was printed before the stop says which module was being loaded
    try:
        proc.wait(timeout=5)
    except (subprocess.SubprocessError, OSError):
        pass
    if done.is_set():       # otherwise a process that escaped the stop still holds the output: the reader stays
        try:
            proc.stdout.close()
        except OSError:
            pass
    with lock:
        return bytes(buffer), not finished


def _load_check(result: dict, root: str, changed: dict, timeout: float, python: str) -> None:
    modules, entries, project = _project_modules(root)
    texts, virtual, refused = {}, {}, set()
    folders = {os.path.dirname(path): name for name, path in modules if path.endswith("/__init__.py")}
    known = {path for _, path in modules}
    for path, text in changed.items():
        given = str(path).replace("\\", "/")
        relative = _relative(root, given)
        if not relative or not relative.endswith(".py") or not isinstance(text, str):
            # a file of Python that the check cannot take is named as not checked; other files are not its matter
            if given.lower().endswith((".py", ".pyw")):
                refused.add(relative or given)
            continue
        full = os.path.join(root, *relative.split("/"))
        texts[full] = text
        folder, name = os.path.split(relative)
        stem = name[:-3]
        # a file that is not on disk yet: importable when it is a new module of an existing package
        if relative not in known and not os.path.exists(full) and folder in folders and _is_name(stem) \
                and stem not in SKIP_MODULES and stem != "__init__" and not _is_test_file(name):
            virtual[folders[folder] + "." + stem] = full
            modules.append((folders[folder] + "." + stem, relative))
    modules.sort()
    loaded = {path for _, path in modules}
    proposed = sorted(os.path.relpath(full, root).replace(os.sep, "/") for full in texts)
    # a changed file that is no module of a package (a script, a test) is not loaded: the check says nothing about it
    unchecked = refused | {path for path in proposed if path not in loaded}
    result.update({"total": len(modules), "changed": proposed, "unchecked": sorted(unchecked)})
    if not modules:
        result["reason"] = NO_PACKAGES
        return
    marker = "MAPA" + uuid.uuid4().hex
    job = {"code": LOAD_CHILD, "marker": marker, "root": root, "paths": entries, "project": sorted(project),
           "modules": [name for name, _ in modules], "changed": texts, "virtual": virtual}
    try:
        proc = _spawn([python, "-c", BOOT], root, stdin=subprocess.PIPE)
    except (OSError, ValueError) as error:
        result.update({"reason": NO_PYTHON + " Načtení se nezkoušelo.", "detail": str(error)})
        return
    data, timed_out = _converse(proc, json.dumps(job).encode("utf-8"), timeout, (marker + "R:").encode("ascii"),
                                marker.encode("ascii"))
    output = _decode(data)
    found = re.search(marker + "R:(.*?)" + marker, output, re.S)
    if not found:
        reached = []
        for text in re.findall(marker + "M:(.*?)" + marker, output, re.S):
            try:
                reached.append(str(json.loads(text)))
            except ValueError:
                continue
        if reached:
            result["module"] = reached[-1]      # the module that was being loaded when the check stopped
        if timed_out:
            result["reason"] = "Načtení programu trvalo déle než %s s, kontrola se nedokončila." % _number(timeout)
        elif reached:
            result["reason"] = "Python se při načítání programu ukončil, kontrola se nedokončila."
        else:
            result["reason"] = NO_PYTHON + " Načtení se nezkoušelo."
            result["detail"] = _cut(output.replace(marker, ""), 400)
        return
    raw = json.loads(found.group(1))
    paths = dict(modules)
    names = {path: name for name, path in modules}
    failures, blocked, missing, seen = [], [], [], {}
    for item in raw.get("failures", []):
        frames = [(_relative(root, frame[0]), int(frame[1] or 0)) for frame in item.get("frames", [])]
        inside = [frame for frame in frames if frame[0] and not _is_test_path(frame[0])]
        path, line = inside[-1] if inside else (paths.get(item["module"], ""), 0)
        failure = {"module": names.get(path, item["module"]), "path": path, "line": line, "type": item["type"],
                   "message": item["message"], "text": _program_error(item["type"], item["message"]),
                   "affected": [item["module"]]}
        if item.get("missing"):
            failure["missing"] = item["missing"]
            if item["missing"] not in missing:
                missing.append(item["missing"])
        # one error stops every module that loads the failing one: it is one finding, not many
        key = (failure["path"], failure["line"], failure["type"], failure["message"])
        if key in seen:
            seen[key]["affected"].append(item["module"])
            continue
        seen[key] = failure
        (blocked if item.get("missing") else failures).append(failure)
    # A changed file counts as checked only when its proposed text was read and its module loaded to the end, or
    # when the error found is in that file. A file stopped by an error elsewhere (also one that was there before
    # the change) or by a package missing on this computer was not checked.
    stopped = {item["module"] for item in raw.get("failures", [])}
    places = {failure["path"] for failure in failures}
    used = {os.path.relpath(full, root).replace(os.sep, "/") for full in raw.get("used", [])}
    for path in proposed:
        if path not in loaded:
            continue
        if names[path] in stopped:
            if path not in places:
                unchecked.add(path)
        elif path not in used:
            unchecked.add(path)
    result.update({"status": "failed" if failures else "ok", "modules": int(raw.get("imported", 0)),
                   "failures": failures, "missing": missing, "blocked": blocked, "unchecked": sorted(unchecked)})


def new_failures(before: dict, after: dict) -> list:
    """Failures of `after` that `before` (the unchanged project) does not have: what the change caused.

    A module that stopped loading because of a package that was not missing before counts too (a misspelt
    name in an import line looks exactly like a package that is not installed); only when `before` is a check
    that was done. When `before` was skipped, every failure of `after` is returned: the program does not load
    with the change, whoever caused it."""
    try:
        known = {(f.get("module"), f.get("type"), f.get("message")) for f in (before or {}).get("failures", [])}
        missing = set((before or {}).get("missing", []))
        found = [f for f in (after or {}).get("failures", [])
                 if (f.get("module"), f.get("type"), f.get("message")) not in known]
        # without a finished check of the unchanged project it is not known which packages were missing before
        if (before or {}).get("status") in ("ok", "failed"):
            found += [f for f in (after or {}).get("blocked", []) if f.get("missing") not in missing]
        return found
    except (AttributeError, TypeError):
        return []


def unverified(before: dict, after: dict) -> list:
    """The changed files about which the check `after` says nothing that the change brought: those it did not
    check at all (after["unchecked"]) and those that stop at an error they had before the change already, so the
    rest of their text never ran. With `before` that was not done, every changed file with an error counts."""
    try:
        new = {id(failure) for failure in new_failures(before, after)}
        done = (before or {}).get("status") in ("ok", "failed")
        changed = set((after or {}).get("changed", []))
        old = {f.get("path") for f in (after or {}).get("failures", []) if not done or id(f) not in new}
        return sorted(set((after or {}).get("unchecked", [])) | (old & changed))
    except (AttributeError, TypeError):
        return []


# ---------------------------------------------------------------------------------------------- tests

def detect_tests(root: str, paths: list[str], python: str | None = None) -> dict:
    """Which runner the project's tests need: pytest when this Python has it, else unittest, else none."""
    result = {"runner": "", "count_files": 0, "reason": ""}
    try:
        files, conftest = [], False
        for path in paths or []:
            parts = str(path).replace("\\", "/").split("/")
            if any(part.startswith(".") or part in SKIP_DIRS - TEST_DIRS for part in parts[:-1]):
                continue
            if _is_test_file(parts[-1]):
                files.append("/".join(parts))
            elif parts[-1] == "conftest.py":
                conftest = True
        result["count_files"] = len(files)
        if not files and not conftest:
            result["reason"] = NO_TESTS
            return result
        has_pytest = _has_pytest(os.path.realpath(str(root)), python or _own_python())
        if has_pytest is None:
            result["reason"] = NO_PYTHON        # nothing is known about its packages then
            return result
        if has_pytest:
            result["runner"] = "pytest"
            return result
        plain = [path for path in files if _mentions_unittest(os.path.join(str(root), *path.split("/")))]
        if plain:
            result.update({"runner": "unittest", "count_files": len(plain)})
        else:
            result["reason"] = NO_PYTEST
    except Exception as error:      # odd paths or an unreadable folder: no tests are offered
        result.update({"runner": "", "reason": NO_TESTS, "detail": str(error)})
    return result


def _has_pytest(root: str, python: str):
    """True or False; None when that Python cannot be started at all."""
    command = [python, "-c", "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('pytest') else 1)"]
    try:
        proc = _spawn(command, root if os.path.isdir(root) else None)
    except (OSError, ValueError):
        return None
    try:
        proc.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        return False
    return proc.returncode == 0


def _mentions_unittest(filename: str) -> bool:
    try:
        with open(filename, "rb") as handle:
            return b"unittest" in handle.read(400000)
    except OSError:
        return False


FIXED_CALLS = {"approx", "date", "datetime", "time", "timedelta", "Decimal", "Fraction", "Path", "round", "list",
               "tuple", "set", "frozenset", "dict", "range", "sorted", "float", "int", "str", "abs", "len"}


def _is_fixed(node: ast.AST) -> bool:
    """True for a value written directly in the test (a number, a text, a constant in capitals, date(2026, 1, 1)):
    that side of a comparison is what the test expects."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_is_fixed(item) for item in node.elts)
    if isinstance(node, ast.Dict):
        return all(item is not None and _is_fixed(item) for item in node.keys) and all(map(_is_fixed, node.values))
    if isinstance(node, ast.UnaryOp):
        return _is_fixed(node.operand)
    if isinstance(node, ast.BinOp):
        return _is_fixed(node.left) and _is_fixed(node.right)
    if isinstance(node, ast.Name):
        return node.id.isupper()
    if isinstance(node, ast.Attribute):
        return node.attr.isupper()
    if isinstance(node, ast.Call):
        name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
        return name in FIXED_CALLS and bool(node.args or node.keywords) and all(map(_is_fixed, node.args)) \
            and all(_is_fixed(item.value) for item in node.keywords)
    return False


def _failed_part(root: str, path: str, line: int, operands: int, sources: dict):
    """(node, text) of the part of the assert at the line that pytest reports as failed; (None, "") when not found.

    `sources` keeps the asserts of the test files that were already read during one run: a file is read and
    searched once, however many of its tests failed."""
    if path not in sources:
        try:
            with tokenize.open(os.path.join(root, *path.split("/"))) as handle:
                text = handle.read()
            asserts = [node for node in ast.walk(ast.parse(text)) if isinstance(node, ast.Assert)]
            sources[path] = (asserts, text.split("\n"))
        except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
            sources[path] = ([], [])
    asserts, lines = sources[path]
    if not line:
        return None, ""
    found = None
    for node in asserts:
        if node.lineno <= line <= (getattr(node, "end_lineno", None) or node.lineno):
            found = node
    if found is None:
        return None, ""
    test = found.test
    if isinstance(test, ast.BoolOp):
        if not isinstance(test.op, ast.And) or operands > len(test.values):
            return None, ""
        test = test.values[operands - 1]
    elif operands != 1:
        return None, ""
    return test, " ".join(_segment(lines, test).split())


def _segment(lines: list, node: ast.AST) -> str:
    """The text of a node; the columns that ast gives count bytes of UTF-8."""
    try:
        first, last = node.lineno - 1, node.end_lineno - 1
        if first == last:
            return lines[first].encode("utf-8")[node.col_offset:node.end_col_offset].decode("utf-8")
        start = lines[first].encode("utf-8")[node.col_offset:].decode("utf-8")
        end = lines[last].encode("utf-8")[:node.end_col_offset].decode("utf-8")
        return "\n".join([start] + lines[first + 1:last] + [end])
    except (AttributeError, IndexError, TypeError, ValueError):
        return ""


def _expected_side(test) -> str:
    """"right" or "left" when the code of the test shows which side of the failed == is the expected value."""
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)):
        return ""
    left, right = _is_fixed(test.left), _is_fixed(test.comparators[0])
    if right and not left:
        return "right"
    if left and not right:
        return "left"
    return ""


MORE_ITEMS = re.compile(r"(Left|Right) contains (one|\d+) more items?(?:, first extra item)?: (.+)$")


def _closer_look(message: str, left: str = "", right: str = ""):
    """What the details that pytest prints below a failed == say about the difference, or None.

    Long values are printed shortened and may even look the same; the details name the place that differs.
    -> {"left", "right", "detail"}: the two differing pieces and the words that say what piece it is, from
    "At index 1 diff: A != B", from "Differing items:" with "A != B" on the next line, or from the first pair
    of lines marked "+" (the left side) and "-" (the right side);
    or {"more", "count", "item"} from "Left contains one more item: A" (lists of different length)."""
    lines = [line.strip() for line in message.splitlines()[1:]]
    plus = minus = None
    marked = {"+": 0, "-": 0}
    for index, line in enumerate(lines):
        found = re.match(r"At index (\d+) diff: (.+)$", line)
        sides = _sides(found.group(2), " != ") if found else None
        if sides:
            position = int(found.group(1)) + 1
            return {"left": sides[0], "right": sides[1], "detail": " (%d. položka seznamu)" % position}
        if line == "Differing items:" and index + 1 < len(lines):
            sides = _sides(lines[index + 1], " != ")
            if sides:
                return {"left": sides[0], "right": sides[1], "detail": " (položka slovníku, která se liší)"}
        found = MORE_ITEMS.match(line)
        if found:
            count = 1 if found.group(2) == "one" else int(found.group(2))
            return {"more": found.group(1).lower(), "count": count, "item": found.group(3)}
        if line.startswith("+ ") and not line[2:].lstrip().startswith("where "):
            marked["+"] += 1
            plus = line[2:] if plus is None else plus
        elif line.startswith("- "):
            marked["-"] += 1
            minus = line[2:] if minus is None else minus
    if plus is None or minus is None or (repr(plus), repr(minus)) == (left, right):
        return None
    # one line on each side and nothing left out: these are the two whole texts, only printed shortened above
    whole = marked == {"+": 1, "-": 1} and not any(line.startswith("Skipping ") for line in lines)
    # otherwise the lines show only the piece of a long text around the difference
    return {"left": repr(plus), "right": repr(minus),
            "detail": "" if whole else " (část delšího textu, ve které se liší)"}


def _split_error(text: str):
    """("TypeError", "message") from "TypeError: message"; pytest prints a failed assert without the type."""
    text = text.strip("\n")
    if text.strip().startswith("assert "):
        return "AssertionError", text.strip()
    found = re.match(r"\s*([A-Za-z_][\w.]*)(?:: ?(.*))?$", text, re.S)
    if found and (found.group(2) is not None or "\n" not in text):
        return found.group(1).rsplit(".", 1)[-1], (found.group(2) or "").strip()
    return "", text.strip()


def _failure(root: str, test: str, test_id: str, path: str, def_line: int, frames: list, type_name: str,
             message: str, load: bool, sources: dict) -> dict:
    inside = [frame for frame in frames if frame[0]]
    if not path:
        path = next((frame[0] for frame in inside if _is_test_path(frame[0])), "")
    own = [frame for frame in inside if frame[0] == path]
    line = own[-1][1] if own else def_line
    # the file of the test is a test whatever its name (the project may collect tests by its own pattern)
    program = [frame for frame in inside if frame[0] != path and not _is_test_path(frame[0])]
    if load:
        kind = "load"
    elif type_name in ("AssertionError", "Failed") and (not inside or inside[-1] not in program):
        kind = "expectation"        # "Failed" is what pytest.raises and pytest.fail report
    else:
        kind = "crash"
    place = {"path": program[-1][0], "line": program[-1][1]} if program and kind != "expectation" else None
    expected = actual = left = right = None
    text = explain_error(type_name, message)
    if type_name == "AssertionError" and kind == "crash":
        text = _program_error(type_name, message)
    elif type_name == "AssertionError":
        form = _assert_form(message)
        if form:
            node, source = (None, "")
            # only when the failed comparison stands on that line of the test itself: a comparison inside a helper
            # that the line calls has its own sides
            if form["style"] == "pytest" and inside and inside[-1] == (path, line):
                node, source = _failed_part(root, path, line, form["operands"], sources)
            side = _expected_side(node) if form["form"] == "==" else ""
            # the fields keep the whole values as they were printed; the sentence may speak about a piece of them
            if side:
                expected, actual = (form["right"], form["left"]) if side == "right" else (form["left"], form["right"])
            if form["right"]:
                left, right = form["left"], form["right"]
            if form["form"] == "==" and form["style"] == "pytest" \
                    and (form["left"] == form["right"] or "..." in form["left"] + form["right"]):
                form = dict(form, **(_closer_look(message, form["left"], form["right"]) or {}))
            text = _form_sentence(form, side, source)
    return {"test": test, "id": test_id, "path": path, "line": line, "kind": kind, "place": place,
            "type": type_name, "message": message[:600], "text": text, "expected": expected, "actual": actual,
            "left": left, "right": right}


PYTEST_FRAME = re.compile(r"^(\S[^\n]*?\.pyw?):(\d+): in ", re.M)
# an error raised while another one was being handled: the last one is the one that stopped the test
CHAINED = re.compile(r"^(?:During handling of the above exception, another exception occurred:"
                     r"|The above exception was the direct cause of the following exception:)\s*$", re.M)


def _pytest_failure(root: str, case: ElementTree.Element, problem: ElementTree.Element, sources: dict) -> dict:
    text = CHAINED.split(problem.text or "")[-1]
    path = (case.get("file") or "").replace("\\", "/")
    name = case.get("name") or ""
    classname = case.get("classname") or ""
    load = problem.tag == "error" and (problem.get("message") == "collection failure" or not classname)
    def_line = int(case.get("line")) + 1 if (case.get("line") or "").isdigit() else 0
    frames = [(_relative(root, found.group(1)), int(found.group(2))) for found in PYTEST_FRAME.finditer(text)]
    lines = [line[1:] for line in text.split("\n") if line == "E" or line.startswith("E ")]
    # the error itself is indented by three spaces; a quoted piece of code (SyntaxError) is indented more
    start = next((index for index, line in enumerate(lines) if re.match(r"   [A-Za-z_][\w.]*(: |$)|   assert ", line)),
                 0)
    for line in lines[:start]:
        found = re.match(r'\s+File "(.+)", line (\d+)', line)
        if found:
            frames.append((_relative(root, found.group(1)), int(found.group(2))))
    body = "\n".join(line[3:] if line.startswith("   ") else line.strip() for line in lines[start:])
    type_name, message = _split_error(body or problem.get("message") or "")
    module = path[:-3].replace("/", ".") if path.endswith(".py") else ""
    inner = classname[len(module) + 1:] if module and classname.startswith(module + ".") else ""
    test_id = "::".join([path] + [part for part in inner.split(".") if part] + [name]) if path and not load else path
    failure = _failure(root, name, test_id or name, path, def_line, frames, type_name, message, load, sources)
    if not type_name and message.startswith("[XPASS(strict)]"):
        # nothing stopped here: the test is marked as one that fails, and it passed
        failure.update({"kind": "expectation", "type": "XPASS", "place": None,
                        "text": "Test je označený jako neprocházející, a prošel."})
    return failure


def _bare_failure(test: str, path: str, message: str) -> dict:
    """A failure of which only the name and the printed message are known."""
    return {"test": test, "id": test, "path": path, "line": 0, "kind": "crash", "place": None, "type": "",
            "message": message[:600], "text": _cut(message, 160), "expected": None, "actual": None, "left": None,
            "right": None}


def _parse_junit(root: str, xml_path: str):
    """Counts and failures from the result file of pytest; None when the file is missing or incomplete."""
    try:
        tree = ElementTree.parse(xml_path)
    except (ElementTree.ParseError, OSError, ValueError):
        return None
    passed = failed = skipped = total = 0
    failures, sources, failed_cases = [], {}, set()
    for case in tree.getroot().iter("testcase"):
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is not None:
            # a test that failed and whose clean-up failed too is written twice: it is one test that did not pass
            key = (case.get("file"), case.get("classname"), case.get("name"))
            if key in failed_cases:
                continue
            failed_cases.add(key)
        total += 1
        if problem is not None:
            failed += 1
            try:
                failures.append(_pytest_failure(root, case, problem, sources))
            except Exception:       # one record that cannot be read must not hide the rest of the result
                failures.append(_bare_failure(case.get("name") or "", (case.get("file") or "").replace("\\", "/"),
                                              problem.get("message") or ""))
        elif case.find("skipped") is not None:
            skipped += 1
        else:
            passed += 1
    return {"passed": passed, "failed": failed, "skipped": skipped, "total": total, "failures": failures}


UNITTEST_BLOCK = re.compile(r"^={20,}\n(ERROR|FAIL): (\S+) \(([^)\n]*)\)[^\n]*\n(?:[^\n]*\n)?-{20,}\n(.*?)"
                            r"(?=^={20,}\n|^-{20,}\nRan )", re.M | re.S)
UNITTEST_FRAME = re.compile(r'^\s+File "(.+?)", line (\d+), in ', re.M)


def _parse_unittest(root: str, output: str):
    """Counts and failures from the text that "python -m unittest -v" prints; None when it did not finish."""
    # the last ones: a test may print the same words itself
    ran = None
    for ran in re.finditer(r"^Ran (\d+) tests? in ", output, re.M):
        pass
    final = re.search(r"^(OK|FAILED|NO TESTS RAN)(?: \((.*)\))?\s*$", output[ran.end():], re.M) if ran else None
    if not ran or not final:
        return None
    counts = {name.strip(): int(value) for name, value in re.findall(r"([a-z ]+)=(\d+)", final.group(2) or "")}
    total = int(ran.group(1))
    failed = counts.get("failures", 0) + counts.get("errors", 0) + counts.get("unexpected successes", 0)
    skipped = counts.get("skipped", 0) + counts.get("expected failures", 0)
    failures, sources = [], {}
    for found in UNITTEST_BLOCK.finditer(output):
        try:
            failures.append(_unittest_failure(root, found, sources))
        except Exception:       # one record that cannot be read must not hide the rest of the result
            failures.append(_bare_failure(found.group(2), "", found.group(4).strip().split("\n")[-1]))
    return {"passed": max(0, total - failed - skipped), "failed": failed, "skipped": skipped, "total": total,
            "failures": failures}


def _unittest_failure(root: str, found: re.Match, sources: dict) -> dict:
    name, owner, body = found.group(2), found.group(3), found.group(4)
    load = "_FailedTest" in owner or "_ErrorHolder" in owner
    last = body.rfind("Traceback (most recent call last):")
    trace = body[last:] if last >= 0 else body
    frames = [(_relative(root, frame.group(1)), int(frame.group(2))) for frame in UNITTEST_FRAME.finditer(trace)]
    lines = trace.split("\n")[1:] if last >= 0 else trace.split("\n")
    start = next((index for index, line in enumerate(lines) if line and not line[0].isspace()), len(lines))
    type_name, message = _split_error("\n".join(lines[start:]).strip())
    failure = _failure(root, name, name, "", 0, frames, type_name, message, load, sources)
    # the same form as with pytest (file::Class::test), so that one failed test can be chosen for the next run
    owners = [part for part in owner.split(".") if part]
    if owners and owners[-1] == name:
        owners.pop()        # newer versions of Python print the name of the test after the class
    if load:
        failure["id"] = failure["path"] or name
    elif name in ("setUpModule", "tearDownModule") and failure["path"]:
        failure["id"] = failure["path"]     # not a test: what can be run again is the file
    elif name in ("setUpClass", "tearDownClass") and failure["path"] and owners:
        failure["id"] = "::".join([failure["path"], owners[-1]])
    elif failure["path"] and owners:
        failure["id"] = "::".join([failure["path"], owners[-1], name])
    elif owners:
        failure["id"] = ".".join(owners + [name])
    return failure


def group_failures(failures: list) -> list:
    """Failures with the same cause as one finding: five tests that stop on one line read as one item."""
    groups, index = [], {}
    for failure in failures or []:
        try:
            place = failure.get("place")
            where = (place["path"], place["line"]) if place else ("", failure.get("path"), failure.get("line"))
            key = (failure.get("kind"), where, failure.get("type"), failure.get("text"))
            if key not in index:
                index[key] = {"place": dict(place) if place else None, "type": failure.get("type", ""),
                              "text": failure.get("text", ""), "kind": failure.get("kind", ""), "tests": []}
                groups.append(index[key])
            index[key]["tests"].append(failure.get("test", ""))
        except (AttributeError, KeyError, TypeError):
            continue
    return groups


def _at(path: str, line: int) -> str:
    return "%s ř. %d" % (path, line) if line else path


def _where(failure: dict) -> str:
    place = failure.get("place") or failure
    return _at(str(place.get("path") or ""), place.get("line") or 0)


def _names(tests: list, limit: int = 3) -> str:
    if len(tests) <= limit:
        return ", ".join(tests)
    rest = len(tests) - limit
    return "%s a %d %s" % (", ".join(tests[:limit]), rest, plural(rest, "další", "další", "dalších"))


def _whole(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def summarize(passed: int, failed: int, skipped: int, total: int, failures: list) -> str:
    """One Czech sentence about a finished run of tests."""
    def tests(count: int) -> str:
        return plural(count, "test", "testy", "testů")

    def more(count: int) -> str:
        if count == 1:
            return "1 další test"
        return "%s %d %s" % (plural(count, "", "další", "dalších"), count, tests(count))

    passed, failed, skipped, total = (_whole(value) for value in (passed, failed, skipped, total))
    failures = [failure for failure in (failures if isinstance(failures, (list, tuple)) else []) if
                isinstance(failure, dict)]
    if not failed:
        if not total:
            return "Žádný test se nespustil."
        skipped_part = "%d %s" % (skipped, plural(skipped, "byl přeskočen", "byly přeskočeny", "bylo přeskočeno"))
        if not passed:
            return "Žádný test neproběhl; %s." % skipped_part
        text = "%d %s %s" % (passed, tests(passed), plural(passed, "prošel", "prošly", "prošlo"))
        return text + (", %s." % skipped_part if skipped else ".")
    places = {_where(failure) for failure in failures} - {""}
    loads = [failure for failure in failures if failure.get("kind") == "load"]
    if loads:
        count = len(loads)
        spots = {_where(failure) for failure in loads} - {""}
        text = "%d %s s testy se %s" % (count, plural(count, "soubor", "soubory", "souborů"),
                                        plural(count, "nenačetl", "nenačetly", "nenačetlo"))
        if spots:
            text += ": chyba na %s" % spots.pop() if len(spots) == 1 else ": chyby na %d místech" % len(spots)
        rest = failed - count
        # pytest stops when a file of tests does not load: saying only "1 file" would hide that nothing was tested
        if total <= count:
            text += "; žádný test se nespustil"
        elif rest > 0:
            text += "; %s %s" % (more(rest), plural(rest, "neprošel", "neprošly", "neprošlo"))
        elif passed > 0:
            text += "; %s %s" % (more(passed), plural(passed, "prošel", "prošly", "prošlo"))
        return text + "."
    expectations = [failure for failure in failures if failure.get("kind") == "expectation"]
    if len(expectations) == failed and failures:
        head = "%d %s %s jiný výsledek" % (failed, tests(failed), plural(failed, "čekal", "čekaly", "čekalo"))
        if failed == 1:
            name, where = str(failures[0].get("test") or ""), _where(failures[0])
            return head + (": " + name if name else "") + (" (%s)" % where if where else "") + "."
        return "%s: %s." % (head, _names([str(failure.get("test") or "") for failure in failures]))
    verb = plural(failed, "neprošel", "neprošly", "neprošlo")
    head = "%d z %d testů %s" % (failed, total, verb) if failed < total else "%d %s %s" % (failed, tests(failed), verb)
    if not failures:
        return head + "."
    if expectations:
        crashes, waits = failed - len(expectations), len(expectations)
        return "%s: %d končí chybou, %d %s jiný výsledek." % (head, crashes, waits,
                                                             plural(waits, "čekal", "čekaly", "čekalo"))
    if len(places) == 1:
        return "%s: %skončí chybou na %s." % (head, "všechny " if failed > 1 else "", places.pop())
    if not places:
        return head + "."
    return "%s: končí chybou na %d místech." % (head, len(places))


# marks of finished tests; without "-q" (settings of the project may take it back) the file name stands before them
PROGRESS_LINE = re.compile(r"^(?:\S+\.py )?([.FEsxX]+)\s*(?:\[\s*(\d+)/(\d+)\]|\[\s*\d+%\])?\s*$")
# one line per test, when the project's settings ask pytest for the long form
VERBOSE_LINE = re.compile(r"^\S+::\S.*? (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)(?: \(.*\))?\s*"
                          r"(?:\[\s*(\d+)/(\d+)\]|\[\s*\d+%\])?\s*$")
UNITTEST_MARK = re.compile(r"(?: \.\.\. |^)(ok|FAIL|ERROR|expected failure|unexpected success)\s*$"
                           r"| \.\.\. (skipped)\b")
# the last line of a run: the results are complete once it is printed
PYTEST_FINAL = re.compile(r"^(?:=+ )?(?:no tests ran|\d+ [a-z]+(?:, \d+ [a-z]+)*) in \d[\d.]*s(?: \([\d:]+\))?(?: =+)?"
                          r"[ \t]*$", re.M)
# pytest that is set to stop after the first failures (-x, --maxfail) says so
STOPPED = re.compile(r"^!+ stopping after (\d+) failures? !+\s*$", re.M)
# unittest is started through this text: a mark that nothing else can print tells when its results are complete
# (a test may print "Ran 3 tests ... OK" itself). Runs in the project's Python: plain syntax only.
UNITTEST_BOOT = """import os, sys, unittest
marker = sys.argv.pop(1)
sys.argv[0] = "python -m unittest"
try:
    unittest.main(module=None)
finally:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    try:
        os.write(2, ("\\n" + marker + "\\n").encode("ascii"))
    except Exception:
        pass
"""
# how long the tests' Python may take to end by itself after the results are known
LINGER = 20.0


class _Live:
    """Counts finished tests in the output as it arrives; the final numbers come from the result itself."""

    def __init__(self, runner: str) -> None:
        self.pytest = runner == "pytest"
        self.counts = {"passed": 0, "failed": 0, "skipped": 0, "total": 0}
        self.rest = ""          # the unfinished last line
        self.over = False       # the details of failures follow: nothing more to count

    def feed(self, text: str) -> dict:
        lines = (self.rest + text).split("\n")
        self.rest = lines.pop()
        for line in lines:
            self._count(line, self.counts)
        shown = dict(self.counts)
        if self.pytest and self.rest:
            # pytest prints one mark per test and ends the line later
            self._count(self.rest, shown, whole=False)
        return shown

    def _count(self, line: str, counts: dict, whole: bool = True) -> None:
        if self.over:
            return
        if line.startswith("====="):
            # only a whole line tells the first line of the run from the headline of the details
            self.over = whole and "test session starts" not in line
        elif self.pytest:
            found = PROGRESS_LINE.match(line)
            marks = found.group(1) if found else ""
            if not found:
                found = VERBOSE_LINE.match(line)
                marks = {"PASSED": ".", "XPASS": ".", "SKIPPED": "s", "XFAIL": "s"}.get(found.group(1), "F") \
                    if found else ""
            counts["passed"] += marks.count(".") + marks.count("X")
            counts["failed"] += marks.count("F") + marks.count("E")
            counts["skipped"] += marks.count("s") + marks.count("x")
            if found and found.group(3):
                counts["total"] = int(found.group(3))
        else:
            found = UNITTEST_MARK.search(line)
            if found:
                mark = found.group(1) or found.group(2)
                key = "passed" if mark == "ok" else "skipped" if mark in ("skipped", "expected failure") else "failed"
                counts[key] += 1


def _unittest_start(root: str) -> list:
    """Arguments of "unittest discover": tests in a folder that is not a package need it as the start folder."""
    loose, packaged = set(), 0
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and name not in SKIP_DIRS - TEST_DIRS)
        tests = [name for name in names if name.startswith("test") and name.endswith(".py")]
        if not any(_mentions_unittest(os.path.join(folder, name)) for name in tests):
            continue
        relative = os.path.relpath(folder, root)
        parts = [] if relative == "." else relative.split(os.sep)
        inits = [os.path.join(root, *(parts[:count + 1] + ["__init__.py"])) for count in range(len(parts))]
        if all(os.path.isfile(name) for name in inits):
            packaged += 1
        else:
            loose.add(relative)
    return ["-s", loose.pop()] if len(loose) == 1 and not packaged else []


def _unittest_name(item: str) -> str:
    """The dotted name unittest takes, from "tests/test_x.py::Class::test_name" or a path of a file."""
    path, _, rest = item.replace("\\", "/").partition("::")
    if not path.endswith(".py"):
        return item
    parts = [part for part in path[:-3].split("/") if part not in ("", ".")]
    parts += [part for part in rest.split("::") if part]
    return ".".join(parts) if all(_is_name(part) for part in parts) else item


class TestRun:
    """One run of the project's tests in a background thread; state() can be asked at any time."""

    __test__ = False    # the name starts with "Test": pytest must not take this class for a test

    def __init__(self, root: str, runner: str, select: list[str] | None = None, timeout: float = 600.0,
                 python: str | None = None) -> None:
        self.runner = runner
        asked = bool(select)
        if isinstance(select, str):
            select = [select]
        elif not isinstance(select, (list, tuple)):
            select = []
        # an item that starts with "-" would be read as an option of the runner
        self.select = [item.strip() for item in select
                       if isinstance(item, str) and item.strip() and not item.strip().startswith("-")]
        self._nothing_selected = asked and not self.select      # running everything instead would mislead
        self.root = os.path.realpath(str(root)) if root else ""     # an empty path is not the editor's own folder
        try:
            self.timeout = float(timeout)
        except (TypeError, ValueError):
            self.timeout = 600.0
        if not self.timeout > 0:
            self.timeout = 600.0
        self.python = python or _own_python()
        self._marker = "MAPA" + uuid.uuid4().hex
        self._xml = ""
        self._lock = threading.Lock()
        self._known = threading.Event()     # the final state is known
        self._thread = None
        self._proc = None
        self._cancelled = False
        self._timed_out = False
        self._started = None
        self._ended = None
        self._result = {"state": "running", "seconds": 0.0, "passed": 0, "failed": 0, "skipped": 0, "total": 0,
                        "failures": [], "groups": [], "summary": "", "message": "", "stopped": 0}

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                return
            self._started = time.monotonic()
            self._thread = threading.Thread(target=self._run, name="mapa-kodu-tests", daemon=True)
        # the thread dies with the editor without cleaning up: the tests must not go on running after it
        atexit.register(self._at_exit)
        self._thread.start()

    def _at_exit(self) -> None:
        self.cancel()
        self._remove_result_file()

    def _remove_result_file(self) -> None:
        with self._lock:
            path, self._xml = self._xml, ""
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def cancel(self) -> None:
        """Stops the tests with everything they started; a run that is not finished becomes "cancelled"."""
        with self._lock:
            self._cancelled = True
            proc = self._proc
        if proc is not None:
            _kill_tree(proc)

    def join(self, timeout: float | None = None) -> bool:
        """Waits for the final state of the run; True when it is known."""
        if self._thread is None:
            return False
        return self._known.wait(timeout)

    def wait(self, timeout: float | None = None) -> bool:
        """Waits until the Python of the tests has ended too (it may take a while after the results are known)."""
        thread = self._thread
        if thread is None:
            return False
        thread.join(timeout)
        return not thread.is_alive()

    def state(self) -> dict:
        with self._lock:
            result = dict(self._result)
            result["failures"] = list(result["failures"])
            result["groups"] = list(result["groups"])
            if self._started is not None:
                result["seconds"] = round((self._ended or time.monotonic()) - self._started, 2)
        if result["state"] == "running":
            done = result["passed"] + result["failed"] + result["skipped"]
            result["summary"] = "Testy běží, hotovo %d z %d." % (done, result["total"]) if result["total"] \
                else "Testy běží, hotovo %d." % done
        return result

    # ------------------------------------------------------------------ the thread

    def _run(self) -> None:
        try:
            outcome = self._execute()
        except Exception as error:      # the thread always leaves a final state behind
            outcome = self._error("Testy se nepodařilo spustit.", str(error))
        self._publish(outcome)
        with self._lock:
            self._proc = None
        atexit.unregister(self._at_exit)

    def _publish(self, outcome: dict) -> None:
        """The first final state stays: what happens to the process afterwards does not change the results."""
        with self._lock:
            if not self._known.is_set():
                self._ended = time.monotonic()
                self._result.update(outcome)
                self._known.set()

    @staticmethod
    def _error(message: str, detail: str = "") -> dict:
        return {"state": "error", "message": message, "summary": message, "detail": detail}

    def _command(self, xml_path: str) -> list:
        if self.runner == "pytest":
            return [self.python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short",
                    "-o", "junit_family=xunit1", "-o", "console_output_style=count",
                    "--rootdir=" + self.root, "--junitxml=" + xml_path] + self.select
        start = [self.python, "-c", UNITTEST_BOOT, self._marker]
        if self.select:
            return start + ["-v"] + [_unittest_name(item) for item in self.select]
        return start + ["discover", "-v"] + _unittest_start(self.root)

    def _expire(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._timed_out = True
        _kill_tree(proc)

    def _execute(self) -> dict:
        if self.runner not in ("pytest", "unittest"):
            return self._error(NO_TESTS)
        if self._nothing_selected:
            return self._error("Vybrané testy se nenašly.")
        if not self.root or not os.path.isdir(self.root):
            return self._error(NO_FOLDER)
        xml_path = ""
        if self.runner == "pytest":
            handle, xml_path = tempfile.mkstemp(prefix="mapa_kodu_tests_", suffix=".xml")
            os.close(handle)
            with self._lock:
                self._xml = xml_path
        try:
            return self._watch(xml_path)
        finally:
            with self._lock:
                proc = self._proc
            if proc is not None and proc.poll() is None:
                _kill_tree(proc)        # an error on the way must not leave the tests running
            self._remove_result_file()

    def _watch(self, xml_path: str) -> dict:
        cancelled = {"state": "cancelled", "summary": "Testy byly zastaveny.", "message": ""}
        with self._lock:
            if self._cancelled:
                return cancelled
        try:
            proc = _spawn(self._command(xml_path), self.root)
        except (OSError, ValueError) as error:
            return self._error(NO_PYTHON + " Testy se nespustily.", str(error))
        with self._lock:
            self._proc = proc
            stop_now = self._cancelled
        if stop_now:
            _kill_tree(proc)
        timers = [threading.Timer(self.timeout, self._expire, [proc])]
        timers[0].daemon = True
        timers[0].start()
        chunks, recent = [], ""
        live = _Live(self.runner)
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        final = PYTEST_FINAL if self.runner == "pytest" else re.compile("^" + self._marker + "$", re.M)
        try:
            while True:
                data = os.read(proc.stdout.fileno(), 65536)
                if not data:
                    break
                chunks.append(data)
                if self._known.is_set():
                    continue
                text = ANSI.sub("", decoder.decode(data).replace("\r", ""))
                counts = live.feed(text)
                with self._lock:
                    if not self._known.is_set():
                        self._result.update(counts)
                recent = (recent + text)[-600:]
                if final.search(recent) and self._early(xml_path, chunks):
                    # the Python of the tests may need seconds to end (windows, threads); nobody has to wait for it
                    timers.append(threading.Timer(LINGER, _kill_tree, [proc]))
                    timers[-1].daemon = True
                    timers[-1].start()
        except OSError:
            pass
        finally:
            for timer in timers:
                timer.cancel()
        try:
            code = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            code = -1
        proc.stdout.close()
        output = _decode(b"".join(chunks)).replace(self._marker, "")
        with self._lock:
            was_cancelled, timed_out = self._cancelled, self._timed_out
        if was_cancelled:
            return cancelled
        if timed_out:
            return self._error("Testy běžely déle než %s s a byly zastaveny." % _number(self.timeout))
        return self._finish(code, output, xml_path)

    def _early(self, xml_path: str, chunks: list) -> bool:
        """Publishes the results as soon as the runner has printed its last line; False when they are not there."""
        with self._lock:
            if self._cancelled or self._timed_out:
                return False
        output = _decode(b"".join(chunks))
        if self.runner == "pytest":
            counts = _parse_junit(self.root, xml_path)
        else:
            counts = _parse_unittest(self.root, output)
        # a run without tests ends with a message that is printed after the last line: the end decides
        if not counts or not counts["total"]:
            return False
        self._publish(self._done(counts, output))
        self._remove_result_file()      # it is read: nothing of it stays behind if the editor ends now
        return True

    def _done(self, counts: dict, output: str) -> dict:
        summary = summarize(counts["passed"], counts["failed"], counts["skipped"], counts["total"], counts["failures"])
        found = STOPPED.search(output) if self.runner == "pytest" else None
        stopped = int(found.group(1)) if found else 0
        if stopped:
            # the numbers are only those of the tests that ran: without this they would read as the whole result
            after = "prvním neúspěšném testu" if stopped == 1 else "%d neúspěšných testech" % stopped
            summary += " Po %s se běh zastavil (nastavení projektu); další testy se nespouštěly." % after
        counts.update({"state": "done", "message": "", "groups": group_failures(counts["failures"]),
                       "summary": summary, "stopped": stopped})
        return counts

    def _finish(self, code: int, output: str, xml_path: str) -> dict:
        tail = "\n".join(output.strip().split("\n")[-15:])
        if self.runner == "pytest":
            if re.search(r"No module named '?pytest'?\s*$", output, re.M):
                return self._error(NO_PYTEST, tail)
            if code == 4:
                found = re.search(r"^ERROR: (?:not found|file or directory not found): (.+)$", output, re.M)
                if found:
                    return self._error("Vybraný test se nenašel: %s." % _relative_id(self.root, found.group(1)), tail)
                return self._error("Testy se nepodařilo spustit.", tail)
            # the result file is written in one piece at the end: when it reads, it holds everything that ran
            counts = _parse_junit(self.root, xml_path)
            if counts is not None and not counts["total"] and code not in (0, 1, 2, 5):
                counts = None
        else:
            counts = _parse_unittest(self.root, output)
        if counts is None:
            if code not in (0, 1, 2, 3, 4, 5):
                return self._error("Testy skončily předčasně: Python se při nich ukončil.", tail)
            return self._error("Testy se nepodařilo spustit.", tail)
        return self._done(counts, output)


def _relative_id(root: str, node: str) -> str:
    path, separator, rest = node.strip().partition("::")
    return (_relative(root, path) or path) + separator + rest
