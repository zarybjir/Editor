"""Checks of a file before it is saved: the goal is to stop an edit that breaks the file as a whole
(unclosed bracket, wrong indentation) and to say so in plain words.

For Python the sentence names the cause when the cause can be shown: a candidate correction (the number without
the space, the comma between two texts, the colon at the end) is applied to a copy and the copy is parsed again.
Only a correction after which the error is gone gives its specific sentence; otherwise the message of Python is
translated as it is. The original message always stays in "detail"."""
from __future__ import annotations

import ast
import bisect
import difflib
import io
import json
import keyword
import re
import threading
import tokenize
import warnings
from collections import Counter
from contextlib import contextmanager
from functools import reduce
from math import gcd
from xml.parsers import expat

from . import braces
from .languages import language_of

# (pattern in the message of Python, plain explanation); the first match wins
PYTHON_MESSAGES = [
    (r"expected an indented block after .* on line (\d+)",
     "Za řádkem {0}, který končí dvojtečkou, musí následovat odsazený řádek."),
    (r"expected an indented block", "Za řádkem, který končí dvojtečkou, musí následovat odsazený řádek."),
    (r"unexpected indent", "Řádek je odsazený víc, než má být. Odsazení musí odpovídat okolním řádkům."),
    (r"unindent does not match", "Odsazení řádku neodpovídá žádné předchozí úrovni (počet mezer na začátku)."),
    (r"inconsistent use of tabs", "V odsazení se míchají tabulátory a mezery."),
    (r"'(.)' was never closed", "Závorka {0} není uzavřená."),
    (r"unmatched '(.)'", "Závorka {0} nemá otevírací protějšek."),
    (r"closing parenthesis '(.)' does not match opening parenthesis '(.)'",
     "Závorka {0} neodpovídá otevírací závorce {1}."),
    (r"unterminated triple-quoted|EOF while scanning triple-quoted", "Text ve trojitých uvozovkách není ukončený."),
    (r"unterminated (\w-)?string literal|EOL while scanning string", "Text v uvozovkách není na řádku ukončený."),
    (r"':' expected after dictionary key", "Za klíčem ve složených závorkách chybí dvojtečka a hodnota."),
    (r"expected ':'", "Na vyznačeném místě kód čeká dvojtečku."),
    (r"Generator expression must be parenthesized",
     "Výraz s „for“ uvnitř závorek musí být celý v závorkách. Často to znamená čárku navíc (například v čísle "
     "20,000)."),
    (r"positional argument follows keyword argument",
     "Hodnota bez názvu nesmí v závorkách stát za hodnotou s názvem (název=hodnota). Často to znamená čárku navíc "
     "(například v čísle 20,000)."),
    (r"keyword argument repeated: (\w+)", "Hodnota s názvem {0} je v závorkách dvakrát."),
    (r"duplicate argument '(\w+)'", "Název {0} je v závorkách za názvem funkce dvakrát."),
    (r"Maybe you meant '=='", "V podmínce se porovnává dvěma znaky ==; jeden znak = ukládá hodnotu."),
    (r"forgot a comma", "Dvě hodnoty stojí hned za sebou a nic je neodděluje. Může mezi nimi chybět čárka, "
                        "znaménko (+, -) nebo uvozovka."),
    (r"leading zeros in decimal integer", "Celé číslo nesmí začínat nulou (0 a 0.5 ano, 007 ne)."),
    (r"invalid decimal literal|invalid number", "Neplatně zapsané číslo."),
    (r"cannot assign to|can't assign to", "Vlevo od znaku = musí být název, do kterého se hodnota ukládá."),
    (r"Missing parentheses in call", "Volání funkce musí mít závorky, například print(\"text\")."),
    (r"invalid non-printable character U\+([0-9A-Fa-f]+)",
     "Řádek obsahuje neviditelný znak (U+{0}), který do kódu nepatří. Bývá v textu zkopírovaném z jiného programu."),
    (r"invalid character", "Řádek obsahuje znak, který do kódu nepatří (například typografické uvozovky)."),
    (r"unicodeescape", "Zpětné lomítko má v textu zvláštní význam (\\U, \\x, \\N). V cestě k souboru se píše "
                       "zdvojeně (\\\\), nebo se před první uvozovku přidá písmeno r."),
    (r"expected 'except' or 'finally' block", "Za blokem „try“ musí následovat „except“ nebo „finally“ se stejným "
                                              "odsazením."),
    (r"'return' outside function", "Řádek s „return“ stojí mimo funkci. Podle odsazení do ní nepatří."),
    (r"'yield' outside function", "Řádek s „yield“ stojí mimo funkci. Podle odsazení do ní nepatří."),
    (r"'break' outside loop", "Řádek s „break“ stojí mimo cyklus (for, while). Podle odsazení do něj nepatří."),
    (r"'continue' not properly in loop", "Řádek s „continue“ stojí mimo cyklus (for, while). Podle odsazení do něj "
                                         "nepatří."),
    (r"f-string: expecting '\}'", "V textu se složenými závorkami (f-string) chybí uzavírací závorka }}."),
    (r"f-string", "Chyba v textu se složenými závorkami (f-string)."),
    (r"unexpected character after line continuation", "Za zpětným lomítkem na konci řádku nesmí nic následovat."),
    (r"unexpected EOF", "Soubor končí uprostřed nedokončeného zápisu (chybí závorka nebo uvozovky)."),
    (r"null bytes", "Soubor obsahuje nulový znak; není to běžný text."),
    (r"invalid syntax|unexpected character", "Neplatný zápis. Zkontrolujte závorky, uvozovky, čárky a dvojtečky."),
]

BLOCK_WORDS = ("if", "elif", "else", "for", "while", "def", "class", "try", "except", "finally", "with")
CONDITION_WORDS = ("if", "elif", "while")
# a line that starts with one of these continues a block opened by one of the words on the right
FOLLOWERS = {"else": "„if“ (nebo „for“, „while“, „try“)", "elif": "„if“", "except": "„try“", "finally": "„try“"}
CURLY_QUOTES = "„“”‘’‚«»"
ODD_SPACES = {"00A0": "nedělitelnou mezeru", "202F": "úzkou nedělitelnou mezeru", "2007": "číslicovou mezeru",
              "3000": "širokou mezeru"}
NAME_LIMIT = 30         # characters of a neighbour named in a sentence
PARSE_BUDGET = 40       # parses of corrected copies for one diagnosis; a big file with an odd error stays quick
CLOSERS = {"(": ")", "[": "]", "{": "}"}


def problem(line: int, message: str, detail: str = "", column: int = 0, severity: str = "error") -> dict:
    return {"line": max(1, int(line or 1)), "column": int(column or 0), "message": message, "detail": detail,
            "severity": severity}


def python_message(original: str) -> str:
    for pattern, text in PYTHON_MESSAGES:
        found = re.search(pattern, original)
        if found:
            return text.format(*found.groups())
    return "Neplatný zápis."


def spaces(count: int) -> str:
    """Czech count after "o": o 1 mezeru, o 3 mezery, o 7 mezer."""
    if count == 1:
        return "1 mezeru"
    if 2 <= count <= 4:
        return "%d mezery" % count
    return "%d mezer" % count


# --- a tolerant scan of Python text ------------------------------------------------------------------------------
# tokenize stops at the first thing it does not like and differs between versions of Python (f-strings); the
# diagnosis needs every token up to the error whatever the rest of the file looks like

_TOKEN = re.compile(r"""[ \t\f]*(?:
    (?P<comment>\#[^\r\n]*)
  | (?P<string>[rRbBuUfFtT]{0,2}(?:\"\"\"(?:\\.|[^\\])*?\"\"\"|'''(?:\\.|[^\\])*?'''
                                |"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'))
  | (?P<number>0[xXoObB][0-9a-fA-F_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d+)?[jJ]?|\.\d[\d_]*(?:[eE][+-]?\d+)?[jJ]?)
  | (?P<name>[^\W\d]\w*)
  | (?P<newline>\r\n|\r|\n)
  | (?P<space>\\(?:\r\n|\r|\n))
  | (?P<op>.)
)""", re.X | re.S)
_BREAK = re.compile(r"\r\n|\r|\n")


class _Token:
    __slots__ = ("kind", "text", "line", "col", "end_line", "end_col", "start", "end", "depth", "opener", "first")

    def __init__(self, kind: str, text: str, line: int, col: int, start: int):
        self.kind, self.text, self.line, self.col, self.start = kind, text, line, col, start
        self.end = start + len(text)
        self.end_line, self.end_col = line, col + len(text)
        self.depth = 0          # open brackets before the token
        self.opener = None      # the innermost bracket open before the token
        self.first = None       # the first token of the statement the token belongs to


def _scan(text: str, quiet=None) -> list:
    """Tokens that matter (no spaces, comments and line ends), each with its place, bracket depth and statement.
    `quiet`, when given, collects (start, end) of texts in quotes and comments."""
    found, stack = [], []
    line, line_start, first, fresh = 1, 0, None, True
    for match in _TOKEN.finditer(text):
        kind = match.lastgroup
        begin, value = match.start(kind), match.group(kind)
        if kind == "newline":
            line += 1
            line_start = match.end()
            fresh = fresh or not stack
            continue
        token = _Token(kind, value, line, begin - line_start, begin)
        if kind in ("string", "space"):
            breaks = list(_BREAK.finditer(value))
            if breaks:
                line += len(breaks)
                line_start = begin + breaks[-1].end()
                token.end_line, token.end_col = line, match.end() - line_start
        if quiet is not None and kind in ("string", "comment"):
            quiet.append((begin, match.end()))
        if kind in ("space", "comment") or (kind == "op" and value in " \t\f"):
            continue
        if fresh:
            first, fresh = token, False
        token.depth, token.opener, token.first = len(stack), (stack[-1] if stack else None), first
        if kind == "op":
            if value in CLOSERS:
                stack.append(token)
            elif value in ")]}" and stack and CLOSERS[stack[-1].text] == value:
                stack.pop()
        found.append(token)
    return found


def _split(text: str) -> list:
    """Lines the way Python numbers them (form feed and other separators do not start a line)."""
    return _BREAK.split(text)


def _masked(text: str, quiet: list) -> list:
    """Lines of the text with texts in quotes and comments blanked; every line keeps its length."""
    chars = list(text)
    for begin, end in quiet:
        for index in range(begin, end):
            if chars[index] not in "\r\n":
                chars[index] = " "
    return _split("".join(chars))


def _parse_error(text: str):
    """The SyntaxError of the text, None when it parses, False when it cannot be told."""
    try:
        ast.parse(text)
    except SyntaxError as error:
        return error
    except Exception:      # noqa: BLE001 - null bytes, recursion limit, memory
        return False
    return None


class _Case:
    """One text that does not parse: its error, tokens and a budget of trial parses."""

    def __init__(self, text: str, error: SyntaxError, budget: list):
        self.text, self.error, self.budget = text, error, budget
        self.message = error.msg or ""
        self.line = error.lineno or 1
        self.offset = max(0, (error.offset or 1) - 1)            # 0-based
        self.end_line = getattr(error, "end_lineno", None) or self.line
        self.end_offset = max(0, (getattr(error, "end_offset", None) or 0) - 1)
        self.quiet, self.masked = [], None
        self.tokens = _scan(text, self.quiet)
        self.on_line = [token for token in self.tokens if token.line == self.line]
        self.starts = _line_starts(text)

    def code(self, number: int) -> str:
        """The line with texts in quotes and comments blanked, same length."""
        if self.masked is None:
            self.masked = _masked(self.text, self.quiet)
        return self.masked[number - 1] if 0 < number <= len(self.masked) else ""

    def at(self, line: int, col: int) -> int:
        return self.starts[line - 1] + col if 0 < line <= len(self.starts) else len(self.text)

    def replaced(self, edits: list) -> str:
        return _replaced(self.text, edits)

    def parse(self, text: str):
        if self.budget[0] <= 0:
            return False
        self.budget[0] -= 1
        return _parse_error(text)


class _Fix:
    """A candidate cause: the sentence, where the mark belongs and the edits (start, end, replacement) that
    remove the cause."""

    def __init__(self, line: int, column: int, message: str, edits: list, upto: int, strict: bool = False):
        self.line, self.column, self.message, self.edits = line, column, message, edits
        self.upto = upto            # no error may remain up to this line
        self.strict = strict        # the corrected text must parse as a whole
        self.case = None            # the text the positions belong to


_SPACED = re.compile(r"(?<![\w.])\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?![\w])")
_COMMAED = re.compile(r"(?<![\w.,])\d+(?:,\d+)+(?![\w.])")


def _nearest(matches: list, offset: int) -> list:
    def distance(match) -> int:
        if match.start() <= offset <= match.end():
            return 0
        return min(abs(match.start() - offset), abs(match.end() - offset))
    return sorted(matches, key=distance)


def _spaced_numbers(case: _Case) -> list:
    """20 000: two numbers next to each other are never valid, so joining them is the only reading as one number."""
    code = case.code(case.line)
    matches = list(_SPACED.finditer(code))
    if not matches:
        return []
    base = case.at(case.line, 0)
    fixed = [(base + match.start(), base + match.end(), re.sub(r"\D", "", match.group())) for match in matches]
    match = _nearest(matches, case.offset)[0]
    groups = re.split(r"\D", match.group())
    message = ("Číslo se v kódu píše bez mezer a bez čárky: %s (pro čitelnost lze %s). Desetinná část se odděluje "
               "tečkou." % ("".join(groups), "_".join(groups)))
    before = [token for token in case.tokens if (token.line, token.col) < (case.line, match.start())]
    previous = before[-1] if before else None
    if previous is not None and previous.kind == "op" and (previous.text in CLOSERS
                                                            or (previous.text == "," and previous.depth)):
        # the number is a whole item of a list or of a call, so the two parts may be two items as well
        message += " Pokud jde o dvě položky, patří mezi ně čárka."
    return [_Fix(case.line, match.start() + 1, message, fixed, case.line)]


def _comma_numbers(case: _Case) -> list:
    """20,000 and 0,5 where the comma makes two values and the line then does not parse."""
    code = case.code(case.line)
    base = case.at(case.line, 0)
    found = []
    for match in _nearest(list(_COMMAED.finditer(code)), case.offset):
        raw = match.group()
        groups = raw.split(",")
        start, end = base + match.start(), base + match.end()
        if len(groups[0]) <= 3 and all(len(group) == 3 for group in groups[1:]):
            joined = "".join(groups)
            found.append(_Fix(case.line, match.start() + 1,
                              "Zápis %s čte kód jako %s. Číslo se píše bez čárky: %s. Desetinná část se odděluje "
                              "tečkou." % (raw, "dvě čísla" if len(groups) == 2 else "více čísel", joined),
                              [(start, end, joined)], case.line))
        if len(groups) == 2:
            dotted = ".".join(groups)
            found.append(_Fix(case.line, match.start() + 1,
                              "Zápis %s čte kód jako dvě čísla. Desetinná část čísla se odděluje tečkou: %s."
                              % (raw, dotted), [(start, end, dotted)], case.line))
    return found


def _shown(token: _Token) -> str:
    text = token.text
    if token.kind == "string":
        body = text.lstrip("rRbBuUfFtT")
        quote = body[:3] if body[:3] in ('"""', "'''") else body[:1]
        inner = body[len(quote):len(body) - len(quote)]
        inner = " ".join(inner.split())
        if len(inner) > NAME_LIMIT:
            inner = inner[:NAME_LIMIT - 1] + "…"
        return "„%s“" % inner
    return text if len(text) <= NAME_LIMIT else text[:NAME_LIMIT - 1] + "…"


def _item(token: _Token) -> bool:
    return token.kind in ("string", "number") or (token.kind == "name" and not keyword.iskeyword(token.text))


def _comma_pair(left: _Token, right: _Token) -> bool:
    """Two values next to each other inside brackets where a missing comma is the plain reading. Two names or
    a name and a number are left out: there an operator may be missing just as well."""
    if not right.depth:
        return False
    if left.kind == "op":
        # the end of an inner item followed by a text: [1, 2] "b"
        return left.text in ")]}" and right.kind == "string" and left.depth == right.depth + 1
    if left.opener is not right.opener or not (_item(left) and _item(right)):
        return False
    return "string" in (left.kind, right.kind) or (left.kind == "number" and right.kind == "number")


def _missing_commas(case: _Case) -> list:
    tokens = case.tokens
    spot = (case.line, case.offset)
    index = next((number for number, token in enumerate(tokens) if (token.line, token.col) >= spot), len(tokens))
    end = (case.end_line, case.end_offset) if (case.end_line, case.end_offset) > spot else (case.line, 10 ** 9)
    pairs = [(index - 1, index), (index - 2, index - 1)]
    pairs += [(number, number + 1) for number in range(index, min(index + 12, len(tokens) - 1))
              if (tokens[number + 1].line, tokens[number + 1].col) < end]
    found = []
    for first, second in pairs:
        if first < 0 or second >= len(tokens):
            continue
        left, right = tokens[first], tokens[second]
        if not _comma_pair(left, right):
            continue
        sign, missing = ",", "čárka"
        if left.kind != "op" and right.opener.text == "{" and not _value_side(tokens, first, second):
            # a key and its value: the colon is missing when the braces hold pairs, otherwise it cannot be told
            pairs_inside = any(token.text == ":" and token.opener is right.opener for token in tokens)
            sign, missing = (":", "dvojtečka") if pairs_inside else (",", "čárka nebo dvojtečka")
        if left.end_line == right.line:
            message = "Mezi %s a %s chybí %s." % (_shown(left), _shown(right), missing)
        else:
            message = "Na konci řádku %d chybí %s (mezi %s a %s)." % (left.end_line, missing, _shown(left),
                                                                     _shown(right))
        found.append(_Fix(left.end_line, left.end_col + 1, message, [(left.end, left.end, sign)], right.line))
    return found


def _value_side(tokens: list, first: int, second: int) -> bool:
    """Inside braces: `left` ends a value and `right` starts the next key ("a": 1 "b": 2), so a comma is missing."""
    right = tokens[second]
    after = tokens[second + 1] if second + 1 < len(tokens) else None
    if after is not None and after.text == ":" and after.opener is right.opener:
        return True
    for token in reversed(tokens[:first]):
        if token is right.opener or (token.text == "," and token.opener is right.opener):
            return False
        if token.text == ":" and token.opener is right.opener:
            return True
    return False


def _depth_after(token: _Token) -> int:
    if token.kind == "op" and token.text in CLOSERS:
        return token.depth + 1
    if token.kind == "op" and token.opener is not None and CLOSERS[token.opener.text] == token.text:
        return token.depth - 1
    return token.depth


def _missing_colon(case: _Case) -> list:
    if not case.on_line:
        return []
    last = case.on_line[-1]
    first = last.first
    if first is None or first.kind != "name" or first.text not in BLOCK_WORDS or last.text == ":":
        return []
    if _depth_after(last):
        return []
    if first.line == case.line:
        message = "Na konci řádku s „%s“ chybí dvojtečka." % first.text
    else:
        message = "Na konci řádku chybí dvojtečka (zápis začíná slovem „%s“ na řádku %d)." % (first.text, first.line)
    return [_Fix(last.end_line, last.end_col + 1, message, [(last.end, last.end, ":")], case.line)]


def _single_equals(case: _Case) -> list:
    """if x = 5: the comparison written with one sign."""
    found = []
    for token in case.on_line:
        first = token.first
        if (token.kind == "op" and token.text == "=" and first is not None and first.text in CONDITION_WORDS
                and first.kind == "name" and token.depth == 0 and case.text[token.end:token.end + 1] != "="
                and case.text[token.start - 1:token.start] not in tuple("=!<>:+-*/%&|^@")):
            found.append(_Fix(token.line, token.col + 1,
                              "V podmínce se porovnává dvěma znaky ==; jeden znak = ukládá hodnotu.",
                              [(token.start, token.end, "==")], case.line))
    return found


def _unclosed_bracket(case: _Case) -> list:
    """Older Python reports an unclosed bracket as "invalid syntax" on the next line."""
    index = next((number for number, token in enumerate(case.tokens)
                  if (token.line, token.col) >= (case.line, case.offset)), None)
    if not index:
        return []
    token, before = case.tokens[index], case.tokens[index - 1]
    opener = token.opener
    if opener is None or opener.line >= case.line or before.line >= token.line:
        return []
    return [_Fix(opener.line, opener.col + 1, "Závorka %s není uzavřená." % opener.text,
                 [(before.end, before.end, CLOSERS[opener.text])], case.line, strict=True)]


RULES = (_spaced_numbers, _comma_numbers, _missing_commas, _missing_colon, _single_equals, _unclosed_bracket)


def _resolved(case: _Case, fix: _Fix, depth: int):
    """Whether the error is gone after the correction: True, False, or the error that remains on the same lines."""
    after = case.parse(case.replaced(fix.edits))
    if after is None:
        return True
    if after is False or fix.strict:
        return False
    if (after.lineno or 1) > max(fix.upto, case.line):
        return True
    return after if type(after) is SyntaxError and depth < 2 else False


def _diagnose(text: str, error: SyntaxError, budget: list, depth: int = 0):
    """The first candidate cause whose removal removes the error; None when no rule can show its cause."""
    case = _Case(text, error, budget)
    waiting = []
    for rule in RULES:
        for fix in rule(case):
            outcome = _resolved(case, fix, depth)
            if outcome is True:
                fix.case = case
                return fix
            if outcome is not False:
                waiting.append((fix, outcome))
    # two causes on one line (two numbers, a number and a missing colon): the first one counts when the rest
    # of the line can be explained the same way
    for fix, remaining in waiting:
        if _diagnose(case.replaced(fix.edits), remaining, budget, depth + 1) is not None:
            fix.case = case
            return fix
    return None


def _indent_of(line: str) -> str:
    return line[:len(line) - len(line.lstrip(" \t\f"))]


_FOLLOWER = re.compile(r"[ \t\f]*(else|elif|except|finally)\b")
# errors of single characters and of the ends of texts and brackets: no rule below can show their cause
_NO_DIAGNOSIS = re.compile(r"unterminated|while scanning|was never closed|unmatched|does not match opening"
                           r"|f-string|unicode error|invalid character '")
REGION_TRIES = 6        # nested blocks tried as the piece of text to diagnose
WHOLE_FILE = 400        # lines; up to this size the whole text is the last piece tried


def _width(line: str):
    """Width of the indentation, None for a line without code."""
    stripped = line.lstrip(" \t\f")
    return None if not stripped or stripped.startswith("#") else len(line) - len(stripped)


def _region_starts(lines: list, number: int):
    """Lines (0-based) where a piece of code holding line `number` may start, the smallest piece first: the line
    itself, then every line above it that is indented less."""
    index = min(number, len(lines)) - 1
    while index >= 0 and _width(lines[index]) is None:
        index -= 1
    while index >= 0:
        width = _width(lines[index])
        head = index
        while head is not None and _FOLLOWER.match(lines[head]):
            # "else" cannot start a piece of code: go up to the line that opens the block
            above = head - 1
            while above >= 0 and (_width(lines[above]) is None or _width(lines[above]) > width):
                above -= 1
            head = above if above >= 0 and _width(lines[above]) == width else None
        if head is not None:
            yield head
        if not width:
            return
        index -= 1
        while index >= 0 and (_width(lines[index]) is None or _width(lines[index]) >= width):
            index -= 1


def _region(lines: list, start: int, number: int) -> tuple:
    """(text, removed) of the lines from `start` to the end of its block, shifted to the left margin; `removed`
    says how many characters each line lost."""
    width = _width(lines[start])
    end = max(start + 1, number)
    while end < len(lines):
        here = _width(lines[end])
        if here is not None and here <= width and not _FOLLOWER.match(lines[end]) \
                and lines[end].lstrip(" \t\f")[0] not in ")]}":
            break
        end += 1
    piece, removed = [], []
    for line in lines[start:end]:
        cut = min(width, len(_indent_of(line)))
        piece.append(line[cut:])
        removed.append(cut)
    return "\n".join(piece) + "\n", removed


def _specific(text: str, error: SyntaxError):
    """(line, column, sentence) when a rule can show the cause of the error, else None.

    The rules work on a piece of the text that gives the same error on its own (a statement, a block, a function;
    the smallest first), so a large file costs little. A correction found in a piece is tried on the whole text
    once more before its sentence is used."""
    lines = _split(text)
    line, offset = error.lineno or 1, error.offset or 0
    budget = [PARSE_BUDGET]
    for tried, first in enumerate(_region_starts(lines, line)):
        if tried >= REGION_TRIES:
            break
        piece, removed = _region(lines, first, line)
        if first == 0 and len(removed) >= len(lines) - 1:
            break               # the piece is the whole text: no shifting, no second check
        found = _parse_error(piece)
        row = (found.lineno or 1) if type(found) is SyntaxError else 0
        if not (row and found.msg == error.msg and row + first == line and row <= len(removed)
                and (found.offset or 0) + removed[row - 1] == offset):
            continue
        fix = _diagnose(piece, found, budget)
        if fix is None:
            continue

        def shift(number: int) -> int:
            return removed[number - 1] if 0 < number <= len(removed) else 0

        starts, edits = _line_starts(text), []
        for begin, end, new in fix.edits:
            row, col = _row_col(fix.case.starts, begin)
            position = starts[first + row - 1] + col + shift(row)
            edits.append((position, position + end - begin, new))
        after = _parse_error(_replaced(text, edits))
        if after is None or (after is not False and not fix.strict
                             and (after.lineno or 1) > max(fix.upto + first, line)):
            return fix.line + first, fix.column + shift(fix.line), fix.message
    if len(lines) <= WHOLE_FILE:
        fix = _diagnose(text, error, budget)
        if fix is not None:
            return fix.line, fix.column, fix.message
    return None


def _line_starts(text: str) -> list:
    starts = [0]
    for match in _BREAK.finditer(text):
        starts.append(match.end())
    return starts


def _row_col(starts: list, position: int) -> tuple:
    row = bisect.bisect_right(starts, position)
    return row, position - starts[row - 1]


def _replaced(text: str, edits: list) -> str:
    """The text with (start, end, replacement) applied; positions are offsets in the text."""
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def _statement_indents(tokens: list, lines: list, before: int) -> list:
    """(line, width) of every statement that starts above the line `before` and is indented by spaces only."""
    found, seen = [], set()
    for token in tokens:
        first = token.first
        if first is None or first.line >= before or first.line in seen:
            continue
        seen.add(first.line)
        indent = _indent_of(lines[first.line - 1]) if first.line <= len(lines) else ""
        if "\t" in indent:
            return []
        found.append((first.line, len(indent)))
    return found


def _indent_message(message: str, text: str, line: int) -> str:
    """The numbers behind an indentation error: how far the line is indented and what stands above it."""
    lines = _split(text)
    if not 0 < line <= len(lines):
        return ""
    indent = _indent_of(lines[line - 1])
    if "\t" in indent or "\f" in indent:
        return ""
    width = len(indent)
    above = _statement_indents(_scan(text), lines, line)
    if not above:
        return ""
    if "unexpected indent" in message:
        last_line, last_width = above[-1]
        if width > last_width:
            above_text = "o %s" % spaces(last_width) if last_width else "odsazený není"
            return ("Řádek je odsazený o %s, předchozí řádek kódu (ř. %d) %s. Větší odsazení smí mít jen řádek, "
                    "který následuje za řádkem s dvojtečkou na konci." % (spaces(width), last_line, above_text))
        return ""
    if "unindent does not match" in message:
        levels, last = [], 0
        for number, level in above:
            while levels and levels[-1] > level:
                levels.pop()
            if not levels or levels[-1] < level:
                levels.append(level)
            last = number
        if width in levels or not levels:
            return ""
        shown = [str(level) for level in levels][-4:]
        listed = shown[0] if len(shown) == 1 else "%s nebo %s" % (", ".join(shown[:-1]), shown[-1])
        return ("Řádek je odsazený o %s. Řádky nad ním, ke kterým může patřit, mají odsazení %s (řádek %d má %d)."
                % (spaces(width), listed, last, levels[-1]))
    return ""


def _character_message(message: str) -> str:
    found = re.search(r"invalid character '(.)'", message)
    if found:
        char = found.group(1)
        if char in CURLY_QUOTES:
            return "Typografické uvozovky %s kód nezná. Text se uzavírá do rovných uvozovek \" nebo '." % char
        if char in "–—−":
            return "Znak %s (dlouhá pomlčka) do kódu nepatří; minus je krátká pomlčka -." % char
        return "Znak %s do kódu nepatří." % char
    found = re.search(r"invalid non-printable character U\+([0-9A-Fa-f]+)", message)
    if found and found.group(1).upper() in ODD_SPACES:
        return ("Řádek obsahuje %s (neviditelný znak U+%s). Do kódu patří obyčejná mezera."
                % (ODD_SPACES[found.group(1).upper()], found.group(1).upper()))
    return ""


def _follower_message(text: str, line: int, offset: int) -> str:
    """else / elif / except / finally where no statement can start: nothing above it has the same indentation."""
    lines = _split(text)
    if not 0 < line <= len(lines):
        return ""
    found = re.match(r"[ \t]*(else|elif|except|finally)\b", lines[line - 1])
    if not found or offset - 1 != found.start(1):
        return ""
    return "Řádek začíná slovem „%s“, ale nad ním není %s se stejným odsazením." % (found.group(1),
                                                                                  FOLLOWERS[found.group(1)])


def _translated(text: str, error: SyntaxError) -> str:
    message = error.msg or ""
    line = error.lineno or 1
    lines = _split(text)
    current = lines[line - 1] if 0 < line <= len(lines) else ""
    special = ""
    if isinstance(error, IndentationError):
        special = _indent_message(message, text, line)
    elif "invalid" in message and "character" in message:
        special = _character_message(message)
    elif message == "invalid syntax":
        special = _follower_message(text, line, error.offset or 0)
    elif "Maybe you meant '=='" in message and not re.match(r"\s*(if|elif|while|assert|return)\b", current):
        special = "Vlevo od znaku = musí být název, do kterého se hodnota ukládá. Porovnání se píše dvěma znaky ==."
    return special or python_message(message)


def _column(text: str, error: SyntaxError) -> int:
    """1-based character column of the mark, 0 when Python gave none."""
    lines = _split(text)
    line = error.lineno or 1
    current = lines[line - 1] if 0 < line <= len(lines) else ""
    if isinstance(error, IndentationError):
        return len(_indent_of(current)) + 1
    offset = error.offset or 0
    if offset <= 0:
        return 0
    return min(offset, len(current) + 1)


def _python_problem(text: str, error: SyntaxError, diagnose: bool = True) -> dict:
    detail = error.msg or ""
    line = error.lineno or 1
    if diagnose and type(error) is SyntaxError and not _NO_DIAGNOSIS.search(detail):
        try:
            found = _specific(text, error)
        except Exception:      # noqa: BLE001 - a diagnosis that fails must not hide the error itself
            found = None
        if found is not None:
            return problem(found[0], found[2], detail, found[1])
    try:
        return problem(line, _translated(text, error), detail, _column(text, error))
    except Exception:      # noqa: BLE001
        return problem(line, python_message(detail), detail, error.offset or 0)


CHECK_NAME = "<kontrola>"
# the filters of the module `warnings` are shared by all threads of the server: one check at a time changes them
_QUIET = threading.RLock()


@contextmanager
def _collected():
    """Warnings of Python raised inside are collected instead of printed to the console of the application."""
    with _QUIET, warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        yield caught


def check_python(text: str) -> list:
    with _collected():
        try:
            tree = ast.parse(text, CHECK_NAME)
        except SyntaxError as error:
            return [_python_problem(text, error)]
        except (ValueError, RecursionError, MemoryError) as error:
            return [problem(1, "Soubor se nepodařilo zkontrolovat.", str(error))]
        try:
            # what the parser lets through and the first import would refuse ("return" outside a function)
            compile(tree, CHECK_NAME, "exec", dont_inherit=True)
        except SyntaxError as error:
            return [_python_problem(text, error, diagnose=False)]
        except Exception:      # noqa: BLE001 - the load check of the runner covers what cannot be told here
            pass
    return []


# --- warnings on valid text --------------------------------------------------------------------------------------

def _statement_lines(text: str) -> dict:
    """{line: indentation text} for every line that starts a statement (not a continuation, comment or text)."""
    found, fresh = {}, True
    skipped = (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER)
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.NEWLINE:
            fresh = True
        elif token.type not in skipped and fresh:
            fresh = False
            found[token.start[0]] = token.line[:token.start[1]]
    return found


def _middle(old: str, new: str) -> tuple:
    """(number of equal lines at the start, the lines of `old` and of `new` between the equal start and end)."""
    before, after = _split(old), _split(new)
    head = 0
    while head < min(len(before), len(after)) and before[head] == after[head]:
        head += 1
    tail = 0
    while tail < min(len(before), len(after)) - head and before[-1 - tail] == after[-1 - tail]:
        tail += 1
    return head, before[head:len(before) - tail], after[head:len(after) - tail]


def _line_changes(old: str, new: str) -> list:
    """(number of the line in `new`, the line, the line of `old` it stands for or None) for every line of `new`
    that the edit added or changed."""
    head, old_part, new_part = _middle(old, new)
    found = []
    matcher = difflib.SequenceMatcher(None, old_part, new_part, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for offset in range(j2 - j1):
            paired = old_part[i1 + offset] if i1 + offset < i2 else None
            found.append((head + j1 + offset + 1, new_part[j1 + offset], paired))
    return found


def _touched_lines(old: str, new: str) -> set:
    """Numbers of the lines of `new` that the edit added or whose indentation it changed."""
    return {number for number, line, paired in _line_changes(old, new)
            if paired is None or not paired.strip() or _indent_of(paired) != _indent_of(line)}


def indentation_warnings(old: str, new: str) -> list:
    """Warnings (severity "warning") for an edit of valid Python that Python accepts and that still looks like
    a slip: an added line indented by a number of spaces that the rest of the file never uses."""
    try:
        with _collected():
            if old == new or _parse_error(new) is not None:
                return []
        statements = _statement_lines(new)
        touched = _touched_lines(old, new)
    except Exception:      # noqa: BLE001 - a warning that cannot be computed is left out
        return []
    kept = [indent for line, indent in statements.items() if line not in touched and indent]
    if len(kept) < 3 or any(set(indent) != {" "} for indent in kept):
        return []
    unit = reduce(gcd, (len(indent) for indent in kept))
    if unit < 2:
        return []
    found = []
    run = None      # [first line, last line, width] of neighbouring statements with the same odd indentation
    for line in sorted(statements):
        indent = statements[line]
        odd = line in touched and bool(indent) and set(indent) == {" "} and len(indent) % unit != 0
        if odd and run and run[2] == len(indent):
            run[1] = line
            continue
        if run:
            found.append(run)
        run = [line, line, len(indent)] if odd else None
    if run:
        found.append(run)
    warnings = []
    for first, last, width in found:
        if first == last:
            lead = "Řádek %d je odsazený o %s" % (first, spaces(width))
        else:
            lead = "Řádky %d–%d jsou odsazené o %s" % (first, last, spaces(width))
        warnings.append(problem(first, "%s; ostatní kód používá násobky %d. Odsazení určuje, ke které podmínce "
                                       "řádek patří." % (lead, unit), column=1, severity="warning"))
    return warnings


# (pattern in a warning of Python, plain explanation); Python gives these only for a line that fails when it runs
# or that it considers a slip, and it still loads the file
WARNING_MESSAGES = [
    (r"is not callable; perhaps you missed a comma",
     "Za položkou na tomto řádku chybí čárka nebo jiný znak: kód ji čte jako volání funkce a při spuštění na tomto "
     "místě skončí chybou."),
    (r"perhaps you missed a comma",
     "Mezi dvěma položkami na tomto řádku chybí čárka nebo jiný znak: kód je čte dohromady a při spuštění na tomto "
     "místě skončí chybou."),
    (r"\"is( not)?\" with", "Slovo „is“ neporovnává hodnoty čísel a textů; hodnoty se porovnávají znaky == a !=."),
    (r"invalid escape sequence '?\\(.)",
     "Zpětné lomítko před znakem {0} nemá v textu zvláštní význam a Python takový zápis hlásí jako podezřelý. "
     "V cestě k souboru se zpětné lomítko píše zdvojeně (\\\\), nebo se před první uvozovku přidá písmeno r."),
    (r"assertion is always true", "Kontrola „assert“ se závorkami kolem celé podmínky je splněná vždy."),
]


def _python_warnings(text: str) -> list:
    """(line, message of Python) for every warning Python gives when it compiles the text; nothing is run."""
    with _collected() as caught:
        try:
            compile(text, CHECK_NAME, "exec", dont_inherit=True)
        except Exception:      # noqa: BLE001 - errors are the business of check_python
            return []
        return [(item.lineno or 1, str(item.message)) for item in caught
                if item.filename == CHECK_NAME and issubclass(item.category, (SyntaxWarning, DeprecationWarning))]


def python_warnings(old: str, new: str) -> list:
    """Warnings (severity "warning") that Python itself gives to the new text and did not give to the old one:
    a comma missing between two bracketed items, "is" used to compare with a number or a text."""
    try:
        found = _python_warnings(new)
        if not found:
            return []
        lines = _split(new)
        old_lines = _split(old)
        known = Counter((message, old_lines[line - 1].strip() if 0 < line <= len(old_lines) else "")
                        for line, message in _python_warnings(old))
        result = []
        for line, message in found:
            key = (message, lines[line - 1].strip() if 0 < line <= len(lines) else "")
            if known[key] > 0:
                known[key] -= 1
                continue
            plain = "Python tento řádek hlásí jako podezřelý."
            for pattern, text in WARNING_MESSAGES:
                match = re.search(pattern, message)
                if match:
                    plain = text.format(*[group or "" for group in match.groups()])
                    break
            result.append(problem(line, plain, message, severity="warning"))
        return result
    except Exception:      # noqa: BLE001 - a warning that cannot be computed is left out
        return []


def _text_runs(tokens: list) -> tuple:
    """(texts in quotes in their order, for each the number of the run of neighbouring texts it belongs to)."""
    texts, runs = [], []
    previous = None
    for token in tokens:
        if token.kind == "string":
            joined = previous is not None and previous.kind == "string" and previous.first is token.first
            runs.append(runs[-1] if joined else len(texts))
            texts.append(token)
        previous = token
    return texts, runs


def _same_items(old: list, new: list) -> dict:
    """{index in `new`: index in `old`} for the items the edit left as they were."""
    head = 0
    while head < min(len(old), len(new)) and old[head] == new[head]:
        head += 1
    tail = 0
    while tail < min(len(old), len(new)) - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    same = {index: index for index in range(head)}
    same.update({len(new) - 1 - index: len(old) - 1 - index for index in range(tail)})
    matcher = difflib.SequenceMatcher(None, old[head:len(old) - tail], new[head:len(new) - tail], autojunk=False)
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            same[head + block.b + offset] = head + block.a + offset
    return same


def _joined_texts(old: str, new: str) -> list:
    """Two texts next to each other are one text for Python. Reported when the edit put a text that stood alone
    (an item of a list) next to another one; the pieces of one long message are left alone."""
    before, before_runs = _text_runs(_scan(old))
    after, after_runs = _text_runs(_scan(new))
    sizes = Counter(before_runs)
    same = _same_items([token.text for token in before], [token.text for token in after])
    found = []
    for index in range(len(after) - 1):
        if after_runs[index] != after_runs[index + 1]:
            continue
        if not any(side in same and sizes[before_runs[same[side]]] == 1 for side in (index, index + 1)):
            continue
        left, right = after[index], after[index + 1]
        found.append(problem(left.end_line, "Texty %s a %s stojí hned za sebou a nic je neodděluje: kód je spojí do "
                                            "jednoho textu. Pokud jde o dvě položky, patří mezi ně čárka."
                             % (_shown(left), _shown(right)), column=left.end_col + 1, severity="warning"))
    return found


def _split_numbers(old: str, new: str) -> list:
    """20,000 or 0,5 written by the edit where Python accepts it: it is two numbers there, not one."""
    changes = [(number, line, paired) for number, line, paired in _line_changes(old, new) if _COMMAED.search(line)]
    if not changes:
        return []
    quiet = []
    _scan(new, quiet)
    code = _masked(new, quiet)
    found = []
    for number, line, paired in changes:
        known = Counter(match.group() for match in _COMMAED.finditer(paired or ""))
        for match in _COMMAED.finditer(code[number - 1]):
            raw = match.group()
            if known[raw] > 0:
                known[raw] -= 1
                continue
            groups = raw.split(",")
            if len(groups) == 2 and len(groups[1]) == 3 and not groups[0].startswith("0"):
                message = ("Zápis %s čte kód jako dvě čísla (%s a %s). Jedno číslo se píše bez čárky, desetinná část "
                           "se odděluje tečkou: %s nebo %s." % (raw, groups[0], groups[1], "".join(groups),
                                                               ".".join(groups)))
            elif len(groups) == 2:
                message = ("Zápis %s čte kód jako dvě čísla (%s a %s). Desetinná část čísla se odděluje tečkou: %s."
                           % (raw, groups[0], groups[1], ".".join(groups)))
            else:
                message = ("Zápis %s čte kód jako více čísel oddělených čárkami. Jedno číslo se píše bez čárek: %s."
                           % (raw, "".join(groups)))
            found.append(problem(number, message, column=match.start() + 1, severity="warning"))
    return found


def value_warnings(old: str, new: str) -> list:
    """Warnings (severity "warning") about texts and numbers of an edit of valid Python: two texts that the edit
    left next to each other without a comma, and a number written with a comma."""
    try:
        with _collected():
            if old == new or _parse_error(new) is not None:
                return []
        _, old_part, new_part = _middle(old, new)
        found = []
        if any('"' in line or "'" in line for line in old_part + new_part):
            found += _joined_texts(old, new)
        return found + _split_numbers(old, new)
    except Exception:      # noqa: BLE001 - a warning that cannot be computed is left out
        return []


def edit_warnings(old: str, new: str) -> list:
    """Everything that can be said about an edit of valid Python without running it, ordered by line:
    `indentation_warnings`, `value_warnings` and `python_warnings` together."""
    found = indentation_warnings(old, new) + value_warnings(old, new) + python_warnings(old, new)
    return sorted(found, key=lambda item: item["line"])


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
