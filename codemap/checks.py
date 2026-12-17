"""Checks of a file before it is saved: the goal is to stop an edit that breaks the file as a whole
(unclosed bracket, wrong indentation) and to say so in plain words."""
from __future__ import annotations

import ast
import json
import re
from xml.parsers import expat

from . import braces
from .languages import language_of

# (pattern in the message of Python, plain explanation)
PYTHON_MESSAGES = [
    (r"expected an indented block", "Za řádkem, který končí dvojtečkou, musí následovat odsazený řádek."),
    (r"unexpected indent", "Řádek je odsazený víc, než má být. Odsazení musí odpovídat okolním řádkům."),
    (r"unindent does not match", "Odsazení řádku neodpovídá žádné předchozí úrovni (počet mezer na začátku)."),
    (r"inconsistent use of tabs", "V odsazení se míchají tabulátory a mezery."),
    (r"'(.)' was never closed", "Závorka {0} není uzavřená."),
    (r"unmatched '(.)'", "Závorka {0} nemá otevírací protějšek."),
    (r"closing parenthesis '(.)' does not match opening parenthesis '(.)'",
     "Závorka {0} neodpovídá otevírací závorce {1}."),
    (r"unterminated string literal|EOL while scanning string", "Text v uvozovkách není na řádku ukončený."),
    (r"unterminated triple-quoted string", "Text ve trojitých uvozovkách není ukončený."),
    (r"expected ':'", "Na konci řádku chybí dvojtečka."),
    (r"forgot a comma", "Neplatný zápis – pravděpodobně chybí čárka mezi položkami."),
    (r"invalid decimal literal|invalid number", "Neplatně zapsané číslo."),
    (r"cannot assign to|can't assign to", "Vlevo od znaku = musí být název, do kterého se hodnota ukládá."),
    (r"Missing parentheses in call", "Volání funkce musí mít závorky, například print(\"text\")."),
    (r"invalid character", "Řádek obsahuje znak, který do kódu nepatří (například typografické uvozovky)."),
    (r"f-string", "Chyba v textu se složenými závorkami (f-string)."),
    (r"unexpected EOF", "Soubor končí uprostřed nedokončeného zápisu (chybí závorka nebo uvozovky)."),
    (r"invalid syntax|unexpected character", "Neplatný zápis. Zkontrolujte závorky, uvozovky, čárky a dvojtečky."),
]


def problem(line: int, message: str, detail: str = "", column: int = 0, severity: str = "error") -> dict:
    return {"line": max(1, int(line or 1)), "column": int(column or 0), "message": message, "detail": detail,
            "severity": severity}


def python_message(original: str) -> str:
    for pattern, text in PYTHON_MESSAGES:
        found = re.search(pattern, original)
        if found:
            return text.format(*found.groups())
    return "Neplatný zápis."


def check_python(text: str) -> list:
    try:
        ast.parse(text)
    except SyntaxError as error:
        return [problem(error.lineno or 1, python_message(error.msg or ""), error.msg or "", error.offset or 0)]
    except (ValueError, RecursionError) as error:
        return [problem(1, "Soubor se nepodařilo zkontrolovat.", str(error))]
    return []


def check_json(text: str) -> list:
    try:
        json.loads(text)
    except json.JSONDecodeError as error:
        return [problem(error.lineno, "Neplatný zápis JSON (chybí čárka, uvozovky nebo závorka).", error.msg,
                        error.colno)]
    return []


def check_xml(text: str) -> list:
    parser = expat.ParserCreate()
    try:
        parser.Parse(text.encode("utf-8"), True)
    except expat.ExpatError as error:
        return [problem(error.lineno, "Neplatný zápis XML (neuzavřená nebo překřížená značka).",
                        expat.ErrorString(error.code) or "", error.offset)]
    return []


def check(path: str, text: str) -> list:
    """Problems that should stop saving `text` as the file `path`."""
    lang = language_of(path)
    if lang == "python":
        return check_python(text)
    if lang == "json":
        return check_json(text)
    if lang == "xml" and not path.lower().endswith(".svg"):
        return check_xml(text)
    if lang in braces.SPECS or lang == "css":
        return [problem(line, message) for line, message in braces.bracket_problems(text, lang)][:5]
    return []
