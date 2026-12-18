"""What an edit is, said in one Czech sentence, and known traps on the changed lines.

``describe`` compares two versions of a file. For Python it compares the syntax trees with every text,
number and True/False masked: an equal masked tree means that only values changed, and those are listed.
``traps`` looks on the changed lines for shapes of mistakes that the syntax check accepts. ``inline`` and
``pair_rows`` mark the changed characters of a removed and an added line.

The sentences state what was compared; they never say that a change works.
"""
from __future__ import annotations

import ast
import bisect
import difflib
import io
import keyword
import re
import tokenize
from collections import Counter

from . import pyfacts

PYTHON_EXTENSIONS = (".py", ".pyw")
PROSE_EXTENSIONS = (".md", ".txt", ".rst")
SHORT = 80              # a longer text is shortened in the middle for the sentence
LISTED_LINES = 6        # more changed lines than this are given by their count
LISTED_ITEMS = 3        # more added or removed items than this are given by their count
REST = "Ostatní kód je stejný."
UNCHANGED = "Program se nezmění."
NOT_CHECKED = "Kontrola ověřuje zápis, ne to, jestli kód dělá, co má."

# marks that stand for a value in the description of a tree; no name of the language starts with this sign
_TEXT, _NUMBER, _FLAG, _CONTAINER = "\u00a7text", "\u00a7number", "\u00a7flag", "\u00a7container"
_LAYOUT = {tokenize.INDENT: "\u00a7indent", tokenize.DEDENT: "\u00a7dedent", tokenize.NEWLINE: "\u00a7newline"}
_DISPLAYS = (ast.Dict, ast.List, ast.Tuple, ast.Set)
_SHAPES = {ast.Dict: "dict", ast.List: "list", ast.Tuple: "tuple", ast.Set: "set"}
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_ORDERING = (ast.Lt, ast.Gt, ast.LtE, ast.GtE)
_PARSE_ERRORS = (SyntaxError, ValueError, RecursionError, MemoryError, OverflowError)
_BIG_DIFF = 4000        # above this many units difflib works with its shortcut for frequent lines

_FORMAT_FIELD = re.compile(r"\{\{|\}\}|\{([A-Za-z_][A-Za-z0-9_.\[\]]*|[0-9]*)(?:![rsa])?(?::[^{}]*)?\}")
_PERCENT_FIELD = re.compile(r"%%|%(?:\(([A-Za-z0-9_ ]+)\))?[-#0+]*(?:\d+|\*)?(?:\.\d+)?[sdifgrxXeEo]")
_DATE_FORMAT = re.compile(r"%[YmHMSyBbAajpZzUW]")
_GROUP_START = re.compile(r"[1-9][0-9]{0,2}")
_DIGITS = re.compile(r"[0-9]+")
_THREE_DIGITS = re.compile(r"[0-9]{3}")
_SPACE = re.compile(r"\s+")
_COMMA_PAIR = re.compile(r"[0-9],[0-9]")
# a method of this name may belong to a built-in value (row.get, text.find), not to the project
_COMMON_METHODS = frozenset(name for kind in (str, bytes, list, dict, set, frozenset, tuple, int, float)
                            for name in dir(kind))
_UNARY_AFTER = frozenset({"(", "[", "{", ",", "=", ":", "+", "-", "*", "/", "//", "%", "**", "<", ">", "<=", ">=",
                          "==", "!=", "+=", "-=", "*=", "/=", "->", ":=", "|", "&", "^", "<<", ">>", "~", ";"})
_DATE_PARTS = {"month": 1, "day": 2, "year": 0}
_DATE_CALLS = frozenset({"datetime", "date"})
_COUNT_WORDS = {2: "dvě", 3: "tři", 4: "čtyři"}


# --------------------------------------------------------------------------------------------- words

def plural(count: int, one: str, few: str, many: str) -> str:
    """Czech form after a number: 1 řádek, 2 řádky, 5 řádků."""
    if count == 1:
        return one
    return few if 2 <= count <= 4 else many


def quoted(value: str) -> str:
    return "\u201e%s\u201c" % value


def _visible(value: str) -> str:
    """A text on one line: line ends and tabs the way they are written in code."""
    return str(value).replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def shorten(value: str, limit: int = SHORT) -> str:
    """The value cut in the middle to about ``limit`` characters."""
    value = _visible(value)
    if len(value) <= limit:
        return value
    head = (limit - 1) // 2
    return value[:head].rstrip() + "\u2026" + value[len(value) - (limit - 1 - head):].lstrip()


def _short_pair(old: str, new: str) -> tuple:
    """Both texts shortened so that the difference between them stays in sight."""
    left, right = shorten(old), shorten(new)
    if left != right or old == new:
        return left, right
    old, new = _visible(old), _visible(new)
    prefix = _prefix(old, new)
    start = max(0, prefix - SHORT // 4)

    def window(value: str) -> str:
        piece = value[start:start + SHORT - 2]
        return ("\u2026" if start else "") + piece + ("\u2026" if start + SHORT - 2 < len(value) else "")
    return window(old), window(new)


def _line_list(lines: list) -> str:
    """ "ř. 41, 42, 356", a range as "ř. 477–478", many lines by their count."""
    lines = sorted(set(lines))
    if not lines:
        return ""
    if len(lines) > 1 and lines[-1] - lines[0] == len(lines) - 1:
        return "ř. %d\u2013%d" % (lines[0], lines[-1])
    if len(lines) > LISTED_LINES:
        return "%d řádcích" % len(lines)
    return "ř. " + ", ".join(str(line) for line in lines)


# --------------------------------------------------------------------------------------------- lines

def _text(value) -> str:
    """The text with \\n line ends and without a byte order mark; anything that is not a text is empty."""
    if not isinstance(value, str):
        return ""
    if value.startswith("\ufeff"):
        value = value[1:]
    if "\r" in value:
        value = value.replace("\r\n", "\n").replace("\r", "\n")
    return value


def _opcodes(old: list, new: list) -> list:
    """difflib opcodes without the equal ones; the common start and end are cut off first, so an edit of
    a few lines of a long file costs next to nothing."""
    start = 0
    limit = min(len(old), len(new))
    while start < limit and old[start] == new[start]:
        start += 1
    end = 0
    while end < limit - start and old[len(old) - 1 - end] == new[len(new) - 1 - end]:
        end += 1
    left, right = old[start:len(old) - end], new[start:len(new) - end]
    if not left and not right:
        return []
    if not left:
        return [("insert", start, start, start, start + len(right))]
    if not right:
        return [("delete", start, start + len(left), start, start)]
    matcher = difflib.SequenceMatcher(None, left, right, autojunk=max(len(left), len(right)) > _BIG_DIFF)
    return [(tag, i1 + start, i2 + start, j1 + start, j2 + start)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]


def _hunks(old: str, new: str) -> list:
    """(tag, i1, i2, j1, j2) over the lines of both texts, indexes from 0, end exclusive."""
    return _opcodes(old.split("\n"), new.split("\n"))


def _changed_lines(hunks: list, total: int) -> list:
    """Line numbers of the new text that differ. Removed lines are given by the line that now stands in
    their place (the last line when the end of the file was removed)."""
    lines = set()
    for tag, _i1, _i2, j1, j2 in hunks:
        if tag == "delete":
            lines.add(max(1, min(j1 + 1, total)))
        else:
            lines.update(range(j1 + 1, j2 + 1))
    return sorted(lines)


def _added_lines(hunks: list) -> set:
    """Lines of the new text that the edit wrote (changed or added)."""
    lines = set()
    for tag, _i1, _i2, j1, j2 in hunks:
        if tag != "delete":
            lines.update(range(j1 + 1, j2 + 1))
    return lines


def _count_sentence(hunks: list) -> str:
    count = sum(max(i2 - i1, j2 - j1) for _tag, i1, i2, j1, j2 in hunks)
    return "%s %d %s." % (plural(count, "Změněn", "Změněny", "Změněno"), count,
                          plural(count, "řádek", "řádky", "řádků"))


# ---------------------------------------------------------------------------------------------- tree

def _parse(text: str):
    try:
        return ast.parse(text)
    except _PARSE_ERRORS:
        return None


def _is_number(node) -> bool:
    return (isinstance(node, ast.Constant) and isinstance(node.value, (int, float, complex))
            and not isinstance(node.value, bool))


def _negative(node) -> bool:
    return isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and _is_number(node.operand)


def _skeleton(node: ast.JoinedStr) -> tuple:
    """What an f-string says apart from the expressions in its holes."""
    out = []
    for part in node.values:
        if isinstance(part, ast.Constant):
            out.append(("s", part.value))
        else:
            spec = getattr(part, "format_spec", None)
            out.append(("h", getattr(part, "conversion", -1),
                        _skeleton(spec) if isinstance(spec, ast.JoinedStr) else None))
    return tuple(out)


def _holes(node: ast.JoinedStr) -> list:
    """The expressions written in the holes of an f-string, the ones inside a format included."""
    out = []
    for part in node.values:
        value = getattr(part, "value", None)
        if isinstance(part, ast.Constant) or not isinstance(value, ast.AST):
            continue
        out.append(value)
        spec = getattr(part, "format_spec", None)
        if isinstance(spec, ast.JoinedStr):
            out.extend(_holes(spec))
    return out


class _Slot:
    """One text, number or True/False of a tree: what the page calls a value."""
    __slots__ = ("kind", "value", "node", "doc", "holes")

    def __init__(self, kind: str, value, node: ast.AST, doc: bool = False, holes=None):
        self.kind = kind
        self.value = value
        self.node = node
        self.doc = doc
        self.holes = holes


def _flatten(tree: ast.AST, masked: bool = True, loose: bool = False, cut=None) -> tuple:
    """(flat description of the tree, values, cut nodes). Two trees are the same exactly when their
    descriptions are equal. ``masked`` replaces every text, number and True/False by a mark and collects
    it as a value; ``loose`` also leaves out what is written in the holes of f-strings; the nodes in
    ``cut`` (ids) are replaced by a mark and returned in the order of the description.

    A stack instead of recursion: a long chain of + must not hit the recursion limit."""
    out: list = []
    slots: list = []
    found: list = []
    todo: list = [tree]
    while todo:
        node = todo.pop()
        if not isinstance(node, ast.AST):
            out.append(node)
            continue
        if cut and id(node) in cut:
            out.append(_CONTAINER)
            out.append(type(node).__name__)
            found.append(node)
            continue
        doc = False
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            # a text that stands alone as a statement does nothing: it is a description
            out.append("Expr")
            node, doc = node.value, True
        if isinstance(node, ast.Constant):
            value = node.value
            kind = (_TEXT if isinstance(value, str) else _FLAG if isinstance(value, bool)
                    else _NUMBER if isinstance(value, (int, float, complex)) else "")
            if masked and kind:
                out.append(kind)
                slots.append(_Slot(kind[1:], (type(value).__name__, repr(value)), node, doc))
            else:
                out.append(("Constant", type(value).__name__, repr(value)))
            continue
        if masked and _negative(node):
            value = node.operand.value
            out.append(_NUMBER)
            slots.append(_Slot("number", (type(value).__name__, "-" + repr(value)), node))
            continue
        if masked and isinstance(node, ast.JoinedStr):
            holes = _holes(node)
            out.append(_TEXT)
            if loose:
                slots.append(_Slot("text", _skeleton(node), node, False,
                                   [_flatten(hole, masked=False)[0] for hole in holes]))
            else:
                slots.append(_Slot("text", _skeleton(node), node))
                out.append(len(holes))
                todo.extend(reversed(holes))
            continue
        out.append(type(node).__name__)
        children = []
        for name in node._fields:
            child = getattr(node, name, None)
            if isinstance(child, list):
                children.append(("[", len(child)))
                children.extend(child)
            else:
                children.append(child)
        todo.extend(reversed(children))
    return tuple(out), slots, found


def _named_collections(tree: ast.AST) -> dict:
    """id of the node -> name for collections assigned to a name at module or class level (the same ones
    that pyfacts.containers lists, without the limit on their size)."""
    out = {}
    todo = [(tree, "")]
    while todo:
        owner, scope = todo.pop()
        for statement in getattr(owner, "body", []):
            if isinstance(statement, ast.ClassDef):
                todo.append((statement, (scope + "." if scope else "") + statement.name))
                continue
            if not isinstance(statement, (ast.Assign, ast.AnnAssign)) or statement.value is None:
                continue
            target = statement.targets[0] if isinstance(statement, ast.Assign) else statement.target
            if isinstance(statement, ast.Assign) and len(statement.targets) != 1:
                continue
            if isinstance(target, ast.Name) and isinstance(statement.value, _DISPLAYS):
                out[id(statement.value)] = target.id
    return out


def _segment(text_lines: list, node: ast.AST) -> str:
    """The source of a node on one line; "" when the positions cannot be used."""
    try:
        first, last = node.lineno, node.end_lineno
        if first == last:
            line = text_lines[first - 1].encode("utf-8")
            return line[node.col_offset:node.end_col_offset].decode("utf-8", "replace")
        parts = [text_lines[first - 1].encode("utf-8")[node.col_offset:].decode("utf-8", "replace")]
        parts.extend(text_lines[first:last - 1])
        parts.append(text_lines[last - 1].encode("utf-8")[:node.end_col_offset].decode("utf-8", "replace"))
        return _SPACE.sub(" ", " ".join(part.strip() for part in parts)).strip()
    except Exception:      # noqa: BLE001 - positions of a node that the parser made up
        return ""


def _column(text_lines: list, node: ast.AST) -> int:
    """Column of the node in characters (the tree counts bytes of UTF-8)."""
    try:
        line = text_lines[node.lineno - 1]
        if line.isascii():
            return node.col_offset
        return len(line.encode("utf-8")[:node.col_offset].decode("utf-8", "ignore"))
    except Exception:      # noqa: BLE001
        return -1


class _Side:
    """One version of the file with what is read from it on demand."""

    def __init__(self, text: str, tree: ast.AST):
        self.text = text
        self.tree = tree
        self.lines = text.split("\n")
        # the statements that may differ from the other version and the lines (first, last) that hold them
        # together with whole top-level statements only; the whole file until _narrow says otherwise
        self.body = list(getattr(tree, "body", []))
        self.span = (1, len(self.lines))
        self._near: dict = {}
        self._all = None
        self._tokens = None

    @property
    def module(self) -> ast.Module:
        return ast.Module(body=self.body, type_ignores=[])

    def tokens(self) -> list:
        """Tokens of the lines in ``span`` (they stand on their own: whole top-level statements)."""
        if self._tokens is None:
            first, last = self.span
            self._tokens = _tokens("\n".join(self.lines[first - 1:last]), first - 1)
        return self._tokens

    def literal(self, slot: _Slot):
        """The record of pyfacts.literals for a value, None when pyfacts does not list it there."""
        key = (slot.node.lineno, _column(self.lines, slot.node), slot.kind)
        first, last = self.span
        if not self._near and self._all is None and first <= key[0] <= last:
            # the statements around the change read on their own give the same records as the whole
            # file and cost a fraction of it
            shift = first - 1
            for item in pyfacts.literals("\n".join(self.lines[shift:last])):
                self._near[(item["line"] + shift, item["col"], item["kind"])] = item
        if key in self._near:
            return self._near[key]
        if self._all is None:
            self._all = {(item["line"], item["col"], item["kind"]): item for item in pyfacts.literals(self.text)}
        return self._all.get(key)

    def shown(self, slot: _Slot) -> str:
        """The value as the page shows it: a text without quotes, a number as written."""
        found = self.literal(slot)
        if found is not None:
            return found["value"]
        node = slot.node
        if isinstance(node, ast.JoinedStr):
            return _template(node)
        if slot.kind == "text":
            return node.value
        return _segment(self.lines, node) or (slot.value[1] if isinstance(slot.value, tuple) else "")


def _first_line(statement: ast.AST) -> int:
    return min([statement.lineno] + [item.lineno for item in getattr(statement, "decorator_list", [])])


def _narrow(old: _Side, new: _Side, hunks: list) -> None:
    """Leaves in ``body`` of both sides only the statements that the changed lines touch.

    A statement that lies whole in the unchanged start of the file, on the same lines in both versions, is
    written with the same text, so its tree is the same; the same holds for the unchanged end. Comparing
    only the rest makes an edit of one line of a long file cost a few milliseconds."""
    if not hunks:
        return
    first = min(j1 for _tag, _i1, _i2, j1, _j2 in hunks)
    old_end = max(i2 for _tag, _i1, i2, _j1, _j2 in hunks)
    new_end = max(j2 for _tag, _i1, _i2, _j1, j2 in hunks)
    top = True
    while True:
        left, right = old.body, new.body
        head = 0
        while head < min(len(left), len(right)):
            before, after = left[head], right[head]
            if not (before.end_lineno <= first and after.end_lineno <= first and before.lineno == after.lineno
                    and before.end_lineno == after.end_lineno):
                break
            head += 1
        tail = 0
        while tail < min(len(left), len(right)) - head:
            before, after = left[len(left) - 1 - tail], right[len(right) - 1 - tail]
            start, other = _first_line(before), _first_line(after)
            if not (start > old_end and other > new_end and start - old_end == other - new_end
                    and before.end_lineno - old_end == after.end_lineno - new_end):
                break
            tail += 1
        old.body, new.body = left[head:len(left) - tail], right[head:len(right) - tail]
        if top:
            top = False
            for side, body in ((old, left), (new, right)):
                # from the end of the last untouched statement above to the start of the first one below:
                # every changed line lies there, comments between statements included
                start = body[head - 1].end_lineno + 1 if head else 1
                stop = _first_line(body[len(body) - tail]) - 1 if tail else len(side.lines)
                if side.body:
                    start = min(start, _first_line(side.body[0]))
                    stop = max(stop, side.body[-1].end_lineno)
                side.span = (start, stop)
        if len(old.body) != 1 or len(new.body) != 1:
            return
        before, after = old.body[0], new.body[0]
        if not (isinstance(before, ast.ClassDef) and isinstance(after, ast.ClassDef)):
            return
        if _class_header(before) != _class_header(after):
            return
        # one class with the same heading: only its statements can differ
        old.body, new.body = before.body, after.body


def _class_header(node: ast.ClassDef) -> tuple:
    parts = list(node.bases) + list(node.keywords) + list(node.decorator_list) + list(getattr(node, "type_params", []))
    return (node.name,) + tuple(_flatten(part, masked=False)[0] for part in parts)


def _template(node: ast.JoinedStr) -> str:
    out = []
    for part in node.values:
        if isinstance(part, ast.Constant):
            out.append(str(part.value).replace("{", "{{").replace("}", "}}"))
        else:
            out.append("{%s}" % _unparse(getattr(part, "value", None)))
    return "".join(out)


def _unparse(node) -> str:
    try:
        return ast.unparse(node)
    except Exception:      # noqa: BLE001 - a node of a newer Python than the one that runs
        return "\u2026"


# ---------------------------------------------------------------------------------------- comparison

class _Comparison:
    """What the two trees have in common. ``level``: "same" (equal trees), "values" (only texts, numbers
    and True/False differ; ``pairs`` holds the differing ones), "items" (named collections gained or lost
    elements; ``items``), "structure" (anything else)."""

    def __init__(self):
        self.level = "structure"
        self.pairs: list = []       # (old slot, new slot)
        self.items: list = []
        self.new_holes = False      # an f-string of the new text holds an expression the old one did not
        self.retyped = False        # the trees differ only in the kind of some values (a number became a text)


def _unmarked(flat: tuple) -> list:
    """The description of a tree without the kinds of its values."""
    marks = (_TEXT, _NUMBER, _FLAG)
    return [_TEXT if item in marks else item for item in flat]


def _new_holes(before: _Slot, after: _Slot) -> bool:
    return bool(after.holes and Counter(after.holes) - Counter(before.holes or []))


def _compare(old: _Side, new: _Side) -> _Comparison:
    result = _Comparison()
    old_module, new_module = old.module, new.module
    old_flat, old_slots, _ = _flatten(old_module)
    new_flat, new_slots, _ = _flatten(new_module)
    if old_flat != new_flat and len(old_slots) == len(new_slots) and _unmarked(old_flat) == _unmarked(new_flat):
        result.pairs = [(before, after) for before, after in zip(old_slots, new_slots)
                        if before.kind != after.kind or before.value != after.value]
        result.retyped = True
        return result
    if old_flat != new_flat:
        old_flat, old_slots, _ = _flatten(old_module, loose=True)
        new_flat, new_slots, _ = _flatten(new_module, loose=True)
        if old_flat != new_flat:
            result.items = _item_changes(old, new)
            if result.items:
                result.level = "items"
            return result
    pairs = []
    for before, after in zip(old_slots, new_slots):
        if before.value != after.value or before.holes != after.holes:
            pairs.append((before, after))
            if _new_holes(before, after):
                result.new_holes = True
    result.pairs = pairs
    result.level = "structure" if result.new_holes else "values" if pairs else "same"
    return result


def _element_text(side: _Side, key, value, spread: str = "") -> str:
    """An element for the sentence: „GE“ → „Georgia“ for a pair of a dict, the value alone otherwise."""
    def one(node) -> str:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return quoted(shorten(node.value, SHORT // 2))
        return shorten(_segment(side.lines, node) or _unparse(node), SHORT // 2)
    if key is None:
        return spread + one(value)      # **other in a dict has no key
    return "%s \u2192 %s" % (one(key), one(value))


def _elements(node: ast.AST) -> list:
    """(key or None, value) of a collection; ``**other`` in a dict has no key."""
    if isinstance(node, ast.Dict):
        return list(zip(node.keys, node.values))
    return [(None, item) for item in node.elts]


def _plain(node) -> bool:
    """True for an element written only with values (no names, calls or other code)."""
    todo = [node]
    while todo:
        item = todo.pop()
        if item is None or isinstance(item, ast.Constant) or _negative(item):
            continue
        if isinstance(item, ast.Dict):
            todo.extend(item.keys)
            todo.extend(item.values)
        elif isinstance(item, (ast.List, ast.Tuple, ast.Set)):
            todo.extend(item.elts)
        else:
            return False
    return True


def _collection_change(old: _Side, new: _Side, before: ast.AST, after: ast.AST, name: str):
    """What happened to one collection, None when nothing did."""
    left, right = _elements(before), _elements(after)

    def keys(pairs: list) -> list:
        return [(_flatten(key, masked=False)[0] if key is not None else None, _flatten(value, masked=False)[0])
                for key, value in pairs]
    left_keys, right_keys = keys(left), keys(right)
    if left_keys == right_keys:
        return None
    codes = _opcodes(left_keys, right_keys)
    if len(codes) == 1 and codes[0][0] == "replace" and codes[0][2] - codes[0][1] == codes[0][4] - codes[0][3] == 1:
        # one element changed inside: when it is a collection itself, the change is told about that one
        (_old_key, old_value), (new_key, new_value) = left[codes[0][1]], right[codes[0][3]]
        if (isinstance(old_value, _DISPLAYS) and type(old_value) is type(new_value)
                and left_keys[codes[0][1]][0] == right_keys[codes[0][3]][0]):
            label = name
            if isinstance(new_key, ast.Constant) and isinstance(new_key.value, (str, int)):
                label = "%s \u203a %s" % (name, new_key.value)
            return _collection_change(old, new, old_value, new_value, label)
    spread = "**" if isinstance(after, ast.Dict) else ""
    removed, added, code_lines, lines = [], [], [], []
    for _tag, i1, i2, j1, j2 in codes:
        removed.extend(_element_text(old, key, value, spread) for key, value in left[i1:i2])
        for key, value in right[j1:j2]:
            added.append(_element_text(new, key, value, spread))
            first = key if key is not None else value
            lines.append(first.lineno)
            if not (_plain(key) and _plain(value)):
                code_lines.extend(range(first.lineno, value.end_lineno + 1))
    return {"name": name, "shape": _SHAPES[type(after)], "before": len(left), "after": len(right),
            "added": added, "removed": removed, "line": lines[0] if lines else after.lineno,
            "moved": Counter(left_keys) == Counter(right_keys), "code_lines": code_lines}


def _item_changes(old: _Side, new: _Side) -> list:
    """Changes of named collections when nothing else in the file differs; [] otherwise."""
    old_module, new_module = old.module, new.module
    old_cut, new_cut = _named_collections(old_module), _named_collections(new_module)
    if not old_cut or not new_cut:
        return []
    old_flat, _, old_found = _flatten(old_module, masked=False, cut=old_cut)
    new_flat, _, new_found = _flatten(new_module, masked=False, cut=new_cut)
    if old_flat != new_flat or len(old_found) != len(new_found):
        return []
    out = []
    for before, after in zip(old_found, new_found):
        change = _collection_change(old, new, before, after, new_cut[id(after)])
        if change:
            out.append(change)
    return out


# ------------------------------------------------------------------------------------------- tokens

def _tokens(text: str, shift: int = 0) -> list:
    """(type, text, line, column, end column, end line) of every token, the lines moved by ``shift``; what
    was read before an error of the tokenizer is kept."""
    out = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            out.append((token.type, token.string, token.start[0] + shift, token.start[1], token.end[1],
                        token.end[0] + shift))
    except Exception:      # noqa: BLE001 - the tokenizer is stricter than the parser in rare cases
        pass
    return out


def _code_tokens(tokens: list) -> list:
    """(mark, line) of the tokens that are code: comments and line breaks inside brackets are left out,
    texts, numbers and True/False are replaced by a mark, so two lists differ only when the code does."""
    out: list = []
    for kind, string, line, _start, _end, _last in tokens:
        name = tokenize.tok_name.get(kind, "")
        if kind in (tokenize.COMMENT, tokenize.NL, tokenize.ENDMARKER) or name.endswith("STRING_MIDDLE"):
            # the text between the holes of an f-string (Python 3.12 and newer) is a value, not code
            continue
        if name.endswith("STRING_END"):
            continue
        if kind == tokenize.STRING:
            mark = _TEXT
            prefix = re.match(r"[A-Za-z]*", string).group(0).lower()
            if "f" in prefix or "t" in prefix:
                # before Python 3.12 an f-string is one token: its holes are code, the rest is text
                mark = (_TEXT, tuple(re.findall(r"\{[^{}]*\}", string.replace("{{", "").replace("}}", ""))))
        elif name.endswith("STRING_START"):
            mark = _TEXT
        elif kind == tokenize.NUMBER:
            mark = _NUMBER
            if out and out[-1][0] == "-":
                before = out[-2][0] if len(out) > 1 else _LAYOUT[tokenize.NEWLINE]
                if before in _UNARY_AFTER or before in _LAYOUT.values() or keyword.iskeyword(before):
                    out.pop()       # the minus sign of a negative number belongs to the number
        elif kind == tokenize.NAME and string in ("True", "False"):
            mark = _FLAG
        elif kind in _LAYOUT:
            mark = _LAYOUT[kind]
        else:
            mark = string
        out.append((mark, line))
    return out


def _code_lines(old: _Side, new: _Side, hunks: list) -> tuple:
    """(lines of the new text where the code differs, not only a text, a number or a comment; True when code
    was only removed)."""
    old_by_line: dict = {}
    new_by_line: dict = {}
    total = len(new.lines)
    for mark, line in _code_tokens(old.tokens()):
        old_by_line.setdefault(line, []).append(mark)
    for mark, line in _code_tokens(new.tokens()):
        new_by_line.setdefault(line, []).append(mark)
    found = set()
    written = False
    for tag, i1, i2, j1, j2 in hunks:
        left = [mark for line in range(i1 + 1, i2 + 1) for mark in old_by_line.get(line, [])]
        right = [(mark, line) for line in range(j1 + 1, j2 + 1) for mark in new_by_line.get(line, [])]
        marks = [mark for mark, _line in right]
        if left == marks:
            continue
        here = set()
        for kind, _a1, _a2, b1, b2 in _opcodes(left, marks):
            if kind == "delete":
                here.add(right[min(b1, len(right) - 1)][1] if right else 0)
            else:
                written = True
                here.update(line for _mark, line in right[b1:b2])
        here.discard(0)
        # removed code leaves no line of its own: the line that now stands in its place is given
        found.update(here or {max(1, min(j1 + 1, total))})
    return sorted(found), bool(found) and not written


def _notation(old: _Side, new: _Side) -> str:
    """The sentence for two texts with the same tree."""
    before, after = old.tokens(), new.tokens()
    skipped = (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)

    def code(tokens: list) -> list:
        return [(kind, string) for kind, string, *_ in tokens if kind not in skipped]

    def comments(tokens: list) -> list:
        return [string for kind, string, *_ in tokens if kind == tokenize.COMMENT]
    if not before or not after or code(before) != code(after):
        return "Změněn jen zápis (například závorky nebo uvozovky), ne obsah. " + UNCHANGED
    if comments(before) != comments(after):
        return "Změněn jen komentář nebo popis. " + UNCHANGED
    return "Změněny jen mezery nebo prázdné řádky. " + UNCHANGED


# ------------------------------------------------------------------------------------------ describe

def _result(kind: str, sentence: str, lines: list, values=None, items=None, code_lines=None) -> dict:
    return {"kind": kind, "sentence": sentence, "values": values or [], "items": items, "lines": lines,
            "code_lines": code_lines or []}


def _name_text(name: str) -> str:
    if not name:
        return ""
    return " " + (name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", name) else quoted(shorten(name, SHORT // 2)))


def _value_sentence(value: dict) -> str:
    kind, line = value["kind"], value["line"]
    if kind == "text":
        old, new = _short_pair(value["old"], value["new"])
        return "Změněn text na ř. %d: %s \u2192 %s." % (line, quoted(old), quoted(new))
    lead = "Změněno číslo" if kind == "number" else "Změněn přepínač"
    return "%s%s na ř. %d: %s \u2192 %s." % (lead, _name_text(value["name"]), line, shorten(value["old"]),
                                             shorten(value["new"]))


def _values(old: _Side, new: _Side, pairs: list) -> list:
    out = []
    for before, after in pairs:
        found = new.literal(after) or {}
        out.append({"line": after.node.lineno, "kind": after.kind, "name": found.get("name", ""),
                    "old": old.shown(before), "new": new.shown(after), "comment": found.get("comment", ""),
                    "doc": bool(after.doc or found.get("doc"))})
    return out


def _item_sentence(change: dict) -> str:
    def listed(items: list, one: str, more: str) -> str:
        if not items:
            return ""
        shown = ", ".join(items[:LISTED_ITEMS])
        rest = len(items) - LISTED_ITEMS
        if rest > 0:
            shown += " a %d %s" % (rest, plural(rest, "další", "další", "dalších"))
        return ", %s: %s" % (one if len(items) == 1 else more, shown)
    after = change["after"]
    word = plural(after, "položka", "položky", "položek")
    if change["moved"]:
        return "%s: %d %s, změněno pořadí." % (change["name"], after, word)
    return "%s: %d \u2192 %d %s%s%s." % (change["name"], change["before"], after, word,
                                        listed(change["added"], "nová", "nové"),
                                        listed(change["removed"], "odebrána", "odebrané"))


def _structure_sentence(code_lines: list, removed: bool = False) -> str:
    where = _line_list(code_lines)
    if removed and where.startswith("ř."):
        return "Odebrán kód u %s. %s" % (where, NOT_CHECKED)
    return "Změněn kód%s (ne jen text nebo číslo). %s" % (" na " + where if where else "", NOT_CHECKED)


def _retyped_sentence(old_kind: str, value: dict) -> str:
    """A number that became a text (or the other way round) is one value, and still not the same code."""
    def shown(kind: str, text: str) -> str:
        return quoted(shorten(text, SHORT // 2)) if kind == "text" else shorten(text, SHORT // 2)
    instead = {"text": "textu", "number": "čísla", "flag": "přepínače"}[old_kind]
    now = {"text": "text", "number": "číslo", "flag": "přepínač"}[value["kind"]]
    return "Na ř. %d je místo %s %s %s %s (jiný druh hodnoty, ne jen jiná hodnota). %s" % (
        value["line"], instead, shown(old_kind, value["old"]), now, shown(value["kind"], value["new"]), NOT_CHECKED)


def _describe_python(old_text: str, new_text: str, hunks: list, lines: list) -> dict:
    old_tree, new_tree = _parse(old_text), _parse(new_text)
    if old_tree is None or new_tree is None:
        return _result("other", _count_sentence(hunks), lines)
    old, new = _Side(old_text, old_tree), _Side(new_text, new_tree)
    _narrow(old, new, hunks)
    found = _compare(old, new)
    if found.level == "same":
        return _result("comment", _notation(old, new), lines)
    if found.level == "items":
        public = [{key: change[key] for key in ("name", "shape", "before", "after", "added", "removed", "line")}
                  for change in found.items]
        code_lines = sorted({line for change in found.items for line in change["code_lines"]})
        result = _result("item", " ".join(_item_sentence(change) for change in found.items), lines,
                         items=public[0], code_lines=code_lines)
        result["all_items"] = public
        return result
    values = _values(old, new, found.pairs)
    if found.level == "structure":
        code_lines, removed = _code_lines(old, new, hunks)
        # an expression added to an f-string is code even where the tokenizer reads the f-string as one text
        code_lines = sorted(set(code_lines) | {after.node.lineno for before, after in found.pairs
                                               if _new_holes(before, after)}) or lines
        sentence = _structure_sentence(code_lines, removed)
        if found.retyped and len(found.pairs) == 1 and found.pairs[0][0].kind != found.pairs[0][1].kind:
            sentence = _retyped_sentence(found.pairs[0][0].kind, values[0])
        return _result("structure", sentence, lines, values=values, code_lines=code_lines)
    real = [value for value in values if not value["doc"]]
    if not real:
        sentence = "Změněn jen komentář nebo popis. " + UNCHANGED
        if "__doc__" in new_text:
            # the one case where a description is also a value of the program
            sentence = ("Změněn jen popis. Kód v tomto souboru popisy čte (__doc__), změna se tedy může někde "
                        "zobrazit.")
        return _result("comment", sentence, lines, values=values)
    if len(real) == 1:
        return _result(real[0]["kind"], "%s %s" % (_value_sentence(real[0]), REST), lines, values=values)
    count = len(real)
    where = _line_list([value["line"] for value in real])
    where = "na " + where if where.endswith("řádcích") else where
    sentence = "%s %d %s (%s). %s" % (plural(count, "Změněna", "Změněny", "Změněno"), count,
                                     plural(count, "hodnota", "hodnoty", "hodnot"), where, REST)
    return _result("values", sentence, lines, values=values)


def describe(path: str, old: str, new: str) -> dict:
    """What kind of change the edit is.

    Returns {"kind": "none" | "comment" | "text" | "number" | "flag" | "values" | "item" | "structure" |
    "other", "sentence": Czech, "values": [{"line", "kind", "name", "old", "new", "comment", "doc"}],
    "items": None or {"name", "shape", "before", "after", "added", "removed", "line"},
    "lines": changed lines of the new text (removed lines are given by the line that stands in their place),
    "code_lines": lines of the new text whose code changed, not only a value or a comment}.
    Kind "item" also has "all_items": the same record for every collection that changed ("items" is the first).
    Line ends are compared as \\n; a Python file that does not parse is "other"."""
    old_text, new_text = _text(old), _text(new)
    if old_text == new_text:
        return _result("none", "Beze změny.", [])
    try:
        hunks = _hunks(old_text, new_text)
        lines = _changed_lines(hunks, len(new_text.split("\n")))
    except Exception:      # noqa: BLE001
        hunks, lines = [], []
    lowered = path.lower() if isinstance(path, str) else ""
    if lowered.endswith(PROSE_EXTENSIONS):
        return _result("comment", "Soubor je popis pro lidi. " + UNCHANGED, lines)
    if lowered.endswith(PYTHON_EXTENSIONS):
        try:
            return _describe_python(old_text, new_text, hunks, lines)
        except Exception:      # noqa: BLE001 - the content of a file must never stop a save
            pass
    return _result("other", _count_sentence(hunks) if hunks else "Soubor se změnil.", lines)


# --------------------------------------------------------------------------------------------- traps

def _trap(line: int, message: str) -> dict:
    return {"line": max(1, int(line or 1)), "column": 0, "message": "ř. %d: %s" % (line, message), "detail": "",
            "severity": "warning"}


def _callee(node) -> tuple:
    """(name, True when called as a bare name) of a call, ("", False) for anything else."""
    if not isinstance(node, ast.Call):
        return "", False
    if isinstance(node.func, ast.Name):
        return node.func.id, True
    if isinstance(node.func, ast.Attribute):
        return node.func.attr, False
    return "", False


def _may_return_nothing(node) -> bool:
    returns = getattr(node, "returns", None)
    if returns is None:
        return False
    if isinstance(returns, ast.Constant) and isinstance(returns.value, str):
        written = returns.value
    else:
        written = _unparse(returns)
    return written.strip() != "None" and bool(re.search(r"\b(None|Optional)\b", written))


def _returns_nothing(name: str, sources: dict) -> bool:
    """True when the project defines the name exactly once, as a function whose return annotation allows
    None. The definitions are counted in the text first, so only one file has to be parsed."""
    if not name.isidentifier():
        return False
    pattern = re.compile(r"^[ \t]*(?:(?:async[ \t]+)?def|class)[ \t]+%s\b" % re.escape(name), re.MULTILINE)
    holder = None
    count = 0
    for path, text in sources.items():
        if not isinstance(text, str) or name not in text:
            continue
        found = len(pattern.findall(text))
        if found:
            count += found
            holder = text
        if count > 1:
            return False
    if count != 1:
        return False
    tree = _parse(_text(holder))
    if tree is None:
        return False
    defined = [node for node in ast.walk(tree) if isinstance(node, _FUNCTIONS) and node.name == name]
    return len(defined) == 1 and _may_return_nothing(defined[0])


def _nodes_on(tree: ast.AST, lines: set) -> list:
    """Nodes whose lines include one of the given lines, in the order of the text."""
    ordered = sorted(lines)
    out = []
    for node in ast.walk(tree):
        first = getattr(node, "lineno", None)
        if first is None:
            continue
        last = getattr(node, "end_lineno", None) or first
        index = bisect.bisect_left(ordered, first)
        if index < len(ordered) and ordered[index] <= last:
            out.append(node)
    out.sort(key=lambda node: (node.lineno, node.col_offset))
    return out


def _proves(test, key: str) -> bool:
    """True when a condition that holds means the value written as `key` is not empty."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return any(_proves(value, key) for value in test.values)
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], (ast.IsNot, ast.NotEq)) \
            and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None:
        return ast.dump(test.left) == key
    return ast.dump(test) == key


def _guarded(side, node, parents: dict) -> bool:
    """True when the comparison is reached only after the same value was found not to be empty:
    ``x is not None and x > 1``, ``x and x > 1``, the same under an ``if`` or in the filter of a list."""
    key = ast.dump(side)
    child = node
    parent = parents.get(id(child))
    while parent is not None and not isinstance(parent, _FUNCTIONS + (ast.Lambda, ast.ClassDef)):
        if isinstance(parent, ast.BoolOp) and isinstance(parent.op, ast.And):
            for value in parent.values:
                if value is child:
                    break
                if _proves(value, key):
                    return True
        elif isinstance(parent, (ast.If, ast.While)):
            if any(item is child for item in parent.body) and _proves(parent.test, key):
                return True
        elif isinstance(parent, ast.IfExp):
            if parent.body is child and _proves(parent.test, key):
                return True
        elif isinstance(parent, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            inside = child is getattr(parent, "elt", None) or child is getattr(parent, "key", None) \
                or child is getattr(parent, "value", None)
            if inside and any(_proves(test, key) for generator in parent.generators for test in generator.ifs):
                return True
        elif isinstance(parent, ast.comprehension):
            for test in parent.ifs:
                if test is child:
                    break
                if _proves(test, key):
                    return True
        child = parent
        parent = parents.get(id(child))
    return False


def _compare_traps(nodes: list, sources: dict, signatures, tree=None) -> list:
    out = []
    known: dict = {}
    parents = None
    for node in nodes:
        if not isinstance(node, ast.Compare):
            continue
        sides = [node.left] + list(node.comparators)
        for index, operator in enumerate(node.ops):
            if not isinstance(operator, _ORDERING):
                continue
            for side, other in ((sides[index], sides[index + 1]), (sides[index + 1], sides[index])):
                name, bare = _callee(side)
                if not name:
                    continue
                if not bare:
                    listed = signatures.get(name) if isinstance(signatures, dict) else None
                    origin = listed[0].get("origin") if listed and isinstance(listed[0], dict) else ""
                    if name in _COMMON_METHODS or origin == "override":
                        continue
                if name not in known:
                    known[name] = _returns_nothing(name, sources)
                if not known[name]:
                    continue
                if tree is not None:
                    if parents is None:
                        parents = {id(child): parent for parent in ast.walk(tree)
                                   for child in ast.iter_child_nodes(parent)}
                    if _guarded(side, node, parents):
                        continue
                number = _is_number(other) or _negative(other)
                what = "porovnání s číslem" if number else "porovnání"
                remedy = " Zápis (%s(…) or 0) použije místo prázdné hodnoty nulu." % name if number else ""
                out.append(_trap(side.lineno, "%s může vrátit prázdnou hodnotu; %s by v tom případě program "
                                              "zastavilo.%s" % (name, what, remedy)))
    return out


def _date_part(node):
    """(part, sign, amount) for ``x.month - 1`` and the like, None for anything else."""
    if not isinstance(node, ast.BinOp) or not isinstance(node.op, (ast.Add, ast.Sub)):
        return None
    sides = [(node.left, node.right)]
    if isinstance(node.op, ast.Add):
        sides.append((node.right, node.left))
    for part, amount in sides:
        # only an attribute (today.month): a bare name may hold anything, a position counted from 0 included
        name = part.attr if isinstance(part, ast.Attribute) else ""
        if name in _DATE_PARTS and _is_number(amount) and isinstance(amount.value, int) and amount.value > 0:
            return name, "+" if isinstance(node.op, ast.Add) else "\u2212", amount.value
    return None


def _date_message(part: str, sign: str, amount: int, day_carried: bool) -> str:
    stops = "den a měsíc mimo rozsah program zastaví"
    if part == "month":
        if sign == "+":
            result = "v prosinci 13" if amount == 1 else "na konci roku číslo větší než 12"
        else:
            result = "v lednu 0" if amount == 1 else "na začátku roku číslo menší než 1"
        return "měsíc %s %d dává %s, %s. Posun o měsíc potřebuje výpočet, který přechází přes rok." % (
            sign, amount, result, stops)
    if part == "day":
        if sign == "+":
            result = "na konci měsíce den, který v měsíci není"
        else:
            result = "prvního dne v měsíci 0" if amount == 1 else "na začátku měsíce číslo menší než 1"
        return "den %s %d dává %s, %s. Posun o den potřebuje výpočet, který přechází přes měsíc." % (
            sign, amount, result, stops)
    if not day_carried:
        return ""
    return ("rok %s %d se stejným dnem a měsícem dává pro 29. února datum, které neexistuje; program by se v ten "
            "den zastavil." % (sign, amount))


def _date_traps(nodes: list) -> list:
    out = []
    for node in nodes:
        name, _bare = _callee(node)
        if name in _DATE_CALLS:
            given = [(index, value) for index, value in enumerate(node.args[:3])]
            given += [(_DATE_PARTS[key.arg], key.value) for key in node.keywords if key.arg in _DATE_PARTS]
        elif name == "replace":
            # value.replace(month=...) of a date; str.replace has no such named arguments
            given = [(_DATE_PARTS[key.arg], key.value) for key in node.keywords if key.arg in _DATE_PARTS]
        else:
            continue
        days = [value for index, value in given if index == 2]
        # a day that is carried over (not a fixed number up to 28) can be 29 February
        carried = name == "replace" and not days or any(
            not (_is_number(value) and isinstance(value.value, int) and value.value <= 28) for value in days)
        for _index, value in given:
            found = _date_part(value)
            if found is None:
                continue
            message = _date_message(found[0], found[1], found[2], carried)
            if message:
                out.append(_trap(value.lineno, message))
    return out


def _format_fields(value: str) -> Counter:
    """Placeholders of a text that is not an f-string: {name}, {} and %s."""
    found: Counter = Counter()
    for match in _FORMAT_FIELD.finditer(value):
        name = match.group(1)
        if name is None:
            continue        # {{ and }} are braces of the text
        if name.isdigit() or not name:
            # \d{3} and [a-z]{2} are counts of a search pattern, not places for a value
            before = value[max(0, match.start() - 2):match.start()]
            if name and (before[-1:] in ("]", ")", ".") or (len(before) == 2 and before[0] == "\\")):
                continue
        found["{%s}" % name] += 1
    if not _DATE_FORMAT.search(value):
        for match in _PERCENT_FIELD.finditer(value):
            if match.group(0) == "%%":
                continue
            found["%%(%s)s" % match.group(1) if match.group(1) else "%s"] += 1
    return found


def _fields(slot: _Slot, shown: dict) -> Counter:
    """Placeholders of a text; ``shown`` receives how each one is written."""
    node = slot.node
    found: Counter = Counter()
    if isinstance(node, ast.JoinedStr):
        for hole in _holes(node):
            # the same expression with another number in it is still the same inserted value
            key = _flatten(hole)[0]
            found[key] += 1
            shown.setdefault(key, "{%s}" % _unparse(hole))
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        found = _format_fields(node.value)
        for key in found:
            shown.setdefault(key, key)
    return found


def _joined(items: list) -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " a " + items[-1]


def _field_message(before: Counter, after: Counter, shown: dict) -> str:
    lost = sorted(shown[key] for key in before if not after[key])
    extra = sorted(shown[key] for key in after if not before[key])
    parts = []
    if lost:
        parts.append("text obsahoval %s %s; v novém textu %s" % (
            "vloženou hodnotu" if len(lost) == 1 else "vložené hodnoty", _joined(lost),
            "chybí" if not extra else "chybí a je v něm navíc " + _joined(extra)))
    elif extra:
        parts.append("v novém textu je navíc %s %s; původní text %s neměl" % (
            "vložená hodnota" if len(extra) == 1 else "vložené hodnoty", _joined(extra),
            "ji" if len(extra) == 1 else "je"))
    for key in sorted((key for key in before if after[key] and after[key] != before[key]), key=lambda key: shown[key]):
        parts.append("vložená hodnota %s byla v textu %d\u00d7, v novém textu je %d\u00d7" % (
            shown[key], before[key], after[key]))
    return "; ".join(parts) + "." if parts else ""


def _field_traps(pairs: list) -> list:
    out = []
    for before, after in pairs:
        if after.kind != "text" or before.kind != "text" or after.doc:
            continue
        shown: dict = {}
        message = _field_message(_fields(before, shown), _fields(after, shown), shown)
        if message:
            out.append(_trap(after.node.lineno, message))
    return out


def _fields_possible(old_text: str, new: _Side, hunks: list) -> bool:
    """False when no changed line of either text holds a sign that a placeholder is written with."""
    old_lines = old_text.split("\n")
    for _tag, i1, i2, j1, j2 in hunks:
        if any("{" in line or "%" in line for line in old_lines[i1:i2] + new.lines[j1:j2]):
            return True
    return False


def _line_pairs(old: _Side, new: _Side, hunks: list) -> list:
    """Texts of changed lines paired line by line: used when the trees differ too much to pair every value."""
    def texts(side: _Side) -> dict:
        _flat, slots, _ = _flatten(side.module)
        by_line: dict = {}
        for slot in slots:
            if slot.kind == "text":
                by_line.setdefault(slot.node.lineno, []).append(slot)
        return by_line
    before, after = None, None
    out = []
    for tag, i1, i2, j1, j2 in hunks:
        if tag != "replace" or i2 - i1 != j2 - j1:
            continue
        if before is None:
            before, after = texts(old), texts(new)
        for offset in range(i2 - i1):
            left, right = before.get(i1 + offset + 1, []), after.get(j1 + offset + 1, [])
            if len(left) == len(right):
                out.extend((a, b) for a, b in zip(left, right)
                           if a.value != b.value or isinstance(b.node, ast.JoinedStr))
    return out


def _number_groups(tokens: list, lines: set) -> list:
    """Runs of whole numbers joined by commas with no space, on the given lines: [[token index, ...], ...]."""
    out = []
    index = 0
    while index < len(tokens):
        kind, string, line, _start, end, last = tokens[index]
        run = [index]
        if kind == tokenize.NUMBER and _DIGITS.fullmatch(string) and line in lines:
            while (run[-1] + 2 < len(tokens) and tokens[run[-1] + 1][1] == ","
                   and tokens[run[-1] + 1][2] == line and tokens[run[-1] + 1][3] == tokens[run[-1]][4]
                   and tokens[run[-1] + 2][0] == tokenize.NUMBER and _DIGITS.fullmatch(tokens[run[-1] + 2][1])
                   and tokens[run[-1] + 2][2] == line and tokens[run[-1] + 2][3] == tokens[run[-1] + 1][4]
                   and tokens[run[-1]][5] == line):
                run.append(run[-1] + 2)
        if len(run) > 1:
            out.append(run)
        index = run[-1] + 1
    return out


def _thousands(strings: list) -> bool:
    return bool(_GROUP_START.fullmatch(strings[0])) and all(_THREE_DIGITS.fullmatch(item) for item in strings[1:])


def _comma_message(strings: list) -> str:
    written = ",".join(strings)
    values = [str(int(item)) for item in strings]
    count = len(strings)
    lead = "zápis %s jsou v kódu %s čísla (%s)" % (written, _COUNT_WORDS.get(count, str(count)), _joined(values))
    if count > 4:
        lead = "zápis %s je v kódu %d čísel (%s)" % (written, count, _joined(values))
    if _thousands(strings):
        return "%s; číslo se píše bez čárky: %s." % (lead, "".join(strings))
    if count == 2:
        return "%s; desetinné číslo se píše s tečkou: %s." % (lead, ".".join(strings))
    return ""


def _loose_tuples(tree: ast.AST, text_lines: list) -> dict:
    """(line, column in bytes) of a number -> True, for numbers that close a group typed as one number: the
    last element of a tuple written without brackets whose previous element ends with a number too."""
    out = {}
    targets = set()
    skipped = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, (ast.Tuple, ast.List)) and isinstance(node.value, ast.Tuple):
                    targets.add(id(node.value))     # a, b = 1,200 is two values for two names
        elif isinstance(node, ast.Subscript):
            skipped.add(id(node.slice))             # table[1,200] is a row and a column
            skipped.add(id(getattr(node.slice, "value", None)))
        elif isinstance(node, (ast.For, ast.comprehension)):
            skipped.add(id(node.iter))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Tuple) or id(node) in targets or id(node) in skipped or len(node.elts) < 2:
            continue
        if not isinstance(getattr(node, "ctx", None), ast.Load):
            continue
        try:
            opening = text_lines[node.lineno - 1].encode("utf-8")[node.col_offset:node.col_offset + 1]
        except Exception:      # noqa: BLE001
            continue
        if opening == b"(":
            continue
        for element in node.elts[1:]:
            if _is_number(element):
                out[(element.lineno, element.col_offset)] = True
    return out


def _comma_traps(old: _Side, new: _Side, hunks: list, added: set) -> list:
    """20,000 typed where one number belongs."""
    tokens = new.tokens()
    groups = _number_groups(tokens, added)
    if not groups:
        return []
    out = []
    old_marks: dict = {}
    for mark, line in _code_tokens(old.tokens()):
        old_marks.setdefault(line, []).append(mark)
    loose = None
    for run in groups:
        strings = [tokens[index][1] for index in run]
        line = tokens[run[0]][2]
        message = _comma_message(strings)
        if not message:
            continue
        # one number stood there before: the old lines read the same once the group counts as one number
        replaced = False
        for tag, i1, i2, j1, j2 in hunks:
            if tag != "replace" or not j1 < line <= j2:
                continue
            members = set(run[1:]) | {index - 1 for index in run[1:]}
            kept = [token for index, token in enumerate(tokens) if index not in members]
            merged = [mark for mark, number in _code_tokens(kept) if j1 < number <= j2]
            before = [mark for number in range(i1 + 1, i2 + 1) for mark in old_marks.get(number, [])]
            replaced = merged == before
        if not replaced:
            if not _thousands(strings):
                continue
            if loose is None:
                loose = _loose_tuples(new.tree, new.lines)
            last = tokens[run[-1]]
            column = len(new.lines[last[2] - 1][:last[3]].encode("utf-8"))
            if (last[2], column) not in loose:
                continue
        out.append(_trap(line, message))
    return out


def _key_traps(nodes: list, added: set, names: dict) -> list:
    """A key written twice in one dict: Python keeps the last one without a word."""
    out = []
    for node in nodes:
        if not isinstance(node, ast.Dict):
            continue
        seen: dict = {}
        for key in node.keys:
            if not isinstance(key, ast.Constant) or isinstance(key.value, (bytes, type(None), type(Ellipsis))):
                continue
            mark = (type(key.value).__name__, key.value)
            first = seen.setdefault(mark, key)
            if first is key or not ({key.lineno, first.lineno} & added):
                continue
            shown = quoted(shorten(key.value, SHORT // 2)) if isinstance(key.value, str) else repr(key.value)
            name = names.get(id(node), "")
            where = " (ř. %d a %d)" % (first.lineno, key.lineno) if first.lineno != key.lineno else ""
            out.append(_trap(key.lineno, "klíč %s je ve slovníku%s dvakrát%s; platí jen poslední zápis." % (
                shown, " " + name if name else "", where)))
    return out


def traps(path: str, old: str, new: str, signatures: dict | None = None,
          sources: dict[str, str] | None = None) -> list[dict]:
    """Known shapes of mistakes on the lines the edit changed or added (Python only).

    Each {"line", "column": 0, "message", "detail": "", "severity": "warning"}; [] when nothing is found
    or the new text does not parse. ``sources`` ({path: text} of the project) tells which functions may
    return None; ``signatures`` (pyfacts.signatures) which methods come from outside the project."""
    try:
        return _traps(path, old, new, signatures, sources)
    except Exception:      # noqa: BLE001 - a hint that cannot be computed is left out
        return []


def _traps(path, old, new, signatures, sources) -> list:
    if not isinstance(path, str) or not path.lower().endswith(PYTHON_EXTENSIONS):
        return []
    old_text, new_text = _text(old), _text(new)
    if old_text == new_text:
        return []
    new_tree = _parse(new_text)
    if new_tree is None:
        return []
    hunks = _hunks(old_text, new_text)
    added = _added_lines(hunks)
    if not added:
        return []
    new_side = _Side(new_text, new_tree)
    nodes = _nodes_on(new_tree, added)
    project = dict(sources) if isinstance(sources, dict) else {}
    project[path] = new_text
    found = _compare_traps(nodes, project, signatures, new_tree)
    found += _date_traps(nodes)
    found += _key_traps(nodes, added, _named_collections(new_tree))
    fields = _fields_possible(old_text, new_side, hunks)
    commas = any(_COMMA_PAIR.search(new_side.lines[line - 1]) for line in added)
    if fields or commas:
        # both need the old text read as code; most edits need neither
        old_tree = _parse(old_text)
        old_side = _Side(old_text, old_tree if old_tree is not None else ast.Module(body=[], type_ignores=[]))
        if old_tree is not None:
            _narrow(old_side, new_side, hunks)
        if commas:
            found += _comma_traps(old_side, new_side, hunks, added)
        if fields and old_tree is not None:
            compared = _compare(old_side, new_side)
            found += _field_traps(compared.pairs or _line_pairs(old_side, new_side, hunks))
    seen = set()
    out = []
    for item in sorted(found, key=lambda item: item["line"]):
        if (item["line"], item["message"]) not in seen:
            seen.add((item["line"], item["message"]))
            out.append(item)
    return out


# -------------------------------------------------------------------------------- changed characters

def _prefix(left: str, right: str) -> int:
    count = 0
    limit = min(len(left), len(right))
    while count < limit and left[count] == right[count]:
        count += 1
    return count


def _units(value: str, count: int) -> int:
    """Position counted the way JavaScript counts it (a character outside the basic plane is two units)."""
    if value.isascii():
        return count
    return count + sum(1 for char in value[:count] if ord(char) > 0xFFFF)


def inline(old_line: str, new_line: str) -> dict:
    """Where two lines differ: {"prefix": length of the common start, "old_end", "new_end": end of the
    differing middle in each line}. The common end never overlaps the common start. Positions are counted
    as the page counts them (UTF-16 units), which for ordinary text is the number of characters."""
    old_line = old_line if isinstance(old_line, str) else ""
    new_line = new_line if isinstance(new_line, str) else ""
    prefix = _prefix(old_line, new_line)
    suffix = 0
    limit = min(len(old_line), len(new_line)) - prefix
    while suffix < limit and old_line[len(old_line) - 1 - suffix] == new_line[len(new_line) - 1 - suffix]:
        suffix += 1
    return {"prefix": _units(old_line, prefix), "old_end": _units(old_line, len(old_line) - suffix),
            "new_end": _units(new_line, len(new_line) - suffix)}


def pair_rows(rows: list[dict]) -> list[dict]:
    """Rows of history.diff_lines with "mark": [start, end] added to every removed row that is followed by
    its added counterpart (k removed rows directly followed by k added ones) and to that counterpart: the
    range of characters in which the two differ. Other rows are returned as they are; the input list and
    its rows are not changed."""
    if not isinstance(rows, list):
        return []
    out = [dict(row) if isinstance(row, dict) else row for row in rows]

    def kind(index: int) -> str:
        row = out[index] if index < len(out) else None
        return row.get("kind", "") if isinstance(row, dict) else ""
    index = 0
    while index < len(out):
        if kind(index) != "del":
            index += 1
            continue
        first = index
        while kind(index) == "del":
            index += 1
        middle = index
        while kind(index) == "add":
            index += 1
        count = middle - first
        if index - middle != count:
            continue
        for offset in range(count):
            removed, added = out[first + offset], out[middle + offset]
            found = inline(removed.get("text", ""), added.get("text", ""))
            removed["mark"] = [found["prefix"], found["old_end"]]
            added["mark"] = [found["prefix"], found["new_end"]]
    return out
