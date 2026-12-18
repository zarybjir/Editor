"""What one line of Python is, in facts a person who does not program can read.

``explain`` names the kind of the line, the blocks it lies in, the signs written on it and where every name read
on it comes from; ``unused_defaults`` lists module-level numbers whose change has no effect. Everything is read
from the text with ``ast``: nothing is run, nothing is guessed (a link found only by name is marked
"pravděpodobně"), and no function raises because of the content of a file. The module explains code; it never
suggests how to write it.
"""
from __future__ import annotations

import ast
import builtins
import re
import sys
import threading
from collections import OrderedDict

from . import pyfacts

_LINE_END = re.compile(r"\r\n|\r|\n")
_LINE_BREAK = re.compile(r"\s*[\r\n]+\s*")
_SENTENCE = re.compile(r"(.+?[.!?])(?=\s+[A-Z`\"'(\[]|\s*$)", re.S)
_DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
_ELEMENT = re.compile(r"(?:[A-Za-z_.]*\.)?(?:list|List|set|Set|frozenset|FrozenSet|Sequence|Iterable|Iterator|"
                      r"Collection|tuple|Tuple)\[(.+?)(?:,\s*\.\.\.)?\]")
_OPTIONAL = re.compile(r"\bNone\b|\bOptional\b")
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_FORS = (ast.For, ast.AsyncFor)
_WITHS = (ast.With, ast.AsyncWith)
_TRIES = tuple(kind for kind in (ast.Try, getattr(ast, "TryStar", None)) if kind is not None)
_MATCH = getattr(ast, "Match", None)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_DISPLAYS = (ast.Dict, ast.List, ast.Tuple, ast.Set)
_OLD_PARSER = sys.version_info < (3, 12)       # positions inside f-strings are not reliable there
_STDLIB = frozenset(getattr(sys, "stdlib_module_names", ())) or frozenset({
    "abc", "argparse", "collections", "csv", "dataclasses", "datetime", "decimal", "enum", "functools", "importlib",
    "io", "itertools", "json", "logging", "math", "os", "pathlib", "re", "shutil", "subprocess", "sys", "tempfile",
    "threading", "time", "typing", "unittest", "uuid"})
_COMMON_METHODS = frozenset(name for kind in (str, bytes, list, dict, set, frozenset, tuple, int, float, object)
                            for name in dir(kind))
_PLAIN_DECORATORS = frozenset({"staticmethod", "classmethod"})
_SOURCE_LIMIT = 100
_HELPER_LIMIT = 40
_STRICT = False        # the tests switch it on: an error inside one part of the answer is then raised, not hidden

_TYPE_WORDS = {
    "int": "celé číslo", "float": "desetinné číslo", "str": "text", "bool": "ano/ne", "list": "seznam",
    "List": "seznam", "dict": "slovník", "Dict": "slovník", "Mapping": "slovník", "tuple": "neměnný seznam",
    "Tuple": "neměnný seznam", "set": "množina", "Set": "množina", "frozenset": "neměnná množina", "bytes": "bajty",
    "date": "datum", "datetime": "datum s časem", "time": "čas", "timedelta": "délka času", "Path": "cesta k souboru",
    "Decimal": "přesné desetinné číslo", "object": "cokoli", "Any": "cokoli", "Callable": "funkce",
    "Iterable": "řada položek", "Sequence": "řada položek", "Iterator": "řada položek", "None": "prázdná hodnota",
}
_BUILTIN_WORDS = {
    "len": "počet položek", "sum": "součet", "min": "nejmenší hodnota", "max": "největší hodnota",
    "abs": "hodnota bez znaménka", "round": "zaokrouhlení", "sorted": "seřazená kopie",
    "reversed": "položky v opačném pořadí", "enumerate": "položky i s jejich pořadím", "range": "řada celých čísel",
    "zip": "spojení více seznamů po položkách", "any": "platí aspoň jedna položka", "all": "platí všechny položky",
    "str": "převod na text", "int": "převod na celé číslo", "float": "převod na desetinné číslo",
    "bool": "převod na ano/ne", "list": "převod na seznam", "dict": "převod na slovník",
    "set": "převod na množinu (každá hodnota jen jednou)", "tuple": "převod na neměnný seznam",
    "isinstance": "zjištění druhu hodnoty", "print": "výpis textu", "open": "otevření souboru", "type": "druh hodnoty",
    "repr": "zápis hodnoty jako text", "id": "číslo, které od sebe odliší dva objekty",
    "getattr": "přečtení položky podle názvu", "hasattr": "zjištění, zda položka existuje",
    "setattr": "nastavení položky podle názvu", "super": "přístup k třídě, ze které tato třída vychází",
    "map": "použití funkce na každou položku", "filter": "výběr položek, pro které funkce platí",
    "divmod": "podíl a zbytek po dělení", "pow": "mocnina", "callable": "zjištění, zda jde o funkci",
    "iter": "postupné čtení položek", "next": "další položka", "format": "převod na text podle vzoru",
}
_LIBRARY_WORDS = {
    ("datetime", "date"): "kalendářní datum", ("datetime", "datetime"): "datum s časem",
    ("datetime", "timedelta"): "délka času", ("datetime", "time"): "čas během dne",
    ("pathlib", "Path"): "cesta k souboru nebo složce", ("decimal", "Decimal"): "přesné desetinné číslo",
    ("dataclasses", "dataclass"): "značka třídy, která jen nese údaje",
    ("dataclasses", "field"): "nastavení jedné položky třídy", ("re", ""): "hledání v textu podle vzoru",
    ("json", ""): "čtení a zápis formátu JSON", ("csv", ""): "čtení a zápis tabulek CSV",
    ("math", ""): "matematické funkce", ("os", ""): "soubory a složky počítače", ("sys", ""): "nastavení běhu Pythonu",
}
_COMPARE = {
    ast.Lt: ("<", "< – je menší než (u data: je dřív než)"),
    ast.LtE: ("<=", "<= – je menší nebo stejné (u data: je dřív nebo ve stejný den)"),
    ast.Gt: (">", "> – je větší než (u data: je později než)"),
    ast.GtE: (">=", ">= – je větší nebo stejné (u data: je později nebo ve stejný den)"),
    ast.Eq: ("==", "== – je stejné jako"),
    ast.NotEq: ("!=", "!= – není stejné jako"),
    ast.In: ("in", "in – je mezi (u textu: je částí textu)"),
    ast.NotIn: ("not", "not in – není mezi (u textu: není částí textu)"),
    ast.Is: ("is", "is – je totéž co"),
    ast.IsNot: ("is", "is not – není totéž co"),
}
_AUGMENTED = {
    ast.Add: ("+=", "přičte hodnotu vpravo k tomu, co v názvu už je"),
    ast.Sub: ("-=", "odečte hodnotu vpravo od toho, co v názvu už je"),
    ast.Mult: ("*=", "vynásobí to, co v názvu už je, hodnotou vpravo"),
    ast.Div: ("/=", "vydělí to, co v názvu už je, hodnotou vpravo"),
    ast.FloorDiv: ("//=", "vydělí beze zbytku to, co v názvu už je, hodnotou vpravo"),
    ast.Mod: ("%=", "uloží zbytek po dělení toho, co v názvu už je, hodnotou vpravo"),
    ast.Pow: ("**=", "umocní to, co v názvu už je, hodnotou vpravo"),
    ast.BitOr: ("|=", "přidá k tomu, co v názvu už je, položky zprava"),
}
_BINARY = {
    ast.Mod: ("%", "% – zbytek po dělení (u textu: vložení hodnot do textu)"),
    ast.FloorDiv: ("//", "// – dělení beze zbytku"),
    ast.Pow: ("**", "** – mocnina"),
}
_DISPLAY_WORDS = {
    ast.Dict: ("Slovník", "slovník", "dvojice klíč: hodnota oddělené čárkou, celé ve složených závorkách",
               "Při hledání podle klíče na pořadí nezáleží."),
    ast.List: ("Seznam", "seznam", "položky oddělené čárkou v hranatých závorkách, v zapsaném pořadí", ""),
    ast.Tuple: ("Neměnný seznam", "neměnný seznam", "položky oddělené čárkou v kulatých závorkách, v zapsaném pořadí",
                ""),
    ast.Set: ("Množina", "množina", "položky oddělené čárkou ve složených závorkách",
              "Každá hodnota je v ní jen jednou a na pořadí nezáleží."),
}


# ------------------------------------------------------------------------------------------- small helpers

def _flat(text: str, limit: int = 0) -> str:
    """Source on one line (line breaks become one space), cut to the limit with an ellipsis."""
    text = _LINE_BREAK.sub(" ", text.strip())
    if limit and len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return text


def _sentence(doc) -> str:
    """The first sentence of a docstring."""
    if not isinstance(doc, str) or not doc.strip():
        return ""
    first = " ".join(doc.strip().split("\n\n")[0].split())
    match = _SENTENCE.match(first)
    text = match.group(1) if match else first
    return text if len(text) <= 200 else text[:199].rstrip() + "…"


def _docstring(node: ast.AST) -> str:
    try:
        return ast.get_docstring(node) or ""
    except Exception:      # noqa: BLE001 - a docstring that cannot be read is no docstring
        return ""


def _split_comment(line: str) -> tuple:
    """(code, comment) of one line; the # inside a text written on the line does not count."""
    quote = ""
    index = 0
    while index < len(line):
        char = line[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "#":
            return line[:index], line[index + 1:].strip()
        index += 1
    return line, ""


def _count(number: int, one: str, few: str, many: str) -> str:
    return "%d %s" % (number, one if number == 1 else few if 2 <= number <= 4 else many)


def _places(number: int) -> str:
    return "na 1 místě" if number == 1 else "na %d místech" % number


def _dotted(node) -> str:
    """a.b.c for a chain of names, "" for anything else."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    parts.append(node.id)
    return ".".join(reversed(parts))


def _decorator_name(node) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _is_number(node) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        node = node.operand
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def _first_line(node) -> int:
    decorators = getattr(node, "decorator_list", None)
    return min([node.lineno] + [item.lineno for item in decorators]) if decorators else node.lineno


def _target_names(target) -> list:
    """(name, index path) of every plain name a target binds: ``(a, b), c`` -> a (0, 0), b (0, 1), c (1,)."""
    out = []
    todo = [(target, ())]
    while todo:
        node, where = todo.pop()
        if isinstance(node, ast.Name):
            out.append((node.id, where))
        elif isinstance(node, (ast.Tuple, ast.List)):
            todo.extend((item, where + (index,)) for index, item in enumerate(node.elts))
        elif isinstance(node, ast.Starred):
            todo.append((node.value, where))
    return out


def _type_words(annotation: str) -> str:
    """"float | None" -> "desetinné číslo nebo prázdná hodnota"; "" when a part is not a common kind."""
    text = annotation.strip().strip("\"'")
    match = re.fullmatch(r"(?:typing\.)?Optional\[(.+)\]", text)
    if match:
        text = match.group(1) + " | None"
    words = []
    depth = 0
    part = ""
    for char in text + "|":
        if char == "|" and depth == 0:
            head = part.strip().split("[")[0].split(".")[-1]
            if head not in _TYPE_WORDS:
                return ""
            if _TYPE_WORDS[head] not in words:
                words.append(_TYPE_WORDS[head])
            part = ""
            continue
        depth += char in "[(" 
        depth -= char in "])"
        part += char
    return " nebo ".join(words)


class _Param:
    __slots__ = ("name", "kind", "default", "default_name", "comment", "line", "annotation")

    def __init__(self, name: str, kind: str, line: int):
        self.name = name
        self.kind = kind               # "pos", "kw", "star", "starstar"
        self.default = None            # source of the default, None without one
        self.default_name = ""         # the default is this plain name
        self.comment = ""
        self.line = line
        self.annotation = ""


class _Def:
    """A function or a class as far as other files need it."""
    __slots__ = ("kind", "name", "line", "end_line", "owner", "top", "doc", "params", "returns", "optional",
                 "decorators", "self_name", "bases", "record", "fields", "attrs", "methods")

    def __init__(self, kind: str, name: str, line: int, end_line: int):
        self.kind = kind               # "function" or "class"
        self.name = name
        self.line = line
        self.end_line = end_line
        self.owner = ""                # the class a method is written in
        self.top = False               # written at the level of the file
        self.doc = ""
        self.params: list = []         # a function: without self / cls
        self.returns = ""
        self.optional = False          # the return annotation allows None
        self.decorators: list = []
        self.self_name = ""
        self.bases: list = []
        self.record = False            # dataclass or NamedTuple: the fields are the inputs
        self.fields: list = []
        self.attrs: dict = {}
        self.methods: dict = {}

    def signature(self) -> str:
        parts = []
        star = False
        for param in self.params:
            if param.kind == "star":
                parts.append("*" + param.name)
                star = True
                continue
            if param.kind == "starstar":
                parts.append("**" + param.name)
                continue
            if param.kind == "kw" and not star:
                parts.append("*")
                star = True
            parts.append(param.name if param.default is None else "%s=%s" % (param.name, _flat(param.default, 30)))
        return "%s(%s)" % (self.name, ", ".join(parts))


class _Call:
    """One call as the index keeps it: where it is and which inputs it passes."""
    __slots__ = ("line", "func", "cls", "attr", "receiver", "positional", "star", "keywords", "starstar")

    def __init__(self, node: ast.Call, func: str, cls: str):
        self.line = node.lineno
        self.func = func               # the function the call is written in
        self.cls = cls                 # the class the call is written in
        self.attr = isinstance(node.func, ast.Attribute)
        self.receiver = _dotted(node.func.value) if self.attr else ""
        self.positional = []
        self.star = False
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                self.star = True
                break
            self.positional.append((arg.lineno, arg.col_offset, arg.end_lineno, arg.end_col_offset))
        self.keywords = {}
        self.starstar = False
        for keyword in node.keywords:
            if keyword.arg is None:
                self.starstar = True
            else:
                value = keyword.value
                self.keywords[keyword.arg] = (value.lineno, value.col_offset, value.end_lineno, value.end_col_offset)

    def label(self) -> str:
        if self.cls and self.func:
            return "%s.%s" % (self.cls, self.func)
        return self.func or self.cls


class _Index:
    """Calls and uses of names in one file, for the questions that need every file of the project."""

    def __init__(self):
        self.calls: dict = {}          # callee name -> [_Call]
        self.names: dict = {}          # name -> number of times it is read
        self.stores: dict = {}         # name -> number of times it is set
        self.attrs: dict = {}          # .name -> number of times it is written after a dot
        self.imported: dict = {}       # name -> number of times it is imported
        self.strings: dict = {}        # a text that is exactly a name -> number of times
        self.defaults: dict = {}       # name -> [(function, parameter, line of the def)]

    def build(self, root: ast.AST) -> None:
        stack = [(root, "", "")]
        while stack:
            node, func, cls = stack.pop()
            kind = type(node)
            if kind in _FUNCTIONS:
                self._defaults(node)
                stack.extend((item, func, cls) for item in node.decorator_list)
                stack.append((node.args, func, cls))
                stack.extend((item, node.name, cls) for item in node.body)
                continue
            if kind is ast.ClassDef:
                stack.extend((item, func, cls) for item in node.decorator_list + node.bases + node.keywords)
                stack.extend((item, "", node.name) for item in node.body)
                continue
            if kind is ast.Call:
                callee = node.func
                name = callee.attr if isinstance(callee, ast.Attribute) else callee.id if isinstance(callee, ast.Name) \
                    else ""
                if name:
                    self.calls.setdefault(name, []).append(_Call(node, func, cls))
            elif kind is ast.Name:
                table = self.names if isinstance(node.ctx, ast.Load) else self.stores
                table[node.id] = table.get(node.id, 0) + 1
                continue
            elif kind is ast.Attribute:
                self.attrs[node.attr] = self.attrs.get(node.attr, 0) + 1
            elif kind in (ast.Import, ast.ImportFrom):
                for alias in node.names:
                    name = alias.name.rsplit(".", 1)[-1]
                    self.imported[name] = self.imported.get(name, 0) + 1
                continue
            elif kind is ast.Constant:
                value = node.value
                if type(value) is str and len(value) <= 80 and value.isidentifier():
                    self.strings[value] = self.strings.get(value, 0) + 1
                continue
            elif kind is ast.arg:
                continue               # only an annotation hangs under it
            elif kind is ast.AnnAssign:
                stack.append((node.target, func, cls))
                if node.value is not None:
                    stack.append((node.value, func, cls))
                continue
            stack.extend((child, func, cls) for child in ast.iter_child_nodes(node))

    def _defaults(self, node) -> None:
        args = node.args
        positional = list(args.posonlyargs) + list(args.args)
        pairs = list(zip(positional[len(positional) - len(args.defaults):], args.defaults))
        pairs += [(arg, default) for arg, default in zip(args.kwonlyargs, args.kw_defaults) if default is not None]
        for arg, default in pairs:
            if isinstance(default, ast.Name):
                self.defaults.setdefault(default.id, []).append((node.name, arg.arg, node.lineno))


# ------------------------------------------------------------------------------------------- one file

class _Module:
    """One source text: its lines and what other files may ask about it. The tree itself is kept only for
    the few files that are being explained (see ``_Cache``)."""

    def __init__(self, text: str):
        code = text[1:] if text.startswith("\ufeff") else text      # ast refuses a byte order mark
        self.lines = _LINE_END.split(code)
        self.code = code
        self.ok = False
        self.root = None
        self.view = None
        self.index = None
        self.doc = ""
        self.defs: dict = {}           # name -> [_Def], at any depth
        self.top: dict = {}            # name set at the level of the file -> [record]
        self.star: list = []           # modules imported with *
        try:
            root = ast.parse(code)
        except Exception:      # noqa: BLE001 - a text that does not parse has nothing to tell
            return
        self.root = root
        self.ok = True
        try:
            self.doc = _sentence(_docstring(root))
            self._block(root.body, None, None, True)
        except Exception:      # noqa: BLE001 - what was read so far stays
            if _STRICT:
                raise

    # --- text

    def line(self, number: int) -> str:
        return self.lines[number - 1] if 1 <= number <= len(self.lines) else ""

    def col(self, number: int, offset: int) -> int:
        """Column in characters for a column that ast counts in UTF-8 bytes."""
        line = self.line(number)
        if line.isascii():
            return min(max(offset, 0), len(line))
        return len(line.encode("utf-8")[:max(offset, 0)].decode("utf-8", "ignore"))

    def between(self, line: int, col: int, end_line: int, end_col: int) -> str:
        if line == end_line:
            return self.line(line)[self.col(line, col):self.col(line, end_col)]
        parts = [self.line(line)[self.col(line, col):]]
        parts += [self.line(number) for number in range(line + 1, end_line)]
        parts.append(self.line(end_line)[:self.col(end_line, end_col)])
        return "\n".join(parts)

    def src(self, node, limit: int = 0) -> str:
        if node is None or not hasattr(node, "end_lineno"):
            return ""
        return _flat(self.between(node.lineno, node.col_offset, node.end_lineno, node.end_col_offset), limit)

    def comment(self, number: int) -> str:
        return _split_comment(self.line(number))[1]

    def code_of(self, number: int) -> str:
        return _split_comment(self.line(number))[0].strip()

    def tree(self):
        root = self.root
        if root is None and self.ok:
            root = ast.parse(self.code)
        return root

    def indexed(self) -> _Index:
        index = self.index
        if index is None:
            index = _Index()
            if self.ok:
                try:
                    index.build(self.tree())
                except Exception:      # noqa: BLE001 - an index that cannot be built is an empty one
                    if _STRICT:
                        raise
                    index = _Index()
            self.index = index
        return index

    # --- what the file defines

    def _bind(self, name: str, record: dict) -> None:
        self.top.setdefault(name, []).append(record)

    def _block(self, body: list, cls, method, top: bool) -> None:
        for node in body:
            kind = type(node)
            if kind in _FUNCTIONS:
                found = self._function(node, cls)
                found.top = top
                self.defs.setdefault(node.name, []).append(found)
                if cls is not None:
                    cls.methods.setdefault(node.name, found)
                if top:
                    self._bind(node.name, {"kind": "def", "line": node.lineno, "def": found})
                inner = (cls, found.self_name) if cls is not None and found.self_name else None
                self._block(node.body, None, inner, False)
                continue
            if kind is ast.ClassDef:
                found = self._class(node)
                found.top = top
                found.owner = cls.name if cls is not None else ""
                self.defs.setdefault(node.name, []).append(found)
                if top:
                    self._bind(node.name, {"kind": "def", "line": node.lineno, "def": found})
                self._block(node.body, found, None, False)
                continue
            if top:
                self._top(node)
            if cls is not None:
                self._member(cls, node)
            if method is not None:
                self._self_attrs(method, node)
            for field in ("body", "orelse", "finalbody"):
                inner = getattr(node, field, None)
                if isinstance(inner, list) and inner and isinstance(inner[0], ast.stmt):
                    self._block(inner, cls, method, top)
            for handler in getattr(node, "handlers", ()):
                self._block(handler.body, cls, method, top)
            for case in getattr(node, "cases", ()):
                self._block(case.body, cls, method, top)

    def _top(self, node) -> None:
        kind = type(node)
        if kind is ast.Import:
            for alias in node.names:
                module = alias.name if alias.asname else alias.name.split(".")[0]
                self._bind(alias.asname or module, {"kind": "module", "line": node.lineno, "module": module, "level": 0})
        elif kind is ast.ImportFrom:
            for alias in node.names:
                if alias.name == "*":
                    self.star.append("." * node.level + (node.module or ""))
                    continue
                self._bind(alias.asname or alias.name, {"kind": "from", "line": node.lineno, "module": node.module or "",
                                                        "level": node.level, "name": alias.name})
        elif kind is ast.Assign:
            for target in node.targets:
                self._assign(target, node.value, node, None, len(node.targets) == 1)
        elif kind is ast.AnnAssign:
            if node.value is not None:
                self._assign(node.target, node.value, node, node.annotation, False)
        elif kind is ast.AugAssign:
            self._assign(node.target, None, node, None, False)
        elif kind in _FORS:
            self._assign(node.target, None, node, None, False)
        elif kind in _WITHS:
            for item in node.items:
                if item.optional_vars is not None:
                    self._assign(item.optional_vars, None, node, None, False)

    def _assign(self, target, value, stmt, annotation, plain: bool) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            paired = isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts) \
                and not any(isinstance(item, ast.Starred) for item in list(target.elts) + list(value.elts))
            for index, item in enumerate(target.elts):
                self._assign(item, value.elts[index] if paired else None, stmt, None, False)
            return
        if isinstance(target, ast.Starred):
            target = target.value
        if not isinstance(target, ast.Name):
            return
        first = self.line(stmt.lineno).strip()
        source = first if stmt.end_lineno == stmt.lineno else first + " …"
        self._bind(target.id, {
            "kind": "assign", "line": stmt.lineno, "end_line": stmt.end_lineno,
            "value": self.src(value, _SOURCE_LIMIT), "words": self.value_words(value),
            "source": _flat(_split_comment(source)[0], _SOURCE_LIMIT),
            "callee": _dotted(value.func) if isinstance(value, ast.Call) else "",
            "annotation": self.src(annotation, 80), "number": plain and _is_number(value)})

    def value_words(self, value) -> str:
        """A value in a few words: its source when short, the kind and size of a written-out collection."""
        if value is None:
            return ""
        kind = type(value)
        if kind in _DISPLAYS:
            word = _DISPLAY_WORDS[kind][1]
            size = len(value.keys) if kind is ast.Dict else len(value.elts)
            if not size:
                return ("prázdná " if kind is ast.Set else "prázdný ") + word
            return "%s (%s)" % (word, _count(size, "dvojice", "dvojice", "dvojic") if kind is ast.Dict
                                else _count(size, "položka", "položky", "položek"))
        return self.src(value, 60)

    def _function(self, node, cls) -> _Def:
        found = _Def("function", node.name, node.lineno, node.end_lineno)
        found.owner = cls.name if cls is not None else ""
        found.doc = _sentence(_docstring(node))
        found.decorators = [_decorator_name(item) for item in node.decorator_list]
        found.returns = self.src(node.returns, 80)
        found.optional = bool(found.returns and _OPTIONAL.search(found.returns))
        args = node.args
        positional = list(args.posonlyargs) + list(args.args)
        defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
        entries = [(arg, "pos", default) for arg, default in zip(positional, defaults)]
        if cls is not None and "staticmethod" not in found.decorators and entries:
            found.self_name = entries.pop(0)[0].arg
        if args.vararg:
            entries.append((args.vararg, "star", None))
        entries += [(arg, "kw", default) for arg, default in zip(args.kwonlyargs, args.kw_defaults)]
        if args.kwarg:
            entries.append((args.kwarg, "starstar", None))
        per_line: dict = {}
        for arg, _kind, _default in entries:
            per_line[arg.lineno] = per_line.get(arg.lineno, 0) + 1
        for arg, kind, default in entries:
            param = _Param(arg.arg, kind, arg.lineno)
            param.annotation = self.src(arg.annotation, 80)
            if default is not None:
                param.default = self.src(default, 80)
                param.default_name = default.id if isinstance(default, ast.Name) else ""
            # a comment belongs to one parameter only when the parameter has a line of its own below the header
            if arg.lineno != node.lineno and per_line[arg.lineno] == 1:
                param.comment = self.comment(arg.end_lineno)
            found.params.append(param)
        return found

    def _class(self, node: ast.ClassDef) -> _Def:
        found = _Def("class", node.name, node.lineno, node.end_lineno)
        found.doc = _sentence(_docstring(node))
        found.decorators = [_decorator_name(item) for item in node.decorator_list]
        found.bases = [_dotted(base.value if isinstance(base, ast.Subscript) else base) or "?" for base in node.bases]
        found.record = "dataclass" in found.decorators or any(base.split(".")[-1] == "NamedTuple" for base in found.bases)
        return found

    def _member(self, cls: _Def, node) -> None:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            annotation = self.src(node.annotation, 80)
            if "ClassVar" in annotation or "KW_ONLY" in annotation:
                if node.value is not None:
                    cls.attrs.setdefault(node.target.id, {"line": node.lineno, "value": self.src(node.value, 60),
                                                          "comment": self.comment(node.end_lineno), "own": False})
                return
            default = self.src(node.value, 80) if node.value is not None else None
            init = True
            value = node.value
            if isinstance(value, ast.Call) and _decorator_name(value) == "field":
                default = None
                for keyword in value.keywords:
                    if keyword.arg == "default":
                        default = self.src(keyword.value, 80)
                    elif keyword.arg == "default_factory":
                        default = self.src(keyword.value, 70) + "()"
                    elif keyword.arg == "init" and isinstance(keyword.value, ast.Constant) \
                            and keyword.value.value is False:
                        init = False
            cls.fields.append({"name": node.target.id, "line": node.lineno, "annotation": annotation,
                               "default": default, "comment": self.comment(node.end_lineno), "init": init})
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for name, where in _target_names(target):
                    cls.attrs.setdefault(name, {"line": node.lineno, "value": "" if where else self.src(node.value, 60),
                                                "comment": self.comment(node.end_lineno), "own": False})

    def _self_attrs(self, method: tuple, node) -> None:
        cls, self_name = method
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets, value = [node.target], node.value
        else:
            return
        for target in targets:
            items = target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]
            for item in items:
                if isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name) and item.value.id == self_name:
                    cls.attrs.setdefault(item.attr, {
                        "line": node.lineno, "value": self.src(value, 60) if len(items) == 1 else "",
                        "comment": self.comment(node.end_lineno), "own": True})


class _View:
    """The tree of a file that is being explained, with what was worked out about its functions."""

    def __init__(self, root: ast.AST):
        self.root = root
        self.scopes: dict = {}         # id(function node) -> (bindings, names declared global or nonlocal)
        self.parents: tuple = (None, None)


class _Cache:
    """Parsed texts keyed by the text itself, the oldest dropped first. A summary is kept per text; the tree
    only for the files explained most recently, because trees are what takes the memory."""

    def __init__(self, modules: int = 200, trees: int = 8):
        self.lock = threading.Lock()
        self.modules: OrderedDict = OrderedDict()
        self.trees: OrderedDict = OrderedDict()
        self.base = modules
        self.limit = modules
        self.tree_limit = trees

    def reserve(self, files: int) -> None:
        """A project with many files needs room for all of them, or every question would parse them again."""
        with self.lock:
            self.limit = max(self.base, files + 64)

    def module(self, text: str) -> _Module:
        with self.lock:
            found = self.modules.get(text)
            if found is not None:
                self.modules.move_to_end(text)
                return found
        found = _Module(text)
        with self.lock:
            found = self.modules.setdefault(text, found)
            self.modules.move_to_end(text)
            while len(self.modules) > self.limit:
                self.modules.popitem(last=False)
            if found.index is None and id(found) not in self.trees:
                pending = getattr(self, "pending", None)
                if pending is None:
                    pending = self.pending = []
                pending.append(found)
        return found

    def settle(self) -> None:
        """Drop the trees of the files that were only read for their summary."""
        with self.lock:
            pending, self.pending = getattr(self, "pending", None) or [], []
            for module in pending:
                if id(module) not in self.trees:
                    module.root = None

    def view(self, module: _Module):
        """The kept tree of a file that is being explained; None when the text does not parse."""
        with self.lock:
            view = module.view
            if view is not None and id(module) in self.trees:
                self.trees.move_to_end(id(module))
                return view
        root = module.tree()
        if root is None:
            return None
        view = _View(root)
        with self.lock:
            module.root = root
            module.view = view
            self.trees[id(module)] = module
            self.trees.move_to_end(id(module))
            while len(self.trees) > self.tree_limit:
                _key, old = self.trees.popitem(last=False)
                old.root = None
                old.view = None
        return view

    def clear(self) -> None:
        with self.lock:
            self.modules.clear()
            self.trees.clear()
            self.pending = []


_CACHE = _Cache()


# ------------------------------------------------------------------------------------------- the project

class _Project:
    """The sources of one question: which file a module name means, what a name of a file stands for."""

    def __init__(self, sources, path: str = "", text=None):
        self.texts = {}
        if isinstance(sources, dict):
            for key, value in sources.items():
                if isinstance(key, str) and isinstance(value, str) and key.endswith((".py", ".pyw")):
                    self.texts[key] = value
        if path and isinstance(text, str):
            self.texts[path] = text
        self.path = path
        self._parts = None
        self._counts: dict = {}
        _CACHE.reserve(len(self.texts))

    def paths(self) -> list:
        return sorted(self.texts)

    def module(self, path: str):
        text = self.texts.get(path)
        return _CACHE.module(text) if text is not None else None

    def _map(self) -> dict:
        if self._parts is None:
            table = {}
            for path in self.texts:
                parts = path.replace("\\", "/").rsplit(".", 1)[0].split("/")
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                table.setdefault(tuple(parts), path)
            self._parts = table
        return self._parts

    def dotted_of(self, path: str) -> str:
        parts = path.replace("\\", "/").rsplit(".", 1)[0].split("/")
        return ".".join(parts[:-1] if parts[-1] == "__init__" and len(parts) > 1 else parts)

    def find_module(self, level: int, dotted: str, origin: str):
        """The path of the file a module name means, None when it is not a file of the project."""
        parts = [part for part in dotted.split(".") if part]
        table = self._map()
        if level:
            if not origin:
                return None
            base = origin.replace("\\", "/").split("/")[:-1]
            if level - 1 > len(base):
                return None
            return table.get(tuple(base[:len(base) - (level - 1)] + parts))
        if not parts:
            return None
        found = table.get(tuple(parts))
        if found is None and len(parts) > 1:
            # a source folder above the package ("src/pos_tool/util.py" for pos_tool.util)
            hits = [path for key, path in table.items() if key[-len(parts):] == tuple(parts)]
            found = hits[0] if len(hits) == 1 else None
        return found

    def lookup(self, path: str, name: str, depth: int = 0):
        """What a name set at the level of a file stands for: {"kind": "def" | "const" | "module" | "external"}."""
        module = self.module(path)
        if module is None or depth > 4:
            return None
        records = module.top.get(name)
        if not records:
            return None
        record = records[-1]
        kind = record["kind"]
        if kind == "def":
            return {"kind": "def", "path": path, "def": record["def"]}
        if kind == "assign":
            return {"kind": "const", "path": path, "record": record, "count": len(records)}
        written = "." * record["level"] + record["module"]
        if kind == "module":
            found = self.find_module(0, record["module"], path)
            if found is not None:
                return {"kind": "module", "path": found}
            return {"kind": "external", "module": record["module"], "name": "", "written": written}
        found = self.find_module(record["level"], record["module"], path)
        if found is not None:
            inner = self.lookup(found, record["name"], depth + 1)
            if inner is not None:
                return inner
        joined = (record["module"] + "." if record["module"] else "") + record["name"]
        sub = self.find_module(record["level"], joined, path)
        if sub is not None:
            return {"kind": "module", "path": sub}
        if found is not None:
            return {"kind": "unknown", "path": found, "name": record["name"], "written": self.dotted_of(found)}
        return {"kind": "external", "module": record["module"], "name": record["name"], "written": written,
                "relative": record["level"] > 0}

    def dotted(self, path: str, dotted: str):
        """``lookup`` for a.b.c: modules are followed by their names, a class by its members."""
        parts = dotted.split(".")
        found = self.lookup(path, parts[0])
        for part in parts[1:]:
            if found is None:
                return None
            if found["kind"] == "module":
                found = self.lookup(found["path"], part)
            elif found["kind"] == "def" and found["def"].kind == "class":
                found = self.member(found["path"], found["def"], part)
            else:
                return None
        return found

    def member(self, path: str, cls: _Def, name: str, depth: int = 0):
        """A field, a value or a function of a class, its own or of a class it is derived from."""
        for field in cls.fields:
            if field["name"] == name:
                return {"kind": "field", "path": path, "class": cls, "field": field}
        if name in cls.methods:
            return {"kind": "def", "path": path, "class": cls, "def": cls.methods[name]}
        if name in cls.attrs:
            return {"kind": "attr", "path": path, "class": cls, "attr": cls.attrs[name]}
        if depth > 4:
            return None
        for base in cls.bases:
            found = self.dotted(path, base) if base != "?" else None
            if found and found["kind"] == "def" and found["def"].kind == "class":
                inner = self.member(found["path"], found["def"], name, depth + 1)
                if inner is not None:
                    return inner
        return None

    def constructor(self, path: str, cls: _Def, depth: int = 0):
        """The inputs of ``Class(...)`` as (name, default, comment, line, kind, path), None when not known."""
        if cls.record:
            inherited: list = []
            for base in cls.bases:
                found = self.dotted(path, base) if base != "?" else None
                if found and found["kind"] == "def" and found["def"].kind == "class" and found["def"].record \
                        and depth < 5:
                    inherited = self.constructor(found["path"], found["def"], depth + 1) or []
                    break
            own = [(field["name"], field["default"], field["comment"], field["line"], "pos", path)
                   for field in cls.fields if field["init"]]
            names = {item[0] for item in own}
            return [item for item in inherited if item[0] not in names] + own
        init = cls.methods.get("__init__")
        if init is not None:
            return [(param.name, param.default, param.comment, param.line, param.kind, path) for param in init.params]
        if not cls.bases or all(base == "object" for base in cls.bases):
            return []
        if depth < 5:
            for base in cls.bases:
                found = self.dotted(path, base) if base != "?" else None
                if found and found["kind"] == "def" and found["def"].kind == "class":
                    return self.constructor(found["path"], found["def"], depth + 1)
        return None

    def inputs(self, found: dict):
        """The inputs of a function or class that ``lookup`` / ``member`` found, in the order of a call."""
        target = found["def"]
        if target.kind == "class":
            return self.constructor(found["path"], target)
        return [(param.name, param.default, param.comment, param.line, param.kind, found["path"])
                for param in target.params]

    def count_defs(self, name: str) -> int:
        """How many functions and classes of that name the project has."""
        if name not in self._counts:
            total = 0
            for path in self.texts:
                module = self.module(path)
                total += len(module.defs.get(name, ())) if module is not None else 0
            self._counts[name] = total
        return self._counts[name]

    def unique_def(self, name: str):
        if self.count_defs(name) != 1:
            return None
        for path in self.paths():
            module = self.module(path)
            if module is not None and name in module.defs:
                return {"kind": "def", "path": path, "def": module.defs[name][0]}
        return None

    def class_of_type(self, path: str, annotation: str, element: bool = False):
        """The class of the project an annotation names ("Options | None" -> Options), else None."""
        text = annotation.strip().strip("\"'").strip()
        if element:
            match = _ELEMENT.fullmatch(text)
            if not match:
                return None
            text = match.group(1).strip().strip("\"'")
        match = re.fullmatch(r"(?:typing\.)?Optional\[(.+)\]", text)
        if match:
            text = match.group(1)
        parts = [part.strip() for part in text.split("|") if part.strip() and part.strip() != "None"]
        if len(parts) != 1 or not _DOTTED.fullmatch(parts[0]):
            return None
        found = self.dotted(path, parts[0])
        if found and found["kind"] == "def" and found["def"].kind == "class":
            return found
        return None


# ------------------------------------------------------------------------------------------- one line

_BLOCK_FIELDS = ("body", "orelse", "finalbody")
_SKIPPED_FIELDS = frozenset({"body", "orelse", "finalbody", "handlers", "cases", "returns", "annotation",
                             "type_comment", "type_params"})
_SIMPLE_TITLES = {
    ast.Pass: ("Prázdný řádek kódu", "Neudělá nic; stojí tam, kde zápis vyžaduje aspoň jeden řádek."),
    ast.Break: ("Ukončení opakování", "Opakování, ve kterém řádek leží, tady skončí."),
    ast.Continue: ("Další položka", "Zbytek odsazených řádků se přeskočí a opakování pokračuje další položkou."),
    ast.Global: ("Název společný pro celý soubor", "Uvedené názvy se ve funkci čtou a nastavují na úrovni souboru."),
    ast.Nonlocal: ("Název z vnější funkce", "Uvedené názvy patří funkci, ve které je tato funkce zapsaná."),
    ast.Delete: ("Odebrání", "Uvedený název nebo položka přestane existovat."),
}


def _is_block(value) -> bool:
    return isinstance(value, list) and bool(value) and isinstance(value[0], ast.stmt)


def _locate(root: ast.AST, line: int) -> tuple:
    """(statement, chain, part): the innermost statement that covers the line, the blocks around it from
    outside in as (node, branch, handler) and, for a line of an except header, that handler."""
    chain = []
    body = root.body
    current = None
    part = None
    while True:
        found = None
        for stmt in body:
            if _first_line(stmt) <= line <= (stmt.end_lineno or stmt.lineno):
                found = stmt
                break
        if found is None:
            break
        current = found
        part = None
        inner = None
        for field in _BLOCK_FIELDS:
            block = getattr(found, field, None)
            if _is_block(block) and _first_line(block[0]) <= line <= block[-1].end_lineno:
                # ``elif`` is an ``if`` that is the whole "otherwise" block and starts on its own line
                inner = (field, block, None)
        for handler in getattr(found, "handlers", ()):
            if handler.lineno <= line <= (handler.end_lineno or handler.lineno):
                if _is_block(handler.body) and _first_line(handler.body[0]) <= line and handler.body[0].lineno != handler.lineno:
                    inner = ("handler", handler.body, handler)
                else:
                    part = handler
        for case in getattr(found, "cases", ()):
            if _is_block(case.body) and _first_line(case.body[0]) <= line <= case.body[-1].end_lineno:
                inner = ("case", case.body, case)
        if inner is None:
            break
        chain.append((found, inner[0], inner[2]))
        body = inner[1]
    return current, chain, part


def _header_nodes(stmt, part=None) -> list:
    """Every expression node of a statement that is not part of the statements nested in it."""
    start = []
    if part is not None:
        start = [part.type] if getattr(part, "type", None) is not None else []
    else:
        for field, value in ast.iter_fields(stmt):
            if field in _SKIPPED_FIELDS:
                continue
            if isinstance(value, ast.AST):
                start.append(value)
            elif isinstance(value, list):
                start.extend(item for item in value if isinstance(item, ast.AST))
    out = []
    todo = list(reversed(start))
    while todo:
        node = todo.pop()
        out.append(node)
        for field, value in ast.iter_fields(node):
            if field in ("annotation", "returns", "type_comment"):
                continue
            if isinstance(value, ast.AST):
                todo.append(value)
            elif isinstance(value, list):
                todo.extend(item for item in reversed(value) if isinstance(item, ast.AST))
    return out


def _on_line(node, line: int) -> bool:
    return hasattr(node, "lineno") and node.lineno <= line <= (getattr(node, "end_lineno", None) or node.lineno)


class _Explainer:
    """One question: one line of one file."""

    def __init__(self, project: _Project, path: str, module: _Module, view: _View, line: int):
        self.project = project
        self.path = path
        self.module = module
        self.view = view
        self.line = line
        self.stmt, self.chain, self.part = _locate(view.root, line)
        self.nodes = _header_nodes(self.stmt, self.part) if self.stmt is not None else []
        self.function = None
        self.cls = None
        for node, _branch, _handler in self.chain:
            if isinstance(node, _FUNCTIONS):
                self.function = node
            elif isinstance(node, ast.ClassDef):
                self.cls = node if self.function is None or node.lineno > self.function.lineno else self.cls

    # --- pieces of text

    def src(self, node, limit: int = 80) -> str:
        return self.module.src(node, limit)

    def header(self, node) -> str:
        text = self.module.code_of(node.lineno).rstrip()
        if text.endswith(":"):
            text = text[:-1].rstrip()
        return _flat(text, 80)

    def value_text(self, node) -> str:
        if node is None:
            return "prázdná hodnota"
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                return "text " + self.src(node, 70)
            if node.value is None:
                return "prázdná hodnota (None)"
            if node.value is True or node.value is False:
                return "%s (%s)" % (self.src(node), "ano" if node.value else "ne")
            return self.src(node)
        if isinstance(node, ast.JoinedStr):
            return "text složený z částí " + self.src(node, 70)
        if isinstance(node, ast.Call):
            return "výsledek " + self.src(node)
        if type(node) in _DISPLAYS:
            return self.module.value_words(node)
        return self.src(node)

    # --- title and text

    def continued(self, title: str, first: int) -> str:
        return title if self.line <= first else "%s (pokračování z ř. %d)" % (title, first)

    def describe(self) -> tuple:
        stmt, line = self.stmt, self.line
        code = self.module.code_of(line)
        if self.part is not None:
            what = self.src(self.part.type) if self.part.type is not None else ""
            return ("Zachycení chyby", "Odsazené řádky pod ním se provedou, když v bloku try nad ním nastane chyba%s."
                    % (" " + what if what else ""))
        kind = type(stmt)
        if kind in _FUNCTIONS or kind is ast.ClassDef:
            if line < stmt.lineno:
                word = "funkce" if kind in _FUNCTIONS else "třídy"
                return ("Značka nad začátkem " + word, "Mění chování %s %s pod ní: %s." % (word, stmt.name, code))
            if kind is ast.ClassDef:
                bases = [self.src(base) for base in stmt.bases]
                text = "Třída %s sdružuje údaje a funkce, které k sobě patří." % stmt.name
                if bases:
                    text += " Vychází z: %s." % ", ".join(bases)
                return self.continued("Začátek třídy", stmt.lineno), text
            found = self.module.defs.get(stmt.name, [None])
            target = next((item for item in found if item is not None and item.line == stmt.lineno), None)
            names = [param.name for param in target.params] if target is not None else []
            text = "Funkce %s %s." % (stmt.name, "se vstupy: " + ", ".join(names) if names else "bez vstupů")
            text += " Odsazené řádky pod ní jsou její kód; provedou se, až ji jiné místo zavolá."
            return self.continued("Začátek funkce", stmt.lineno), text
        if kind is ast.If:
            if code.startswith("else"):
                return "Jinak", "Odsazené řádky pod ním se provedou, když podmínka na ř. %d neplatí." % stmt.lineno
            test = self.src(stmt.test, 120)
            if self.module.code_of(stmt.lineno).startswith("elif"):
                return (self.continued("Další podmínka", stmt.lineno),
                        "Zkouší se, jen když předchozí podmínky neplatily. Odsazené řádky pod ní se provedou, "
                        "když platí: %s." % test)
            return (self.continued("Podmínka", stmt.lineno),
                    "Odsazené řádky pod ní se provedou, jen když platí: %s." % test)
        if kind in _FORS:
            if code.startswith("else"):
                return "Po doběhnutí opakování", ("Odsazené řádky pod ním se provedou, když opakování z ř. %d "
                                                    "prošlo všechny položky." % stmt.lineno)
            return (self.continued("Opakování pro každou položku", stmt.lineno),
                    "Odsazené řádky pod ním se provedou jednou pro každou položku z %s; položka se v nich jmenuje %s."
                    % (self.src(stmt.iter), self.src(stmt.target)))
        if kind is ast.While:
            if code.startswith("else"):
                return "Po doběhnutí opakování", ("Odsazené řádky pod ním se provedou, když podmínka opakování "
                                                    "z ř. %d přestala platit." % stmt.lineno)
            return (self.continued("Opakování, dokud platí podmínka", stmt.lineno),
                    "Odsazené řádky pod ním se opakují, dokud platí: %s." % self.src(stmt.test, 120))
        if kind in _TRIES:
            if code.startswith("finally"):
                return "Na závěr", "Odsazené řádky pod ním se provedou vždy, ať chyba nastala, nebo ne."
            if code.startswith("else"):
                return "Bez chyby", "Odsazené řádky pod ním se provedou, když v bloku try z ř. %d nenastala chyba." \
                    % stmt.lineno
            return "Pokus", ("Odsazené řádky pod ním se provedou; když v nich nastane chyba, pokračuje se "
                             "u řádku except.")
        if kind in _WITHS:
            items = []
            for item in stmt.items:
                text = self.src(item.context_expr)
                if item.optional_vars is not None:
                    text += " pod názvem " + self.src(item.optional_vars)
                items.append(text)
            return (self.continued("Práce s otevřeným zdrojem", stmt.lineno),
                    "Otevře se %s; používá se v odsazených řádcích a po nich se sám zavře." % ", ".join(items))
        if _MATCH is not None and kind is _MATCH:
            if code.startswith("case"):
                return "Jeden z případů", "Odsazené řádky pod ním se provedou, když hodnota odpovídá: %s." \
                    % _flat(code[4:].rstrip(":").strip(), 80)
            return "Výběr podle hodnoty", "Podle hodnoty %s se provede jeden z případů (case) pod ním." \
                % self.src(stmt.subject)
        if kind is ast.Return:
            name = self.function.name if self.function is not None else ""
            if stmt.value is None:
                return "Konec funkce", "Funkce %s tady končí bez výsledku." % name
            return (self.continued("Výsledek funkce", stmt.lineno),
                    "Funkce %s tady končí a vrací: %s." % (name, self.src(stmt.value, 120)))
        if kind is ast.Raise:
            what = self.src(stmt.exc, 100) if stmt.exc is not None else "zachycenou chybu znovu"
            return (self.continued("Ohlášení chyby", stmt.lineno),
                    "Program tady ohlásí chybu (%s) a přeruší, co dělal, dokud ji některé místo nezachytí "
                    "řádkem except." % what)
        if kind is ast.Assert:
            return (self.continued("Hlídaná podmínka", stmt.lineno),
                    "Když neplatí %s, program se na tomto místě zastaví s chybou." % self.src(stmt.test, 120))
        if kind in (ast.Import, ast.ImportFrom):
            names = ", ".join(alias.asname or alias.name for alias in stmt.names)
            if kind is ast.ImportFrom:
                origin = "." * stmt.level + (stmt.module or "")
                text = "Ze souboru nebo knihovny %s se načte: %s." % (origin, names)
            else:
                text = "Načte se: %s." % names
            return (self.continued("Načtení jiného souboru", stmt.lineno),
                    text + " Tyto názvy pak jde v tomto souboru používat.")
        if kind is ast.AugAssign:
            target, value = self.src(stmt.target), self.src(stmt.value)
            if isinstance(stmt.op, ast.Add):
                return self.continued("Přičtení k hodnotě", stmt.lineno), "K %s se přičte %s." % (target, value)
            if isinstance(stmt.op, ast.Sub):
                return self.continued("Odečtení od hodnoty", stmt.lineno), "Od %s se odečte %s." % (target, value)
            sign, words = _AUGMENTED.get(type(stmt.op), ("", "upraví to, co v názvu už je, hodnotou vpravo"))
            return self.continued("Úprava hodnoty", stmt.lineno), "%s: %s (%s)." % (target, words, value)
        if kind is ast.AnnAssign:
            annotation = self.src(stmt.annotation)
            words = _type_words(annotation)
            kind_text = "„%s“ je druh hodnoty%s, ne název." % (annotation, " (%s)" % words if words else "")
            target = self.src(stmt.target)
            if stmt.value is None:
                return "Položka bez hodnoty", "%s zatím hodnotu nemá. %s" % (target, kind_text)
            return self.assignment([stmt.target], stmt.value, " " + kind_text)
        if kind is ast.Assign:
            return self.assignment(stmt.targets, stmt.value, "")
        if kind is ast.Expr:
            value = stmt.value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                return (self.continued("Popis", stmt.lineno),
                        "Text pro lidi, který popisuje část, ve které stojí. Program se jím neřídí.")
            if isinstance(value, ast.Await):
                value = value.value
            if isinstance(value, ast.Call):
                return self.call_statement(value)
            return self.continued("Řádek kódu", stmt.lineno), ""
        if kind in _SIMPLE_TITLES:
            return _SIMPLE_TITLES[kind]
        return self.continued("Řádek kódu", stmt.lineno), ""

    def assignment(self, targets: list, value, extra: str) -> tuple:
        stmt = self.stmt
        names = " a ".join(self.src(target) for target in targets)
        inner = self.element(value)
        if inner is not None:
            return inner
        if type(value) in _DISPLAYS and (len(getattr(value, "elts", ())) or len(getattr(value, "keys", ()))) \
                and not (isinstance(value, ast.Tuple) and stmt.lineno == stmt.end_lineno
                         and not self.module.src(value).startswith("(")):
            title, word, shape, note = _DISPLAY_WORDS[type(value)]
            text = "Do %s se uloží %s: %s.%s%s" % (names, word, shape, " " + note if note else "", extra)
            return self.continued(title, stmt.lineno), text
        text = "Do %s se uloží %s.%s" % (names, self.value_text(value), extra)
        note = self.default_only(targets, value)
        if note:
            text += " " + note
        return self.continued("Uložení hodnoty", stmt.lineno), text

    def element(self, value):
        """The words for a line inside a collection written over several lines."""
        if self.line <= self.stmt.lineno:
            return None
        best = None
        for node in ast.walk(value):
            if type(node) in _DISPLAYS and node.lineno < self.line <= node.end_lineno:
                if best is None or node.lineno >= best.lineno:
                    best = node
        if best is None:
            return None
        title, word, _shape, _note = _DISPLAY_WORDS[type(best)]
        title = "%s (pokračování z ř. %d)" % (title, best.lineno)
        if isinstance(best, ast.Dict):
            pairs = [(key, item) for key, item in zip(best.keys, best.values)
                     if key is not None and key.lineno == self.line]
            if len(pairs) == 1:
                key, item = pairs[0]
                return title, "Dvojice slovníku: klíč %s, hodnota %s." % (self.src(key, 60), self.value_text(item))
            if pairs:
                return title, "%s slovníku (klíč: hodnota)." % _count(len(pairs), "dvojice", "dvojice", "dvojic")
        else:
            items = [item for item in best.elts if item.lineno == self.line]
            if len(items) == 1:
                return title, "Jedna položka (%s): %s." % (word, self.value_text(items[0]))
            if items:
                return title, "%s (%s)." % (_count(len(items), "položka", "položky", "položek"), word)
        return title, ""

    def call_statement(self, call: ast.Call) -> tuple:
        first = self.stmt.lineno
        func = call.func
        args = [self.value_text(arg) if isinstance(arg, ast.Constant) else self.src(arg, 60) for arg in call.args]
        args += ["%s=%s" % (keyword.arg, self.src(keyword.value, 50)) if keyword.arg else "**" + self.src(keyword.value, 50)
                 for keyword in call.keywords]
        if isinstance(func, ast.Attribute) and len(args) == 1:
            owner = self.src(func.value)
            if func.attr == "append":
                return self.continued("Přidání do seznamu", first), "Na konec seznamu %s se přidá %s." % (owner, args[0])
            if func.attr == "add":
                return self.continued("Přidání do množiny", first), "Do %s se přidá %s." % (owner, args[0])
            if func.attr == "extend":
                return (self.continued("Přidání do seznamu", first),
                        "Na konec seznamu %s se přidají všechny položky z %s." % (owner, args[0]))
        name = self.src(func, 60)
        if not args:
            return self.continued("Volání funkce", first), "Spustí se %s bez vstupů." % name
        return self.continued("Volání funkce", first), "Spustí se %s se vstupy: %s." % (name, ", ".join(args))

    def default_only(self, targets: list, value) -> str:
        """For a number set at the level of the file: the sentence that a change of it has no effect."""
        if self.chain or len(targets) != 1 or not isinstance(targets[0], ast.Name) or not _is_number(value):
            return ""
        found = _default_only(self.project, self.path, targets[0].id)
        return found["text"] if found else ""

    # --- where the line lies

    def where(self) -> list:
        out = []
        for node, branch, handler in self.chain:
            kind = type(node)
            header = self.header(node)
            if kind in _FUNCTIONS:
                text = "funkce " + node.name
            elif kind is ast.ClassDef:
                text = "třída " + node.name
            elif kind is ast.If:
                text = ("jen když platí: " if branch == "body" else "jen když neplatí: ") + header
            elif kind in _FORS:
                text = ("pro každou položku: " if branch == "body" else "po doběhnutí opakování: ") + header
            elif kind is ast.While:
                text = ("dokud platí: " if branch == "body" else "po doběhnutí opakování: ") + header
            elif kind in _WITHS:
                text = "s otevřeným zdrojem: " + header
            elif kind in _TRIES:
                if branch == "handler":
                    out.append({"text": "jen při chybě: " + self.header(handler), "line": handler.lineno})
                    continue
                text = {"body": "pokus (při chybě se pokračuje u except): try",
                        "orelse": "jen když v try nenastala chyba",
                        "finalbody": "vždy na závěr (finally) bloku try"}.get(branch, "try")
            elif branch == "case":
                pattern = getattr(handler, "pattern", None)
                out.append({"text": "jen pro případ: " + self.header(pattern) if pattern is not None else "jeden z případů",
                            "line": pattern.lineno if pattern is not None else node.lineno})
                continue
            else:
                text = header
            out.append({"text": text, "line": node.lineno})
        return out

    # --- signs

    def signs(self) -> list:
        line = self.line
        found = []

        def add(node, text: str) -> None:
            key = (getattr(node, "lineno", 0) != line, getattr(node, "col_offset", 0))
            found.append((key, text))
        dot = None
        stmt = self.stmt
        if isinstance(stmt, ast.AugAssign) and self.part is None and stmt.lineno == line:
            sign, words = _AUGMENTED.get(type(stmt.op), ("", ""))
            if sign:
                add(stmt.target, "%s – %s" % (sign, words))
        for node in self.nodes:
            if not _on_line(node, line):
                continue
            kind = type(node)
            starts = node.lineno == line
            if kind is ast.BoolOp:
                add(node, "and – a zároveň" if isinstance(node.op, ast.And) else "or – nebo")
            elif kind is ast.UnaryOp and isinstance(node.op, ast.Not):
                add(node, "not – ne (obrací, zda podmínka platí)")
            elif kind is ast.Compare:
                for op, right in zip(node.ops, node.comparators):
                    nothing = isinstance(right, ast.Constant) and right.value is None
                    if nothing and isinstance(op, (ast.Is, ast.Eq)):
                        add(right, "is None – hodnota chybí")
                    elif nothing and isinstance(op, (ast.IsNot, ast.NotEq)):
                        add(right, "is not None – hodnota je vyplněná")
                    elif type(op) in _COMPARE:
                        add(right, _COMPARE[type(op)][1])
            elif kind is ast.IfExp:
                add(node, "A if podmínka else B – A, když podmínka platí, jinak B")
            elif kind is ast.Call and starts:
                name = node.func.id if isinstance(node.func, ast.Name) else ""
                inner = node.args[0] if len(node.args) == 1 and isinstance(node.args[0], ast.GeneratorExp) else None
                if name in ("any", "all") and inner is not None:
                    source = self.src(inner.generators[0].iter, 40)
                    target = self.src(inner.generators[0].target, 30)
                    add(node, "%s(… for %s in %s) – platí, když to platí %s z %s"
                        % (name, target, source, "aspoň pro jednu položku" if name == "any" else "pro všechny položky",
                           source))
                if any(keyword.arg and keyword.value.lineno == line for keyword in node.keywords):
                    add(node.keywords[0].value, "název=hodnota v závorkách – vstup předaný pod svým názvem")
            elif kind in _COMPREHENSIONS and starts:
                first = node.generators[0]
                target, source = self.src(first.target, 30), self.src(first.iter, 40)
                tail = "; jen z položek, pro které platí podmínka za if" if any(gen.ifs for gen in node.generators) else ""
                if kind is ast.ListComp:
                    add(node, "[… for %s in %s] – nový seznam, jedna položka za každou položku z %s%s"
                        % (target, source, source, tail))
                elif kind is ast.SetComp:
                    add(node, "{… for %s in %s} – nová množina z položek %s%s" % (target, source, source, tail))
                elif kind is ast.DictComp:
                    add(node, "{klíč: hodnota for %s in %s} – nový slovník, jedna dvojice za každou položku z %s%s"
                        % (target, source, source, tail))
                else:
                    add(node, "… for %s in %s – postupně každá položka z %s%s" % (target, source, source, tail))
            elif kind is ast.JoinedStr and starts:
                add(node, "f\"…{x}…\" – text, do kterého se na místo složených závorek vloží hodnota")
            elif kind is ast.Lambda and starts:
                add(node, "lambda x: … – krátká funkce bez názvu; před dvojtečkou vstupy, za ní výsledek")
            elif kind is ast.Subscript and starts:
                owner = self.src(node.value, 30)
                index = node.slice
                if isinstance(index, ast.Constant) and isinstance(index.value, str):
                    add(node, "%s[%s] – položka „%s“ z %s" % (owner, self.src(index, 30), _flat(index.value, 30), owner))
                elif isinstance(index, ast.Slice):
                    add(node, "%s[od:do] – část %s; počítá se od nuly a položka „do“ už do ní nepatří" % (owner, owner))
                elif _is_number(index):
                    add(node, "%s[%s] – položka podle pořadí; počítá se od nuly (záporné číslo od konce)"
                        % (owner, self.src(index)))
                else:
                    add(node, "%s[%s] – položka z %s vybraná podle %s" % (owner, self.src(index, 30), owner,
                                                                           self.src(index, 30)))
            elif kind is ast.BinOp and type(node.op) in _BINARY:
                add(node.right, _BINARY[type(node.op)][1])
            elif kind is ast.Constant and starts and node.value is None:
                add(node, "None – prázdná hodnota")
            elif kind is ast.Constant and starts and (node.value is True or node.value is False):
                add(node, "True / False – ano / ne")
            elif kind is ast.Starred and starts:
                add(node, "* před názvem – položky seznamu se předají jednotlivě")
            elif kind is ast.Attribute and starts and dot is None:
                dot = node
        out = []
        for _key, text in sorted(found, key=lambda item: item[0]):
            if text in out or (text.startswith("None –") and any(item.startswith("is ") for item in out)):
                continue
            out.append(text)
        if dot is not None:
            out.append("tečka (a.b) – b je položka nebo funkce, která patří k a")
        return out

    # --- names

    def scope(self, function) -> dict:
        """name -> bindings of a function as (kind, line, node), parameters first."""
        key = id(function)
        if key in self.view.scopes:
            return self.view.scopes[key]
        table: dict = {}

        def bind(name: str, kind: str, line: int, node) -> None:
            table.setdefault(name, []).append((kind, line, node))
        args = function.args
        for arg in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs) \
                + [item for item in (args.vararg, args.kwarg) if item is not None]:
            bind(arg.arg, "param", function.lineno, arg)
        outside = set()
        todo = list(reversed(function.body))
        while todo:
            node = todo.pop()
            kind = type(node)
            if kind in _FUNCTIONS or kind is ast.ClassDef:
                bind(node.name, "def", node.lineno, node)
                continue
            if kind in (ast.Global, ast.Nonlocal):
                outside.update(node.names)
            elif kind is ast.Assign:
                for target in node.targets:
                    for name, _where in _target_names(target):
                        bind(name, "assign", node.lineno, node)
            elif kind in (ast.AnnAssign, ast.AugAssign):
                for name, _where in _target_names(node.target):
                    bind(name, "assign", node.lineno, node)
            elif kind in _FORS:
                whole = isinstance(node.target, ast.Name)
                for name, _where in _target_names(node.target):
                    bind(name, "for" if whole else "for-part", node.lineno, node)
            elif kind in _WITHS:
                for item in node.items:
                    if item.optional_vars is not None:
                        for name, _where in _target_names(item.optional_vars):
                            bind(name, "with", node.lineno, node)
            elif kind in (ast.Import, ast.ImportFrom):
                for alias in node.names:
                    bind((alias.asname or alias.name).split(".")[0], "import", node.lineno, node)
            for field in _BLOCK_FIELDS:
                block = getattr(node, field, None)
                if _is_block(block):
                    todo.extend(reversed(block))
            for handler in getattr(node, "handlers", ()):
                if handler.name:
                    bind(handler.name, "except", handler.lineno, handler)
                todo.extend(reversed(handler.body))
            for case in getattr(node, "cases", ()):
                todo.extend(reversed(case.body))
        for name in outside:
            table.pop(name, None)
        self.view.scopes[key] = table
        return table

    def inner_names(self) -> dict:
        """Names that exist only inside one expression of the statement: name -> [(words, node)]."""
        out = {}
        for node in self.nodes:
            if type(node) in _COMPREHENSIONS:
                for generator in node.generators:
                    for name, _where in _target_names(generator.target):
                        out.setdefault(name, []).append(
                            ("položka z %s (platí jen uvnitř tohoto zápisu)" % self.src(generator.iter, 50), node))
            elif isinstance(node, ast.Lambda):
                args = node.args
                for arg in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
                    out.setdefault(arg.arg, []).append(("vstup krátké funkce (lambda)", node))
            elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
                out.setdefault(node.target.id, []).append(("nastaveno zápisem := uvnitř tohoto řádku", node))
        return out

    def functions_around(self) -> list:
        return [node for node, _branch, _handler in reversed(self.chain) if isinstance(node, _FUNCTIONS)]

    def local(self, name: str):
        """The entry for a name bound in a function around the line, None when it is not one."""
        for function in self.functions_around():
            bindings = self.scope(function).get(name)
            if not bindings:
                continue
            first = bindings[0]
            if first[0] == "param":
                arg = first[2]
                words = _type_words(self.src(arg.annotation)) if arg.annotation is not None else ""
                origin = "vstup funkce %s%s" % (function.name, " (%s)" % words if words else "")
                later = [item for item in bindings[1:] if item[1] < self.line]
                if later:
                    origin += "; na ř. %d se nastavuje znovu" % later[-1][1]
                    return {"origin": origin, "line": later[-1][1], "source": self.module.code_of(later[-1][1])}
                return {"origin": origin, "line": function.lineno, "source": ""}
            above = [item for item in bindings if item[1] < self.line] or \
                    [item for item in bindings if item[1] == self.line and item[0] != "assign"]
            kind, line, node = (above or bindings)[-1]
            source = _flat(self.module.code_of(line), _SOURCE_LIMIT)
            if kind == "for":
                origin = "položka z %s, ř. %d" % (self.src(node.iter, 50), line)
            elif kind == "for-part":
                origin = "část položky z %s, ř. %d" % (self.src(node.iter, 50), line)
            elif kind == "with":
                origin = "otevřeno na ř. %d" % line
            elif kind == "except":
                origin = "chyba zachycená na ř. %d" % line
            elif kind == "def":
                origin = "funkce zapsaná uvnitř této funkce, ř. %d" % line
            elif kind == "import":
                origin = "načteno na ř. %d" % line
            else:
                origin = ("naposledy nastaveno na ř. %d" if above else "nastavuje se až na ř. %d") % line
                places = len({item[1] for item in bindings if item[0] == "assign"})
                if places > 1:
                    origin += " (nastavuje se %s)" % _places(places)
            return {"origin": origin, "line": line, "source": source, "binding": (kind, node)}
        return None

    def def_words(self, found: dict, loaded: str = "") -> dict:
        target = found["def"]
        word = "třída" if target.kind == "class" else "funkce"
        elsewhere = found["path"] != self.path
        if elsewhere:
            origin = "%s načtená z %s" % (word, loaded or self.project.dotted_of(found["path"]))
        else:
            origin = "%s tohoto souboru, ř. %d" % (word, target.line)
        if target.doc:
            origin += ": " + target.doc
        if target.kind == "function" and target.optional:
            origin += " Může vrátit prázdnou hodnotu."
        return {"origin": origin, "line": None if elsewhere else target.line, "source": "",
                "target": {"path": found["path"], "line": target.line} if elsewhere else None}

    def found_words(self, found: dict):
        """The entry for what ``_Project.lookup`` / ``member`` returned."""
        kind = found["kind"]
        if kind == "def":
            return self.def_words(found)
        elsewhere = found.get("path") not in (None, self.path)
        target = None
        if kind == "const":
            record = found["record"]
            value = record["words"] or record["value"]
            if elsewhere:
                origin = "hodnota načtená z %s, ř. %d" % (self.project.dotted_of(found["path"]), record["line"])
                target = {"path": found["path"], "line": record["line"]}
            else:
                origin = "hodnota souboru, ř. %d" % record["line"]
            if found["count"] > 1:
                origin += " (nastavuje se %s)" % _places(found["count"])
            elif value:
                origin += ": " + value
            return {"origin": origin, "line": None if elsewhere else record["line"], "source": "", "target": target}
        if kind == "module":
            module = self.project.module(found["path"])
            origin = "soubor projektu " + found["path"]
            if module is not None and module.doc:
                origin += ": " + module.doc
            return {"origin": origin, "line": None, "source": "", "target": {"path": found["path"], "line": 1}}
        if kind == "external":
            top = found["module"].split(".")[0]
            if found.get("relative"):
                return {"origin": "načteno z %s" % found["written"], "line": None, "source": "", "target": None}
            words = _LIBRARY_WORDS.get((top, found["name"])) or (_LIBRARY_WORDS.get((top, "")) if not found["name"] else "")
            if top in _STDLIB:
                origin = "součást Pythonu (modul %s)" % found["module"]
            else:
                origin = "z knihovny %s (není součástí projektu)" % top
            return {"origin": origin + (": " + words if words else ""), "line": None, "source": "", "target": None}
        if kind == "unknown":
            return {"origin": "načteno z %s" % found["written"], "line": None, "source": "",
                    "target": {"path": found["path"], "line": 1}}
        cls = found["class"]
        if kind == "field":
            field = found["field"]
            origin = "položka třídy %s" % cls.name
            words = _type_words(field["annotation"])
            if words:
                origin += " (%s)" % words
            if field["comment"]:
                origin += ": " + field["comment"]
            line = field["line"]
        else:
            attr = found["attr"]
            origin = "položka třídy %s, nastavená na ř. %d" % (cls.name, attr["line"])
            if attr["value"]:
                origin += ": " + attr["value"]
            if attr["comment"]:
                origin += " – " + attr["comment"]
            line = attr["line"]
        return {"origin": origin, "line": None if elsewhere else line, "source": "",
                "target": {"path": found["path"], "line": line} if elsewhere else None}

    def name_entry(self, name: str):
        found = self.local(name)
        if found is not None:
            found.pop("binding", None)
            found.setdefault("target", None)
            return found
        looked = self.project.lookup(self.path, name)
        if looked is not None:
            return self.found_words(looked)
        if name in ("True", "False", "None"):
            return None
        if hasattr(builtins, name):
            words = _BUILTIN_WORDS.get(name)
            return {"origin": "součást Pythonu" + (": " + words if words else ""), "line": None, "source": "",
                    "target": None}
        return {"origin": "v tomto souboru se nenastavuje; původ aplikace neurčila", "line": None, "source": "",
                "target": None}

    def class_of(self, name: str):
        """The class of the project behind a name of the function: self, an annotated input, ``x = Class(...)``."""
        for function in self.functions_around():
            bindings = self.scope(function).get(name)
            if not bindings:
                continue
            kind, _line, node = bindings[0]
            if kind == "param":
                args = function.args
                first = (list(args.posonlyargs) + list(args.args))[:1]
                if first and first[0] is node and self.cls is not None \
                        and not any(_decorator_name(item) == "staticmethod" for item in function.decorator_list):
                    for target in self.module.defs.get(self.cls.name, ()):
                        if target.kind == "class" and target.line == self.cls.lineno:
                            return {"kind": "def", "path": self.path, "def": target}
                if node.annotation is not None:
                    return self.project.class_of_type(self.path, self.src(node.annotation))
                return None
            assigned = [item for item in bindings if item[0] == "assign" and item[1] <= self.line]
            if len({item[1] for item in bindings}) == 1 and assigned:
                node = assigned[0][2]
                value = getattr(node, "value", None)
                annotation = getattr(node, "annotation", None)
                if annotation is not None:
                    return self.project.class_of_type(self.path, self.src(annotation))
                if isinstance(value, ast.Call) and _dotted(value.func) and len(getattr(node, "targets", [1])) == 1 \
                        and isinstance(node.targets[0], ast.Name):
                    found = self.project.dotted(self.path, _dotted(value.func))
                    if found and found["kind"] == "def" and found["def"].kind == "class":
                        return found
            return None
        return None

    def attribute_entry(self, base: str, attr: str):
        if self.local(base) is None:
            looked = self.project.lookup(self.path, base)
            if looked is None:
                return None
            if looked["kind"] == "module":
                found = self.project.lookup(looked["path"], attr)
            elif looked["kind"] == "def" and looked["def"].kind == "class":
                found = self.project.member(looked["path"], looked["def"], attr)
            else:
                return None
        else:
            cls = self.class_of(base)
            found = self.project.member(cls["path"], cls["def"], attr) if cls else None
        return self.found_words(found) if found else None

    def names(self) -> list:
        line = self.line
        inner = self.inner_names()
        seen = set()
        out = []
        bases = {}
        for node in self.nodes:
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.lineno == line:
                bases.setdefault((node.value.lineno, node.value.col_offset), node)
        ordered = sorted((node for node in self.nodes if isinstance(node, ast.Name) and node.lineno == line),
                         key=lambda node: node.col_offset)
        for node in ordered:
            name = node.id
            attribute = bases.get((node.lineno, node.col_offset))
            if attribute is not None and not any(_on_line(owner, line) for _words, owner in inner.get(name, ())):
                dotted = "%s.%s" % (name, attribute.attr)
                if dotted not in seen:
                    entry = self._safe(self.attribute_entry, name, attribute.attr)
                    if entry is not None:
                        seen.add(dotted)
                        out.append(dict(entry, name=dotted))
            if not isinstance(node.ctx, ast.Load) or name in seen:
                continue
            seen.add(name)
            inside = [words for words, owner in inner.get(name, ()) if _on_line(owner, line)]
            if inside:
                out.append({"name": name, "origin": inside[0], "line": None, "source": "", "target": None})
                continue
            entry = self._safe(self.name_entry, name)
            if entry is not None:
                out.append(dict(entry, name=name))
        return [{"name": item["name"], "origin": item["origin"], "line": item.get("line"),
                 "source": item.get("source", ""), "target": item.get("target")} for item in out]

    def _safe(self, function, *args):
        try:
            return function(*args)
        except Exception:      # noqa: BLE001 - one name that cannot be explained does not take the others away
            if _STRICT:
                raise
            return None

    # --- the call the line is part of

    def resolve_call(self, call: ast.Call):
        """(found, sure) for the function or class a call names, None when it is not one of the project."""
        dotted = _dotted(call.func)
        if not dotted:
            return None
        parts = dotted.split(".")
        if self.local(parts[0]) is None:
            found = self.project.dotted(self.path, dotted)
            if found and found["kind"] == "def":
                return found, True
            if len(parts) == 1:
                return None
        elif len(parts) == 2:
            cls = self.class_of(parts[0])
            found = self.project.member(cls["path"], cls["def"], parts[1]) if cls else None
            if found and found["kind"] == "def":
                return found, True
        name = parts[-1]
        if len(parts) > 1 and name not in _COMMON_METHODS and not name.startswith("__"):
            found = self.project.unique_def(name)
            if found is not None and found["def"].owner:
                return found, False
        return None

    def call(self):
        line = self.line
        calls = [node for node in self.nodes if isinstance(node, ast.Call) and _on_line(node, line)
                 and (node.args or node.keywords)]
        # a call the line continues comes first (the innermost one), then the outermost call of the line
        continued = sorted((node for node in calls if node.lineno < line), key=lambda node: -node.lineno)
        started = sorted((node for node in calls if node.lineno == line), key=lambda node: node.col_offset)
        for node in continued + started:
            resolved = self.resolve_call(node)
            if resolved is None:
                continue
            found, sure = resolved
            inputs = self.project.inputs(found)
            if inputs is None:
                continue
            positional = [item for item in inputs if item[4] == "pos"]
            comments = {item[0]: item[2] for item in inputs}
            args = []
            for index, arg in enumerate(node.args):
                if isinstance(arg, ast.Starred):
                    args.append({"name": "", "value": self.src(arg, 80), "comment": ""})
                    positional = []
                    continue
                name = positional[index][0] if index < len(positional) else ""
                args.append({"name": name, "value": self.src(arg, 80), "comment": comments.get(name, "")})
            for keyword in node.keywords:
                name = keyword.arg or ""
                args.append({"name": name, "value": ("" if name else "**") + self.src(keyword.value, 80),
                             "comment": comments.get(name, "")})
            callee = _dotted(node.func)
            target = found["def"]
            likely = "%s.%s" % (target.owner, target.name) if target.owner else target.name
            return {"callee": callee if sure else "%s (pravděpodobně %s)" % (callee, likely),
                    "line": node.lineno, "args": args, "sure": sure,
                    "target": {"path": found["path"], "line": found["def"].line}}
        return None

    # --- defaults

    def defaults(self) -> list:
        stmt = self.stmt
        out = []
        if isinstance(stmt, _FUNCTIONS) and self.part is None and self.line >= stmt.lineno:
            target = next((item for item in self.module.defs.get(stmt.name, ()) if item.line == stmt.lineno), None)
            if target is None:
                return []
            for param in target.params:
                if param.default is None or param.kind not in ("pos", "kw"):
                    continue
                if self.line != stmt.lineno and param.line != self.line:
                    continue       # a header written over several lines: only the inputs of this line
                inputs = [(item.name, item.kind) for item in target.params]
                use = _default_use(self.project, target.name, inputs, param.name, bool(target.owner))
                out.append({"name": param.name, "value": param.default,
                            "text": "Výchozí hodnota vstupu %s. Použije se jen tam, kde volající nepředá vlastní. %s"
                                    % (param.name, use["text"])})
        elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None and self.cls is not None \
                and self.function is None and isinstance(stmt.target, ast.Name):
            target = next((item for item in self.module.defs.get(self.cls.name, ()) if item.line == self.cls.lineno), None)
            if target is None or not target.record:
                return []
            inputs = self.project.constructor(self.path, target)
            if not inputs or stmt.target.id not in [item[0] for item in inputs]:
                return []
            use = _default_use(self.project, target.name, [(item[0], item[4]) for item in inputs], stmt.target.id, False)
            out.append({"name": stmt.target.id, "value": self.src(stmt.value),
                        "text": "Výchozí hodnota položky %s. Použije se jen tam, kde zápis %s(…) nepředá vlastní. %s"
                                % (stmt.target.id, target.name, use["text"])})
        return out

    def helpers(self) -> tuple:
        out = []
        for name in sorted(self.module.top):
            record = self.module.top[name][-1]
            if record["kind"] != "from":
                continue
            found = self.project.lookup(self.path, name)
            if not found or found["kind"] != "def" or found["def"].kind != "function":
                continue
            target = found["def"]
            out.append({"name": name, "signature": target.signature() if name == target.name
                        else "%s = %s" % (name, target.signature()), "doc": target.doc, "optional": target.optional,
                        "path": found["path"], "line": target.line})
        return out[:_HELPER_LIMIT], len(out)


def _calls_of(project: _Project, name: str) -> list:
    """Every call of a name in the program (tests left out) as (path, _Call)."""
    out = []
    for path in project.paths():
        if pyfacts.is_test_path(path):
            continue
        module = project.module(path)
        if module is None or not module.ok:
            continue
        out.extend((path, call) for call in module.indexed().calls.get(name, ()))
    return out


def _default_use(project: _Project, name: str, inputs: list, param: str, method: bool) -> dict:
    """Where the default of one input applies: {"text", "calls", "passing", "known"}."""
    unsure = project.count_defs(name) != 1
    calls = _calls_of(project, name)
    if not method:
        calls = [item for item in calls if not item[1].attr or project.count_defs(name) == 1]
    positional = [item[0] for item in inputs if item[1] == "pos"]
    index = positional.index(param) if param in positional else None
    if any(item[1] in ("star", "starstar") for item in inputs) and index is not None:
        star_before = False
        for item in inputs:
            if item[0] == param:
                break
            star_before = star_before or item[1] == "star"
        index = None if star_before else index
    passing = []
    for path, call in calls:
        if call.star or call.starstar:
            return {"text": "Kde se použije, nelze určit (některé volání předává vstupy hromadně, zápisem * nebo **).",
                    "calls": len(calls), "passing": None, "known": False}
        if param in call.keywords:
            passing.append((path, call, call.keywords[param]))
        elif index is not None and len(call.positional) > index:
            passing.append((path, call, call.positional[index]))
    word = "Pravděpodobně: " if unsure else ""
    total = len(calls)

    def place(path: str, call: _Call) -> str:
        label = call.label()
        return "%s%s ř. %d" % (label + ", " if label else "", path, call.line)
    if not total:
        text = "Volání jménem %s aplikace v programu nenašla." % name
    elif not passing:
        text = ("Jediné volání (%s) vlastní hodnotu nepředává; výchozí tam platí." % place(*calls[0]) if total == 1
                else "Žádné z %d volání vlastní hodnotu nepředává; výchozí platí všude." % total)
    elif len(passing) == total:
        if total == 1:
            path, call, where = passing[0]
            module = project.module(path)
            value = _flat(module.between(*where), 60) if module is not None else ""
            text = "Jediné volání (%s) předává vlastní hodnotu%s; výchozí hodnota se tedy nepoužije." \
                % (place(path, call), ": " + value if value else "")
        else:
            text = "Všech %d volání předává vlastní hodnotu; výchozí hodnota se tedy nepoužije." % total
    else:
        text = "Vlastní hodnotu předává %d z %d volání; výchozí platí u ostatních." % (len(passing), total)
    return {"text": word + text if unsure and total else text, "calls": total, "passing": len(passing),
            "known": not unsure}


def _default_only(project: _Project, path: str, name: str):
    """A number of a file that is only the default of inputs whose every call passes its own value, else None."""
    module = project.module(path)
    if module is None:
        return None
    records = module.top.get(name) or []
    if len(records) != 1 or records[0]["kind"] != "assign" or not records[0]["number"]:
        return None
    reads = 0
    uses = []
    for other in project.paths():
        found = project.module(other)
        if found is None or not found.ok:
            continue
        if other != path and name not in found.top and not found.star:
            continue           # the name does not reach that file
        if other != path:
            looked = project.lookup(other, name)
            if looked is None and not found.star:
                continue
            if looked is not None and not (looked["kind"] == "const" and looked["path"] == path):
                continue
        index = found.indexed()
        if index.strings.get(name) or index.stores.get(name, 0) > (1 if other == path else 0):
            return None
        reads += index.names.get(name, 0)
        uses.extend((other, item) for item in index.defaults.get(name, ()))
    for other in project.paths():
        found = project.module(other)
        if found is not None and found.ok:
            index = found.indexed()
            if index.attrs.get(name) or index.strings.get(name):
                return None    # read as module.NAME, or by its name written as a text, somewhere
    if not uses or reads != len(uses):
        return None
    parts = []
    for other, (function, param, line) in uses:
        target = project.unique_def(function)
        if target is None or target["path"] != other or target["def"].line != line:
            return None
        inputs = [(item.name, item.kind) for item in target["def"].params]
        use = _default_use(project, function, inputs, param, bool(target["def"].owner))
        if not use["known"] or not use["calls"] or use["passing"] != use["calls"]:
            return None
        # the function handed over as a value (a callback, another name for it) may be called without the input
        mentions = called = 0
        for third in project.paths():
            module = project.module(third)
            if module is None or not module.ok:
                continue
            index = module.indexed()
            mentions += index.names.get(function, 0) + index.attrs.get(function, 0) + index.strings.get(function, 0)
            called += len(index.calls.get(function, ()))
        if mentions != called:
            return None
        calls = _calls_of(project, function)
        if len(calls) == 1:
            where = "jediné volání (%s%s ř. %d) předává vlastní" % (
                calls[0][1].label() + ", " if calls[0][1].label() else "", calls[0][0], calls[0][1].line)
        else:
            where = "všech %d volání předává vlastní" % len(calls)
        parts.append((function, param, where))
    function, param, where = parts[0]
    if len(parts) == 1:
        text = "%s je jen výchozí hodnota vstupu %s funkce %s; %s. Změna této hodnoty se v programu neprojeví." \
            % (name, param, function, where)
    else:
        text = "%s je jen výchozí hodnota vstupů %s funkcí; všechna jejich volání předávají vlastní. " \
               "Změna této hodnoty se v programu neprojeví." % (name, _count(len(parts), "", "", "").strip())
    return {"path": path, "line": records[0]["line"], "name": name, "function": function, "parameter": param,
            "text": text}


# ------------------------------------------------------------------------------------------- public

def explain(text: str, line: int, sources: dict | None = None, path: str = "") -> dict:
    """What line ``line`` (from 1) of a Python text is. {} when the text does not parse or the line holds no
    code; the keys are described at the top of the module. Never raises because of the content."""
    if not isinstance(text, str) or not isinstance(line, int) or isinstance(line, bool):
        return {}
    try:
        return _explain(text, line, sources, path if isinstance(path, str) else "")
    except Exception:      # noqa: BLE001 - an explanation is never worth an error on the page
        if _STRICT:
            raise
        return {}
    finally:
        _CACHE.settle()


def _explain(text: str, line: int, sources, path: str) -> dict:
    path = path or "<soubor>.py"
    project = _Project(sources, path, text)
    module = project.module(path)
    if module is None or not module.ok or not module.code_of(line):
        return {}
    view = _CACHE.view(module)
    if view is None:
        return {}
    work = _Explainer(project, path, module, view, line)
    if work.stmt is None:
        return {}
    title, words = work.describe()
    helpers, total = work._safe(work.helpers) or ([], 0)
    call = work._safe(work.call)
    if call and call["line"] < line and (not words or "pokračování" in title):
        words = "Řádek je pokračování zápisu %s(…) z ř. %d.%s" % (call["callee"].split(" (")[0], call["line"],
                                                                   " " + words if words else "")
    return {
        "statement": {"line": _first_line(work.stmt), "end_line": work.stmt.end_lineno or work.stmt.lineno},
        "title": title,
        "text": words,
        "where": work._safe(work.where) or [],
        "signs": work._safe(work.signs) or [],
        "names": work._safe(work.names) or [],
        "call": call,
        "defaults": work._safe(work.defaults) or [],
        "helpers": helpers,
        "helpers_total": total,
    }


def unused_defaults(sources: dict) -> list:
    """Numbers set at the level of a file whose change has no effect: each is only the default of an input and
    every call in the program passes its own value. [{"path", "line", "name", "function", "parameter", "text"}]"""
    out = []
    try:
        project = _Project(sources)
        for path in project.paths():
            if pyfacts.is_test_path(path):
                continue
            module = project.module(path)
            if module is None or not module.ok:
                continue
            for name, records in sorted(module.top.items()):
                if len(records) == 1 and records[0]["kind"] == "assign" and records[0]["number"]:
                    found = _default_only(project, path, name)
                    if found:
                        out.append(found)
    except Exception:      # noqa: BLE001 - a list that cannot be made is an empty one
        if _STRICT:
            raise
        return []
    finally:
        _CACHE.settle()
    return sorted(out, key=lambda item: (item["path"], item["line"]))
