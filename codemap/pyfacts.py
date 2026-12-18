"""Facts about Python source read with ``ast``: every text, number and flag written in the code with its
role, the parameters of the functions and classes of a project, where the same text occurs, and the
collections that can be extended without writing the notation by hand.

Everything is returned as plain dicts and lists (they are sent to the page as JSON). The roles are only
those that follow from the syntax; where the syntax does not say, the role is empty rather than guessed.
"""
from __future__ import annotations

import ast
import bisect
import re
import sys
import tokenize

_LINE_END = re.compile(r"\r\n|\r|\n")
_SIMPLE_STRING = re.compile(r"""[rRuUbB]{0,2}(?:"(?:[^"\\\r\n]|\\[^\r\n])*"|'(?:[^'\\\r\n]|\\[^\r\n])*')""")
_PLACEHOLDER = re.compile(r"\{[A-Za-z0-9_.\[\]]*(?:![rsa])?(?::[^{}]*)?\}"
                          r"|%(?:\([A-Za-z0-9_]+\))?[-#0+]*(?:\d+|\*)?(?:\.\d+)?[sdifgrxXeEo]")
_INTERNAL = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")
_THOUSANDS = re.compile(r"[-+]?\d{1,3}(?:[ \u00a0]\d{3})+(?:[.,]\d+)?")
_NUMBER = re.compile(r"(-?)(\d+)?(\.\d*)?([eE][-+]?\d+)?")
_LOOKUP_METHODS = frozenset({"index", "get", "pop", "setdefault", "startswith", "endswith", "count", "find"})
_LOOKUP_FUNCTIONS = frozenset({"getattr", "hasattr", "setattr"})
_MEMBERSHIP = (ast.In, ast.NotIn)
_EQUALITY = (ast.Eq, ast.NotEq, ast.In, ast.NotIn)
_DISPLAYS = (ast.Dict, ast.List, ast.Tuple, ast.Set)
_SHAPES = {ast.Dict: "dict", ast.List: "list", ast.Tuple: "tuple", ast.Set: "set"}
# a method with one of these names may belong to a built-in value, so its parameters are never taken
# from a project function of the same name
_COMMON_METHODS = frozenset(name for kind in (str, bytes, list, dict, set, frozenset, tuple, int, float, object)
                            for name in dir(kind)) | frozenset({"read", "write", "close", "open", "seek", "flush",
                                                                "readline", "readlines", "writelines"})
_STDLIB = frozenset(getattr(sys, "stdlib_module_names", ())) or frozenset({
    "os", "sys", "re", "json", "math", "time", "datetime", "itertools", "functools", "collections", "typing",
    "pathlib", "shutil", "subprocess", "logging", "decimal", "csv", "io", "string", "random", "copy", "enum",
    "dataclasses", "unittest", "tempfile", "threading", "urllib", "http", "sqlite3", "zipfile", "hashlib"})
_NO_FIELDS = frozenset({"object", "ABC", "Generic", "Protocol"})
# base classes whose methods a project class does not replace by accident
_OWN_BASES = _NO_FIELDS | frozenset({"NamedTuple", "Enum", "Exception"})
_BINDING = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_SKIPPED_FIELDS = frozenset({"annotation", "returns", "ctx", "op", "ops"})
_OLD_PARSER = sys.version_info < (3, 12)
_GROUP_WIDTH = 90
_NAME_WIDTH = 60
_LINE_LIMIT = 100


# ----------------------------------------------------------------------------------------- positions

class _Source:
    """The text with the lines as Python's parser counts them (only \\n, \\r\\n and \\r end a line)."""

    def __init__(self, text: str):
        self.text = text
        self.starts = [0] + [match.end() for match in _LINE_END.finditer(text)]
        # ast refuses a byte order mark inside str; it is cut off for parsing and counted back in columns
        self.bom = 1 if text.startswith("\ufeff") else 0
        self._encoded: dict = {}
        # node -> (start, end) for nodes the parser misplaced (see _hole_positions); they win over the tree
        self.moved: dict = {}

    @property
    def code(self) -> str:
        return self.text[self.bom:]

    @property
    def count(self) -> int:
        return len(self.starts)

    def line(self, number: int) -> str:
        """The line without its line break."""
        if not 1 <= number <= len(self.starts):
            return ""
        end = self.starts[number] if number < len(self.starts) else len(self.text)
        return self.text[self.starts[number - 1]:end].rstrip("\r\n")

    def col(self, number: int, byte_col: int) -> int:
        """Column in characters for a column that ast gives in UTF-8 bytes."""
        shift = self.bom if number == 1 else 0
        if number not in self._encoded:
            # None marks a line where bytes and characters are the same thing; otherwise the table says
            # for every byte offset which character it belongs to
            line = self.line(number)[shift:]
            table = None
            if not line.isascii():
                table = []
                for index, char in enumerate(line):
                    code = ord(char)
                    table.extend((index,) * (1 if code < 0x80 else 2 if code < 0x800 else 3 if code < 0x10000 else 4))
                table.append(len(line))
            self._encoded[number] = table
        table = self._encoded[number]
        if table is None:
            return byte_col + shift
        return table[max(0, min(byte_col, len(table) - 1))] + shift

    def offset(self, number: int, col: int) -> int:
        number = min(max(number, 1), len(self.starts))
        return min(self.starts[number - 1] + col, len(self.text))

    def position(self, offset: int) -> tuple:
        number = bisect.bisect_right(self.starts, offset)
        return number, offset - self.starts[number - 1]

    def start(self, node: ast.AST) -> int:
        if self.moved and node in self.moved:
            return self.moved[node][0]
        return self.offset(node.lineno, self.col(node.lineno, node.col_offset))

    def end(self, node: ast.AST) -> int:
        if self.moved and node in self.moved:
            return self.moved[node][1]
        return self.offset(node.end_lineno, self.col(node.end_lineno, node.end_col_offset))

    def line_end(self, offset: int) -> int:
        """Offset of the line break (or of the end of the text) of the line that holds the offset."""
        number = self.position(offset)[0]
        return self.starts[number - 1] + len(self.line(number))

    def tokens(self, only: int = -1) -> list:
        """(type, text, (line, col), (end line, end col)) with columns in characters, all or of one type;
        what was read before an error of the tokenizer is kept."""
        lines = [self.line(number) + "\n" for number in range(1, len(self.starts) + 1)]
        lines[0] = lines[0][self.bom:]
        feed = iter(lines)
        out = []
        try:
            for token in tokenize.generate_tokens(lambda: next(feed, "")):
                if only >= 0 and token.type != only:
                    continue
                start, end = token.start, token.end
                if self.bom:
                    start = (start[0], start[1] + 1) if start[0] == 1 else start
                    end = (end[0], end[1] + 1) if end[0] == 1 else end
                out.append((token.type, token.string, start, end))
        except Exception:      # noqa: BLE001 - the tokenizer is stricter than the parser in rare cases
            pass
        return out


def source_slice(text: str, line: int, col: int, end_line: int, end_col: int) -> str:
    """The part of the text between two positions as ``literals`` and ``containers`` give them
    (lines from 1, columns in characters from 0, the end is exclusive)."""
    source = _Source(text)
    return text[source.offset(line, col):source.offset(end_line, end_col)]


def _parse(source: _Source) -> ast.AST:
    return ast.parse(source.code)


class _Comments:
    """Comments of a source by line; the tokenizer runs only when a line with a hash is asked for."""

    def __init__(self, source: _Source):
        self.source = source
        self.found = None if "#" in source.text else {}

    def at(self, line: int):
        """(text without the hash, True when nothing but the comment is on the line) or None."""
        if self.found is None:
            if "#" not in self.source.line(line):
                return None
            self.found = {}
            for _kind, string, start, _end in self.source.tokens(tokenize.COMMENT):
                alone = not self.source.line(start[0])[:start[1]].strip("\ufeff \t\f")
                self.found[start[0]] = (string.lstrip("#").strip(), alone)
        return self.found.get(line)

    def trailing(self, line: int) -> str:
        found = self.at(line)
        return found[0] if found and not found[1] else ""

    def above(self, line: int) -> list:
        """The comment lines that stand right above the line, top to bottom."""
        block = []
        line -= 1
        found = self.at(line)
        while found and found[1]:
            block.insert(0, found[0])
            line -= 1
            found = self.at(line)
        return block


# ----------------------------------------------------------------------------------- string notation

def _skip_string(raw: str, start: int):
    """Index after the string that opens at ``start`` (a quote), None when it does not close."""
    quote = raw[start:start + 3] if raw[start:start + 3] in ('"""', "'''") else raw[start]
    index = start + len(quote)
    while index < len(raw):
        if raw[index] == "\\":
            index += 2
        elif raw.startswith(quote, index):
            return index + len(quote)
        else:
            index += 1
    return None


def _hole_end(raw: str, start: int):
    """(index after the hole of an f-string that opens at ``start`` (a brace), index where its expression
    ends and the conversion or the format begins); None when the hole does not close."""
    depth = 0
    index = start
    spec = 0
    while index < len(raw):
        char = raw[index]
        if spec:
            # in the format part quotes are plain characters; only a nested hole and the end matter
            if char == "{":
                found = _hole_end(raw, index)
                if found is None:
                    return None
                index = found[0]
                continue
            if char == "}":
                return index + 1, spec
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0:
                return index + 1, index
        elif char in "\"'":
            index = _skip_string(raw, index)
            if index is None:
                return None
            continue
        elif char == ":" and depth == 1:
            spec = index
        elif char == "!" and depth == 1 and raw[index + 1:index + 2] != "=":
            spec = index
        index += 1
    return None


def _pieces(raw: str):
    """The adjacent strings that make one literal: [(prefix, quote, parts)], a part being ("text", source)
    or ("hole", source, index of its brace in ``raw``, index where its expression ends).
    None when the notation is not understood."""
    out = []
    index = 0
    size = len(raw)
    while index < size:
        char = raw[index]
        if char in " \t\r\n\f\\":
            index += 1
            continue
        if char == "#":
            found = _LINE_END.search(raw, index)
            index = found.end() if found else size
            continue
        begin = index
        while index < size and raw[index] in "rRbBuUfF":
            index += 1
        prefix = raw[begin:index].lower()
        if index >= size or raw[index] not in "\"'":
            return None
        quote = raw[index:index + 3] if raw[index:index + 3] in ('"""', "'''") else raw[index]
        index += len(quote)
        holes = "f" in prefix
        plain = "r" in prefix
        parts = []
        segment = index
        while True:
            if index >= size:
                return None
            char = raw[index]
            if char == "\\":
                follower = raw[index + 1:index + 2]
                if not plain and raw.startswith("N{", index + 1):
                    close = raw.find("}", index)
                    if close < 0:
                        return None
                    index = close + 1
                elif holes and follower in "{}":
                    index += 1
                elif plain and follower not in "\"'\\":
                    index += 1
                else:
                    index += 2
            elif raw.startswith(quote, index):
                break
            elif holes and char == "{":
                if raw.startswith("{{", index):
                    index += 2
                    continue
                found = _hole_end(raw, index)
                if found is None:
                    return None
                parts.append(("text", raw[segment:index]))
                parts.append(("hole", raw[index:found[0]], index, found[1]))
                index = segment = found[0]
            else:
                index += 1
        parts.append(("text", raw[segment:index]))
        out.append((prefix, quote, parts))
        index += len(quote)
    return out or None


def _decode(prefix: str, quote: str, segment: str) -> str:
    """The value of a piece of string source that has no holes."""
    segment = segment.replace("\r\n", "\n").replace("\r", "\n")
    if "\\" not in segment or "r" in prefix:
        return segment
    return ast.literal_eval(quote + segment + quote)


def _template(pieces: list) -> str:
    out = []
    for prefix, quote, parts in pieces:
        holes = "f" in prefix
        for part in parts:
            segment = part[1]
            if part[0] == "hole":
                out.append(segment)
            else:
                if holes:
                    segment = segment.replace("{{", "{").replace("}}", "}")
                out.append(_decode(prefix.replace("f", ""), quote, segment))
    return "".join(out)


def _template_from_tree(node: ast.JoinedStr) -> str:
    """The template rebuilt from the tree: used only when the notation of the source is not understood."""
    out = []
    for part in node.values:
        if isinstance(part, ast.Constant):
            out.append(str(part.value))
        elif isinstance(part, ast.FormattedValue):
            hole = ast.unparse(part.value)
            if part.conversion and part.conversion > 0:
                hole += "!" + chr(part.conversion)
            if isinstance(part.format_spec, ast.JoinedStr):
                hole += ":" + _template_from_tree(part.format_spec)
            out.append("{" + hole + "}")
    return "".join(out)


def _hole_count(node: ast.JoinedStr) -> int:
    return sum(1 for part in node.values if isinstance(part, ast.FormattedValue))


def _written_as(raw: str, node: ast.AST) -> bool:
    """True when the piece of source reads as exactly this node."""
    try:
        return ast.dump(ast.parse("(" + raw + ")", mode="eval").body) == ast.dump(node)
    except Exception:      # noqa: BLE001
        return False


def _reread_hole(value: ast.AST, raw: str, brace: int, stop: int, close: int, base: int, out: dict) -> None:
    """Places of the nodes of one hole: ``raw[brace:close]`` is the hole, its expression ends at ``stop``,
    ``base`` is the offset of ``raw`` in the file."""
    code = raw[brace + 1:stop]
    # {name=} shows the expression too: the sign is not a part of it
    for candidate in (code, code.rstrip().rstrip("=")):
        # a bracket stands where the brace stood, so the offsets stay the same
        inner = _Source("(" + candidate + ")")
        try:
            fresh = ast.parse(inner.text, mode="eval").body
            same = ast.dump(fresh) == ast.dump(value.value)
        except Exception:      # noqa: BLE001
            continue
        if same:
            for old, new in zip(ast.walk(value.value), ast.walk(fresh)):
                if hasattr(new, "end_col_offset"):
                    out[old] = (base + brace + inner.start(new), base + brace + inner.end(new))
            break
    spec = getattr(value, "format_spec", None)
    if not isinstance(spec, ast.JoinedStr):
        return
    # the format may have holes of its own: {value:>{width}}
    inner_values = [part for part in spec.values if isinstance(part, ast.FormattedValue)]
    index = stop
    found = []
    while index < close - 1:
        if raw[index] == "{":
            end = _hole_end(raw, index)
            if end is None:
                return
            found.append((index, end[1], end[0]))
            index = end[0]
        else:
            index += 1
    if len(found) == len(inner_values):
        for (inner_brace, inner_stop, inner_close), inner_value in zip(found, inner_values):
            _reread_hole(inner_value, raw, inner_brace, inner_stop, inner_close, base, out)


def _hole_positions(owner: ast.JoinedStr, source: _Source) -> dict:
    """node -> (start, end) for everything written in the holes of an f-string, found by reading the
    holes once more. Parsers before Python 3.12 misplace these nodes when the text spans several lines."""
    out: dict = {}
    begin = source.start(owner)
    raw = source.text[begin:source.end(owner)]
    holes = [part for _prefix, _quote, parts in _pieces(raw) or [] for part in parts if part[0] == "hole"]
    values = [part for part in owner.values if isinstance(part, ast.FormattedValue)]
    if len(holes) == len(values):
        for (_kind, segment, brace, stop), value in zip(holes, values):
            _reread_hole(value, raw, brace, stop, brace + len(segment), begin, out)
    return out


def _text_value(node: ast.AST, raw: str) -> tuple:
    """(value, number of pieces) of a text literal."""
    if isinstance(node, ast.Constant):
        if _SIMPLE_STRING.fullmatch(raw):
            return node.value, 1
        pieces = _pieces(raw)
        return node.value, len(pieces) if pieces else 1
    pieces = _pieces(raw)
    if pieces:
        try:
            holes = sum(1 for _prefix, _quote, parts in pieces for part in parts if part[0] == "hole")
            if holes == _hole_count(node):
                return _template(pieces), len(pieces)
        except Exception:      # noqa: BLE001 - an escape the decoder does not know: the tree is used instead
            pass
    try:
        return _template_from_tree(node), len(pieces) if pieces else 1
    except Exception:      # noqa: BLE001
        return "", 1


def _quote(value: str, quote: str = '"') -> str:
    """The value written as a Python text in the given quotes."""
    out = []
    for char in value:
        if char == "\\" or char == quote:
            out.append("\\" + char)
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif ord(char) < 32 or ord(char) == 127:
            out.append("\\x%02x" % ord(char))
        elif char in "\x85\u2028\u2029" or 0xD800 <= ord(char) <= 0xDFFF:
            # other programs take these for line ends, or cannot store them at all
            out.append("\\u%04x" % ord(char))
        else:
            out.append(char)
    return quote + "".join(out) + quote


# ------------------------------------------------------------------------------------------ literals

def _is_number(node: ast.AST) -> bool:
    return (isinstance(node, ast.Constant) and isinstance(node.value, (int, float, complex))
            and not isinstance(node.value, bool))


def _is_text(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _callee(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _dotted(node: ast.AST) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    if node.id not in ("self", "cls") or not parts:
        parts.append(node.id)
    return ".".join(reversed(parts))


def _source_of(node: ast.AST, source: _Source) -> str:
    text = source.text[source.start(node):source.end(node)]
    return " ".join(text.split())[:_NAME_WIDTH]


def _first_line(node: ast.AST, source: _Source) -> str:
    """The first source line of the node, shortened."""
    start = source.start(node)
    return source.text[start:min(source.end(node), source.line_end(start))].strip()[:_GROUP_WIDTH].rstrip()


def _target_name(target: ast.AST, source: _Source) -> str:
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return _dotted(target) or _source_of(target, source)
    if isinstance(target, ast.Subscript):
        return _source_of(target, source)
    return ""


def _statement_target(node: ast.AST):
    if isinstance(node, ast.Assign):
        return node.targets[0] if len(node.targets) == 1 else None
    return node.target


def _key_text(key, source: _Source) -> str:
    if key is None:
        return ""
    if _is_text(key):
        return key.value
    return _source_of(key, source)


def _split_legend(comment: str):
    """Parts of a comment split on the commas outside brackets; None when the brackets do not pair."""
    parts = []
    depth = 0
    current = []
    for char in comment:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth < 0:
                return None
        if char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    parts.append("".join(current).strip())
    return parts if depth == 0 else None


def _legend(node: ast.AST, comments: _Comments) -> dict:
    """tuple node -> names of its elements, taken from the comment right above ``NAME = [(...), (...)]``."""
    value = node.value
    if not isinstance(value, (ast.List, ast.Tuple)) or not value.elts:
        return {}
    size = len(value.elts[0].elts) if isinstance(value.elts[0], ast.Tuple) else 0
    if size < 2 or any(not isinstance(item, ast.Tuple) or len(item.elts) != size for item in value.elts):
        return {}
    block = comments.above(node.lineno)
    if not block:
        return {}
    # the last line alone first: a sentence above the legend must not become a part of it
    for candidate in (block[-1], " ".join(block)):
        parts = _split_legend(candidate)
        if (parts and len(parts) == size and all(parts) and not candidate.endswith((".", ":"))
                and all(len(part) <= _NAME_WIDTH for part in parts)):
            return {item: parts for item in value.elts}
    return {}


class _Calls:
    """Parameters of the callee of a call, only when the name certainly leads into the project."""

    def __init__(self, signatures: dict, parents: dict):
        self.signatures = signatures
        self.parents = parents
        self.cache: dict = {}
        self.bound: dict = {}          # bare name -> "project" | "stdlib"
        self.methods: dict = {}        # class node -> names of the methods its body defines

    def bind(self, node: ast.AST) -> None:
        """Remember what a definition or an import statement of the file names."""
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                self.bound[alias.asname or top] = "stdlib" if top in _STDLIB else "project"
        elif isinstance(node, ast.ImportFrom):
            top = (node.module or "").split(".")[0]
            origin = "stdlib" if not node.level and top in _STDLIB else "project"
            for alias in node.names:
                self.bound[alias.asname or alias.name] = origin
        else:
            owner = self.parents.get(node)
            while owner is not None and not isinstance(owner, _SCOPES):
                owner = self.parents.get(owner)
            if isinstance(owner, ast.ClassDef) and not isinstance(node, ast.ClassDef):
                # a method is reached through its object, not by its bare name
                self.methods.setdefault(owner, set()).add(node.name)
            else:
                self.bound[node.name] = "project"

    def params(self, call: ast.Call):
        if not self.signatures:
            return None
        if call not in self.cache:
            self.cache[call] = self._resolve(call)
        return self.cache[call]

    def _own_method(self, call: ast.Call, name: str, owner: str) -> bool:
        """True when the class the call stands in defines a method of this name, or names the class that
        defines it (``owner``) as its base."""
        node = self.parents.get(call)
        while node is not None and not isinstance(node, ast.ClassDef):
            node = self.parents.get(node)
        if node is None:
            return False
        if name in self.methods.get(node, ()):
            return True
        return bool(owner) and owner in [_base_name(base) for base in node.bases]

    def _reached(self, call: ast.Call, func: ast.Attribute, params: list) -> bool:
        """Does ``object.name(...)`` certainly lead to the one definition of the name in the project?
        A library object may have a method of the same name with other parameters."""
        origin = params[0].get("origin", "method") if params else "method"
        receiver = func.value
        if isinstance(receiver, ast.Name):
            if receiver.id in ("self", "cls"):
                if self._own_method(call, func.attr, params[0].get("owner", "") if params else ""):
                    return True
            else:
                bound = self.bound.get(receiver.id)
                if bound == "stdlib":
                    return False
                if origin in ("function", "class"):
                    # module.function(...) and module.Class(...): the module must be imported by this file
                    return bound == "project"
        # the object is not known: only a method that cannot be a version of a library method counts
        return origin == "method" and func.attr not in _COMMON_METHODS

    def _resolve(self, call: ast.Call):
        func = call.func
        if isinstance(func, ast.Name):
            # a bare name counts only when this file defines or imports it (a local variable or a
            # built-in of the same name is something else)
            if self.bound.get(func.id) != "project":
                return None
            params = self.signatures.get(func.id)
        elif isinstance(func, ast.Attribute):
            params = self.signatures.get(func.attr)
            if not isinstance(params, list) or not self._reached(call, func, params):
                return None
        else:
            return None
        if not isinstance(params, list):
            return None
        kinds = [item.get("kind", "pos") for item in params]
        starred = any(isinstance(arg, ast.Starred) for arg in call.args)
        if not starred and len(call.args) > kinds.count("pos") and "star" not in kinds:
            return None
        names = {item.get("name") for item, kind in zip(params, kinds) if kind in ("pos", "kw")}
        if "starstar" not in kinds and any(key.arg is not None and key.arg not in names for key in call.keywords):
            return None
        return params

    def positional(self, call: ast.Call, index: int) -> tuple:
        params = self.params(call)
        if not params or any(isinstance(arg, ast.Starred) for arg in call.args[:index + 1]):
            return "", ""
        if index < len(params) and params[index].get("kind", "pos") == "pos":
            return str(params[index].get("name", "")), str(params[index].get("comment", ""))
        return "", ""

    def named(self, call: ast.AST, name: str) -> str:
        if not isinstance(call, ast.Call):
            return ""
        for item in self.params(call) or []:
            if item.get("name") == name and item.get("kind", "pos") in ("pos", "kw"):
                return str(item.get("comment", ""))
        return ""


def _index_of(items: list, node: ast.AST) -> int:
    for index, item in enumerate(items):
        if item is node:
            return index
    return -1


def _compared(parent: ast.Compare, node: ast.AST, kinds: tuple) -> bool:
    """True when one of the operators next to the operand is of the given kinds."""
    operands = [parent.left] + list(parent.comparators)
    index = _index_of(operands, node)
    if index < 0:
        return False
    near = parent.ops[max(index - 1, 0):index + 1] if index else parent.ops[:1]
    return any(isinstance(op, kinds) for op in near)


def _classify(node: ast.AST, kind: str, parents: dict, slots: dict, legends: dict, calls: _Calls,
              source: _Source) -> tuple:
    """(role, name, comment of the callee's field). ``slots`` says where in its parent a node stands:
    (field, index); looking a node up in a long list for every literal would take too long."""
    parent = parents.get(node)
    grand = parents.get(parent) if parent is not None else None
    field, index = slots.get(node, ("", -1))
    if isinstance(parent, ast.Expr):
        return ("doc" if kind == "text" and isinstance(node, ast.Constant) else ""), "", ""
    if isinstance(parent, ast.Dict):
        if field == "keys":
            return "key", "", ""
        return "item", (_key_text(parent.keys[index], source) if field == "values" else ""), ""
    if isinstance(parent, ast.Subscript):
        return ("key" if parent.slice is node else ""), "", ""
    if isinstance(parent, ast.Compare):
        return ("lookup" if _compared(parent, node, _EQUALITY) else ""), "", ""
    if isinstance(parent, (ast.List, ast.Tuple, ast.Set)):
        if isinstance(grand, ast.Compare) and grand.left is not parent and _compared(grand, parent, _MEMBERSHIP):
            return "lookup", "", ""
        if isinstance(grand, ast.Subscript) and grand.slice is parent:
            return "key", "", ""
        if (isinstance(grand, ast.Call) and isinstance(grand.func, ast.Attribute) and grand.args
                and grand.args[0] is parent and grand.func.attr in ("startswith", "endswith")):
            return "lookup", "", ""
        names = legends.get(parent)
        return "item", (names[index] if names and field == "elts" else ""), ""
    if isinstance(parent, ast.Call):
        if field != "args":
            return "", "", ""
        func = parent.func
        if index == 0 and isinstance(func, ast.Attribute) and func.attr in _LOOKUP_METHODS:
            return "lookup", "", ""
        if index == 1 and isinstance(func, ast.Name) and func.id in _LOOKUP_FUNCTIONS:
            return "lookup", "", ""
        name, comment = calls.positional(parent, index)
        return "arg", name, comment
    if isinstance(parent, ast.keyword):
        if parent.arg is None or not isinstance(grand, ast.Call):
            return "", "", ""
        return "named", parent.arg, calls.named(grand, parent.arg)
    if isinstance(parent, (ast.Assign, ast.AnnAssign)) and parent.value is node:
        target = _statement_target(parent)
        role = "default" if isinstance(grand, ast.ClassDef) else "value"
        return role, (_target_name(target, source) if target is not None else ""), ""
    if isinstance(parent, (ast.AugAssign, ast.NamedExpr)) and parent.value is node:
        return "value", _target_name(parent.target, source), ""
    if isinstance(parent, ast.arguments):
        positional = parent.posonlyargs + parent.args
        pairs = list(zip(positional[len(positional) - len(parent.defaults):], parent.defaults))
        pairs += list(zip(parent.kwonlyargs, parent.kw_defaults))
        for arg, default in pairs:
            if default is node:
                return "default", arg.arg, ""
        return "", "", ""
    if isinstance(parent, ast.Return):
        return "result", "", ""
    # the match statement is newer than the oldest supported Python, so its nodes are told by name
    if type(parent).__name__ == "MatchValue":
        return "lookup", "", ""
    if type(parent).__name__ == "MatchMapping":
        return "key", "", ""
    return "", "", ""


def _group(node: ast.AST, parents: dict, source: _Source) -> str:
    """Heading of the record or collection the literal belongs to (the innermost call wins)."""
    child = node
    collection = False
    parent = parents.get(child)
    while parent is not None:
        if isinstance(parent, _DISPLAYS):
            collection = True
        elif isinstance(parent, ast.Call):
            if parent.func is child:
                return ""
            return _first_line(parent, source)
        elif isinstance(parent, (ast.Assign, ast.AnnAssign)):
            target = _statement_target(parent)
            if collection and parent.value is child and isinstance(target, (ast.Name, ast.Attribute)):
                return _target_name(target, source)
            return ""
        elif not isinstance(parent, (ast.Starred, ast.keyword)):
            return ""
        child = parent
        parent = parents.get(child)
    return ""


def _hole_values(node: ast.JoinedStr) -> list:
    """The expressions written in the holes of an f-string (the format part is not a text of its own)."""
    out = []
    for part in node.values:
        value = getattr(part, "value", None)
        if isinstance(part, ast.Constant) or not isinstance(value, ast.AST):
            continue
        out.append((value, part))
        spec = getattr(part, "format_spec", None)
        if isinstance(spec, ast.JoinedStr):
            out.extend(_hole_values(spec))
    return out


def _literals(text: str, signatures: dict) -> list:
    source = _Source(text)
    tree = _parse(source)
    comments = _Comments(source)
    parents: dict = {}
    slots: dict = {}
    legends: dict = {}
    calls = _Calls(signatures, parents)
    found = []
    # (node, the outermost f-string whose hole the node is written in)
    todo = [(tree, None)]
    # an explicit stack: a long chain of + or of calls must not hit the recursion limit
    while todo:
        node, owner = todo.pop()
        if isinstance(node, ast.Constant):
            value = node.value
            if isinstance(value, str):
                found.append((node, "text", owner))
            elif isinstance(value, bool):
                found.append((node, "flag", owner))
            elif isinstance(value, (int, float, complex)):
                found.append((node, "number", owner))
            continue
        if isinstance(node, ast.JoinedStr) or type(node).__name__ == "TemplateStr":
            if isinstance(node, ast.JoinedStr):
                found.append((node, "text", owner))
            for value, hole in _hole_values(node):
                parents[value] = hole
                parents[hole] = node
                todo.append((value, owner or node))
            continue
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and _is_number(node.operand):
            found.append((node, "number", owner))
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            if node.value is not None:
                legends.update(_legend(node, comments))
        elif signatures and isinstance(node, _BINDING):
            calls.bind(node)
        for field in node._fields:
            # a text in a type annotation is a name of a type, not a value of the program
            if field in _SKIPPED_FIELDS:
                continue
            child = getattr(node, field, None)
            if isinstance(child, list):
                for index, item in enumerate(child):
                    if isinstance(item, ast.AST):
                        parents[item] = node
                        slots[item] = (field, index)
                        todo.append((item, owner))
            elif isinstance(child, ast.AST):
                parents[child] = node
                todo.append((child, owner))

    out = []
    reread = set()
    for node, kind, owner in found:
        start, end = source.start(node), source.end(node)
        raw = text[start:end]
        if owner is not None and ((_OLD_PARSER and owner.lineno != owner.end_lineno) or not _written_as(raw, node)):
            # parsers before Python 3.12 misplace what stands in the holes of an f-string that spans
            # lines (the wrong place may even hold an equal text): the holes are read once more, and
            # what still cannot be placed is left out
            if owner not in reread:
                reread.add(owner)
                source.moved.update(_hole_positions(owner, source))
            if node not in source.moved:
                continue
            start, end = source.moved[node]
            raw = text[start:end]
            if not _written_as(raw, node):
                continue
        if not raw:
            continue
        line, col = source.position(start)
        end_line, end_col = source.position(end)
        pieces = 1
        template = False
        if kind == "text":
            if raw[-1] not in "\"'" or raw.lstrip("rRbBuUfF")[:1] not in ("\"", "'"):
                continue
            value, pieces = _text_value(node, raw)
            template = _hole_count(node) > 0 if isinstance(node, ast.JoinedStr) else bool(_PLACEHOLDER.search(value))
        elif kind == "flag":
            if raw not in ("True", "False"):
                continue
            value = raw
        else:
            if not (raw[0].isdigit() or raw[0] in ".-"):
                continue
            value = raw
        role, name, field_comment = _classify(node, kind, parents, slots, legends, calls, source)
        item = {"line": line, "col": col, "end_line": end_line, "end_col": end_col, "kind": kind, "value": value,
                "raw": raw, "pieces": pieces, "template": template, "doc": role == "doc", "role": role,
                "name": name, "group": _group(node, parents, source),
                "comment": comments.trailing(end_line) or field_comment}
        if owner is not None:
            item["nested"] = True
        out.append(item)
    out.sort(key=lambda item: (item["line"], item["col"], -item["end_line"], -item["end_col"]))
    return out


def literals(text: str, signatures: dict | None = None) -> list[dict]:
    """Every text, number and True/False written in the code, in source order; [] when the text does not
    parse. ``signatures`` (see ``signatures``) names the positional arguments of calls into the project.

    Each item: line (from 1), col (from 0, in characters), end_line, end_col (exclusive), kind ("text",
    "number", "flag"), value, raw (the exact source between the positions), pieces (adjacent strings that
    make the text), template (holes or placeholders), doc, role ("key", "lookup", "default", "value",
    "named", "item", "arg", "result", "doc" or ""), name, group, comment. A literal written inside a hole
    of an f-string also has ``"nested": True``. A text that stands alone as a statement counts as doc."""
    for known in (signatures, None):
        try:
            return _literals(text, known if isinstance(known, dict) else {})
        except Exception:      # noqa: BLE001 - the content of a file must never break the page
            if not known:
                break
    return []


# ---------------------------------------------------------------------------------------- signatures

def _decorator_name(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _base_name(node: ast.AST) -> str:
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else "?"


def _keyword_value(call: ast.Call, name: str):
    for item in call.keywords:
        if item.arg == name:
            return item.value
    return None


def _function_params(node: ast.AST, in_class: bool, comments: _Comments) -> list:
    args = node.args
    positional = list(args.posonlyargs) + list(args.args)
    first_default = len(positional) - len(args.defaults)
    entries = [(arg, "pos", index >= first_default) for index, arg in enumerate(positional)]
    static = any(_decorator_name(item) == "staticmethod" for item in node.decorator_list)
    if in_class and not static and entries:
        entries.pop(0)
    if args.vararg:
        entries.append((args.vararg, "star", False))
    entries += [(arg, "kw", default is not None) for arg, default in zip(args.kwonlyargs, args.kw_defaults)]
    if args.kwarg:
        entries.append((args.kwarg, "starstar", False))
    per_line: dict = {}
    for arg, _kind, _default in entries:
        per_line[arg.lineno] = per_line.get(arg.lineno, 0) + 1
    out = []
    for arg, kind, default in entries:
        # a comment names one parameter only when the parameter has a line of its own below the header
        own = arg.lineno != node.lineno and per_line[arg.lineno] == 1
        out.append({"name": arg.arg, "comment": comments.trailing(arg.end_lineno) if own else "",
                    "has_default": default, "kind": kind})
    return out


def _class_fields(node: ast.ClassDef, comments: _Comments, keyword_only: bool) -> list:
    out = []
    for item in node.body:
        if not isinstance(item, ast.AnnAssign) or not isinstance(item.target, ast.Name):
            continue
        annotation = ast.dump(item.annotation)
        if "ClassVar" in annotation:
            continue
        if "KW_ONLY" in annotation:
            keyword_only = True
            continue
        default = item.value is not None
        kind = "kw" if keyword_only else "pos"
        if isinstance(item.value, ast.Call) and _callee(item.value) == "field":
            init = _keyword_value(item.value, "init")
            if isinstance(init, ast.Constant) and init.value is False:
                continue
            default = any(_keyword_value(item.value, name) is not None for name in ("default", "default_factory"))
            only = _keyword_value(item.value, "kw_only")
            if isinstance(only, ast.Constant) and only.value is True:
                kind = "kw"
        out.append({"name": item.target.id, "comment": comments.trailing(item.end_lineno),
                    "has_default": default, "kind": kind})
    return out


def _class_record(node: ast.ClassDef, comments: _Comments) -> dict:
    bases = [_base_name(base) for base in node.bases]
    decorator = next((item for item in node.decorator_list if _decorator_name(item) == "dataclass"), None)
    record = {"name": node.name, "kind": "plain", "bases": bases}
    if decorator is not None:
        only = _keyword_value(decorator, "kw_only") if isinstance(decorator, ast.Call) else None
        keyword_only = isinstance(only, ast.Constant) and only.value is True
        record.update(kind="dataclass", params=_class_fields(node, comments, keyword_only))
        return record
    if "NamedTuple" in bases:
        record["params"] = _class_fields(node, comments, False)
        return record
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "__init__":
            record["params"] = _function_params(item, True, comments)
            return record
    # without a constructor of its own the parameters come from a base class: unknown unless there is none
    record["params"] = [] if all(base in _NO_FIELDS for base in bases) else None
    return record


def _resolve_class(name: str, records: dict, counts: dict, seen: tuple = ()):
    record = records.get(name)
    if record is None or counts.get(name) != 1 or name in seen:
        return None
    if record["kind"] != "dataclass":
        return record["params"]
    inherited: list = []
    for base in record["bases"]:
        if base in _NO_FIELDS:
            continue
        parent = records.get(base)
        if parent is None or counts.get(base) != 1:
            return None
        if parent["kind"] != "dataclass":
            continue
        if inherited:
            return None        # fields of two dataclass bases: the order is not obvious, so nothing is said
        fields = _resolve_class(base, records, counts, seen + (name,))
        if fields is None:
            return None
        inherited = fields
    names = {item["name"] for item in record["params"]}
    merged = [next(own for own in record["params"] if own["name"] == item["name"]) if item["name"] in names
              else item for item in inherited]
    return merged + [item for item in record["params"] if item["name"] not in {old["name"] for old in inherited}]


def _outside_base(record: dict, records: dict, counts: dict, seen: tuple = ()) -> bool:
    """True when the class inherits from a class that is not defined in the project."""
    for base in record["bases"]:
        if base in _OWN_BASES:
            continue
        parent = records.get(base)
        if parent is None or counts.get(base) != 1 or base in seen:
            return True
        if _outside_base(parent, records, counts, seen + (base,)):
            return True
    return False


def signatures(texts: dict[str, str]) -> dict[str, list[dict]]:
    """Callee name -> ordered parameters for the whole project ({path: source}).

    Each parameter: {"name", "comment", "has_default", "kind", "origin", "owner"}. kind is "pos" (may be
    given by position), "kw" (only by name), "star" (*args) or "starstar" (**kwargs). origin says what the
    callee is: "function", "class", "method", or "override" for a method of a class that inherits from
    outside the project (such a method may be a version of a library method, so its name alone does not
    tell which one a call means). owner is the class of a method ("" otherwise, and when two classes have
    that name). Functions and methods are listed without self/cls; a dataclass or NamedTuple by its fields
    with their trailing comments, another class by the parameters of __init__. A name defined more than
    once in the project is left out."""
    counts: dict = {}
    functions: dict = {}
    owners: dict = {}
    classes: dict = {}
    if not isinstance(texts, dict):
        return {}
    for path in sorted(texts, key=str):
        try:
            source = _Source(texts[path])
            tree = _parse(source)
            comments = _Comments(source)
        except Exception:      # noqa: BLE001 - a file that does not parse defines nothing that can be read
            continue
        todo = [(tree, None)]
        while todo:
            node, owner = todo.pop()
            # a definition under an "if" or "try" of a class body still belongs to the class
            inside = owner
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inside = None
                if not (node.name.startswith("__") and node.name.endswith("__")):
                    counts[node.name] = counts.get(node.name, 0) + 1
                    functions[node.name] = _function_params(node, owner is not None, comments)
                    owners[node.name] = owner
            elif isinstance(node, ast.ClassDef):
                counts[node.name] = counts.get(node.name, 0) + 1
                inside = classes[node.name] = _class_record(node, comments)
            for child in ast.iter_child_nodes(node):
                if not isinstance(child, ast.expr):
                    todo.append((child, inside))
    out = {}
    for name in sorted(counts):
        if counts[name] != 1:
            continue
        owner = ""
        if name in functions:
            params = functions[name]
            origin = "function"
            record = owners[name]
            if record is not None:
                origin = "override" if _outside_base(record, classes, counts) else "method"
                owner = record["name"] if counts.get(record["name"]) == 1 else ""
        else:
            params = _resolve_class(name, classes, counts)
            origin = "class"
        if params is not None:
            out[name] = [dict(item, origin=origin, owner=owner) for item in params]
    return out


# ---------------------------------------------------------------------------------------- text index

def is_test_path(path: str) -> bool:
    """True for a file of tests: under a folder named tests (or test), or named test_*.py, *_test.py, conftest.py."""
    if not isinstance(path, str):
        return False
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    return (any(part in ("tests", "test") for part in parts[:-1]) or name.startswith("test_")
            or name.endswith("_test.py") or name == "conftest.py")


def looks_internal(value: str) -> bool:
    """A hint only: the text looks like a name the code uses for itself (``import_ratio``), not like words."""
    if not isinstance(value, str) or not _INTERNAL.fullmatch(value):
        return False
    return bool(re.search(r"[a-z]_", value)) or ("_" in value and value == value.lower())


class TextIndex:
    """Where the same text is written in the project (docstrings are left out)."""

    def __init__(self, literals_by_path: dict[str, list[dict]]):
        self._places: dict = {}
        if not isinstance(literals_by_path, dict):
            literals_by_path = {}
        for path in sorted(literals_by_path, key=str):
            test = is_test_path(path)
            for item in literals_by_path[path] or []:
                if not isinstance(item, dict) or item.get("kind") != "text" or item.get("doc"):
                    continue
                self._places.setdefault(item.get("value"), []).append({
                    "path": path, "line": item.get("line"), "col": item.get("col"), "role": item.get("role", ""),
                    "name": item.get("name", ""), "group": item.get("group", ""), "test": test})

    def places(self, value: str) -> list[dict]:
        """Every place where exactly this text is written, by path and position."""
        return [dict(place) for place in self._places.get(value, [])]

    def count(self, value: str) -> int:
        return len(self._places.get(value, []))

    @staticmethod
    def looks_internal(value: str) -> bool:
        return looks_internal(value)


# ---------------------------------------------------------------------------------------- containers

def _plain(node, source: _Source):
    """(kind, value, source) of a text or number literal, None for anything else."""
    if node is None:
        return None
    if _is_text(node):
        return "text", node.value, source.text[source.start(node):source.end(node)]
    if _is_number(node) or (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
                            and _is_number(node.operand)):
        raw = source.text[source.start(node):source.end(node)]
        return "number", raw, raw
    return None


def _kind_of(found: list) -> str:
    kinds = {item[0] if item else None for item in found}
    return kinds.pop() if len(kinds) == 1 and None not in kinds else "mixed"


def _collections(source: _Source, tree: ast.AST, minimum: int) -> list:
    """Collections assigned to a name at module or class level, with their nodes."""
    out = []
    todo = [(tree, "")]
    while todo:
        owner, scope = todo.pop()
        inner = []
        for statement in getattr(owner, "body", []):
            if isinstance(statement, ast.ClassDef):
                inner.append((statement, (scope + "." if scope else "") + statement.name))
                continue
            if not isinstance(statement, (ast.Assign, ast.AnnAssign)) or statement.value is None:
                continue
            target = _statement_target(statement)
            node = statement.value
            if not isinstance(target, ast.Name) or not isinstance(node, _DISPLAYS):
                continue
            if isinstance(node, ast.Dict):
                pairs = list(zip(node.keys, node.values))
            else:
                pairs = [(None, item) for item in node.elts]
            if len(pairs) < minimum:
                continue
            elements = []
            for key, value in pairs:
                first = key if key is not None else value
                elements.append({"start": source.start(first), "end": source.end(value), "line": first.lineno,
                                 "key": _plain(key, source), "value": _plain(value, source)})
            dictionary = isinstance(node, ast.Dict)
            plain = all(item["value"] and (item["key"] or not dictionary) for item in elements)
            out.append({"name": target.id, "scope": scope, "line": statement.lineno, "end_line": node.end_lineno,
                        "shape": _SHAPES[type(node)], "node": node, "elements": elements, "plain": plain,
                        "start": source.start(node), "end": source.end(node)})
        todo.extend(reversed(inner))
    out.sort(key=lambda item: item["start"])
    return out


def _public(record: dict, source: _Source) -> dict:
    elements = record["elements"]
    kinds = {"value": _kind_of([item["value"] for item in elements])}
    if record["shape"] == "dict":
        kinds = {"key": _kind_of([item["key"] for item in elements]), "value": kinds["value"]}
    items = []
    for item in elements:
        line, col = source.position(item["start"])
        end_line, end_col = source.position(item["end"])
        items.append({"line": line, "key": item["key"][1] if item["key"] else None,
                      "value": item["value"][1] if item["value"] else None,
                      "col": col, "end_line": end_line, "end_col": end_col})
    editable = record["plain"]
    if editable and record["shape"] == "tuple":
        # a tuple may be written without brackets (X = "a", "b"): there the editor does not add items
        try:
            _structure(source, record, "")
        except ValueError:
            editable = False
    return {"name": record["name"], "scope": record["scope"], "line": record["line"],
            "end_line": record["end_line"], "shape": record["shape"], "count": len(elements),
            "plain": record["plain"], "editable": editable, "kinds": kinds, "items": items}


def containers(text: str) -> list[dict]:
    """Collections (dict, list, tuple, set written out with at least 2 elements) assigned to a name at
    module or class level; ``scope`` is the class ("" at module level), ``editable`` says whether
    ``add_item`` and ``remove_item`` take the collection. [] when the text does not parse."""
    try:
        source = _Source(text)
        return [_public(record, source) for record in _collections(source, _parse(source), 2)]
    except Exception:      # noqa: BLE001 - the content of a file must never break the page
        return []


# ------------------------------------------------------------------------------- editing a container

_ADD_FAILED = "Položku se nepodařilo zapsat."
_REMOVE_FAILED = "Položku se nepodařilo odebrat."
_REMOVE_COMMENT = "U položky stojí poznámka (text za znakem #); takovou položku aplikace neodebírá."


def _open(text: str, line: int) -> tuple:
    try:
        source = _Source(text)
        tree = _parse(source)
        records = _collections(source, tree, 1)
    except Exception:      # noqa: BLE001
        raise ValueError("Soubor má chybu v zápisu; položky v něm aplikace nemění.") from None
    record = next((item for item in records if item["line"] == line), None)
    if record is None:
        raise ValueError("Na řádku %s nezačíná seznam ani slovník." % line)
    if not record["plain"]:
        raise ValueError("V „%s“ jsou i jiné zápisy než texty a čísla; položky v něm aplikace nemění."
                         % record["name"])
    return source, tree, record


def _structure(source: _Source, record: dict, failed: str) -> dict:
    """Where the brackets, the commas and the comments of the collection are; the true start and end of
    every element (with brackets written around it)."""
    start = record["start"]
    inner = _Source(source.text[start:record["end"]])
    tokens = []
    skipped = (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER)
    for kind, string, begin, end in inner.tokens():
        if kind not in skipped:
            tokens.append((kind, string, start + inner.offset(*begin), start + inner.offset(*end)))
    unbracketed = "„%s“ není zapsané v závorkách; položky v něm aplikace nemění." % record["name"]
    if not tokens or tokens[0][1] not in ("(", "[", "{") or tokens[0][2] != start:
        raise ValueError(unbracketed)
    depth = 0
    commas = []
    comments = []
    pieces = []            # per stretch between two commas: [start of its first token, end of its last one]
    current = None
    close = None
    for index, (kind, string, begin, end) in enumerate(tokens):
        if kind == tokenize.COMMENT:
            comments.append((begin, end))
            continue
        opening = kind == tokenize.OP and string in ("(", "[", "{")
        closing = kind == tokenize.OP and string in (")", "]", "}")
        if opening:
            depth += 1
            if depth == 1:
                continue
        elif closing:
            depth -= 1
            if depth == 0:
                if index != len(tokens) - 1 or end != record["end"]:
                    # the first bracket belongs to an element, not to the collection: x = (1), (2)
                    raise ValueError(unbracketed)
                close = begin
                break
        elif kind == tokenize.OP and string == "," and depth == 1:
            commas.append((begin, end))
            pieces.append(current)
            current = None
            continue
        if current is None:
            current = [begin, end]
        else:
            current[1] = end
    if current is not None:
        pieces.append(current)
    elements = record["elements"]
    if close is None or len(commas) not in (len(elements) - 1, len(elements)) or len(pieces) != len(elements):
        raise ValueError(failed)
    spans = []
    for piece, element in zip(pieces, elements):
        if piece is None or piece[0] > element["start"] or piece[1] < element["end"]:
            raise ValueError(failed)
        spans.append((piece[0], piece[1]))
    return {"open": start, "close": close, "commas": commas, "comments": comments, "spans": spans,
            "trailing": len(commas) == len(elements)}


def _number_text(value: str):
    """A number as Python writes it (decimal comma becomes a point), None when the text is not a number."""
    text = value.strip().replace("\u2212", "-")
    if _THOUSANDS.fullmatch(text):
        text = text.replace("\u00a0", "").replace(" ", "")
    if re.fullmatch(r"[-+]?\d+,\d+", text):
        text = text.replace(",", ".")
    if text.startswith("+"):
        text = text[1:]
    match = _NUMBER.fullmatch(text)
    if not match or not (match.group(2) or (match.group(3) and len(match.group(3)) > 1)):
        return None
    sign, whole, fraction, exponent = match.groups()
    # Python refuses whole numbers written with zeros in front
    whole = (whole or "").lstrip("0") or "0"
    return sign + whole + (fraction or "") + (exponent or "")


def _same_number(left: str, right: str) -> bool:
    try:
        return ast.literal_eval(left) == ast.literal_eval(right)
    except Exception:      # noqa: BLE001
        return left == right


def _quote_style(found: list) -> str:
    """The quote most of the existing texts are written in (double when there is no majority)."""
    single = double = 0
    for item in found:
        if item and item[0] == "text":
            mark = item[2].lstrip("rRbBuUfF")[:1]
            single += mark == "'"
            double += mark == '"'
    return "'" if single > double else '"'


def _write(typed: str, kind: str, quote: str, label: str, name: str) -> tuple:
    """(kind, source) of a typed value for a collection whose values are of the given kind."""
    number = _number_text(typed)
    if kind == "number" and number is None:
        raise ValueError("%s v „%s“ jsou čísla; „%s“ není číslo." % (label, name, typed.strip()))
    if number is not None and kind in ("number", "mixed"):
        return "number", number
    return "text", _quote(typed.strip(), quote)


def _indent_for(source: _Source, record: dict, offset: int) -> str:
    """Indentation of a new element line: as the line of the previous element, or under the first
    element when the previous one stands on the line that opens the collection."""
    number = source.position(offset)[0]
    line = source.line(number)
    lead = line[:len(line) - len(line.lstrip(" \t"))]
    if number != source.position(record["start"])[0]:
        return lead
    first = source.position(record["elements"][0]["start"])[1]
    return lead + " " * (first - len(lead))


def _apply(text: str, edits: list) -> str:
    """Replace (start, end, replacement) parts; the parts must not overlap."""
    edits = sorted(edits)
    for (_start, end, _new), (start, _end, _next) in zip(edits, edits[1:]):
        if start < end:
            raise ValueError("overlap")
    for start, end, new in reversed(edits):
        text = text[:start] + new + text[end:]
    return text


def _same_tree(expected: ast.AST, text: str) -> bool:
    return ast.dump(expected) == ast.dump(_parse(_Source(text)))


def add_item(text: str, line: int, value: str, key: str | None = None) -> str:
    """The source with one item added at the end of the collection of plain texts or numbers that starts
    on ``line`` (see ``containers``). The notation (quotes, escaping, comma, line layout) follows the
    collection. Raises ValueError with a Czech sentence when the item cannot be written."""
    source, tree, record = _open(text, line)
    name, shape, elements = record["name"], record["shape"], record["elements"]
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Hodnota je prázdná.")
    values = [item["value"] for item in elements]
    value_kind, value_source = _write(value, _kind_of(values), _quote_style(values), "Hodnoty", name)
    if shape == "dict":
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Klíč je prázdný.")
        keys = [item["key"] for item in elements]
        key_kind, key_source = _write(key, _kind_of(keys), _quote_style(keys), "Klíče", name)
        for old in keys:
            if old[0] == key_kind and (old[1] == key.strip() if key_kind == "text"
                                       else _same_number(old[1], key_source)):
                raise ValueError("Klíč „%s“ ve slovníku už je." % key.strip())
        item_source = key_source + ": " + value_source
    else:
        if key is not None and str(key).strip():
            raise ValueError("Klíč se zapisuje jen do slovníku.")
        if shape == "set" and any(old[0] == value_kind and (old[1] == value.strip() if value_kind == "text"
                                                           else _same_number(old[1], value_source))
                                  for old in values):
            raise ValueError("Hodnota „%s“ v množině už je." % value.strip())
        item_source = value_source

    layout = _structure(source, record, _ADD_FAILED)
    last_end = layout["spans"][-1][1]
    close = layout["close"]
    trailing = layout["trailing"]
    anchor = layout["commas"][-1][1] if trailing else last_end
    first_line = source.position(record["start"])[0]
    close_line = source.position(close)[0]
    anchor_line = source.position(anchor)[0]
    starts = [source.position(span[0])[0] for span in layout["spans"]]
    one_per_line = first_line != close_line and len(set(starts)) == len(starts)
    inline = (" " + item_source + ",") if trailing else (", " + item_source)
    limit = max([_LINE_LIMIT] + [len(source.line(number)) for number in range(first_line, close_line + 1)])
    if not one_per_line and len(source.line(anchor_line)) + len(inline) <= limit:
        edits = [(anchor, anchor, inline)]
    else:
        newline = "\r\n" if "\r\n" in text else "\n"
        fresh = newline + _indent_for(source, record, layout["spans"][-1][0]) + item_source + ("," if trailing else "")
        if close_line == anchor_line:
            edits = [(anchor, anchor, ("" if trailing else ",") + fresh)]
        else:
            # the bracket closes on a later line: the new line goes below the last element and its comment
            below = source.line_end(anchor)
            if trailing:
                edits = [(below, below, fresh)]
            elif below == anchor:
                edits = [(anchor, anchor, "," + fresh)]
            else:
                edits = [(anchor, anchor, ","), (below, below, fresh)]
    try:
        result = _apply(text, edits)
        probe = "{" + item_source + "}" if shape == "dict" else "[" + item_source + "]"
        added = ast.parse(probe, mode="eval").body
        node = record["node"]
        if shape == "dict":
            node.keys.append(added.keys[0])
            node.values.append(added.values[0])
        else:
            node.elts.append(added.elts[0])
        # the whole file must mean what it meant before, plus exactly this item
        correct = _same_tree(tree, result)
        after = next((item for item in containers(result) if item["line"] == line), None)
        correct = correct and after is not None and after["count"] == len(elements) + 1
    except Exception:      # noqa: BLE001
        correct = False
    if not correct:
        raise ValueError(_ADD_FAILED)
    return result


def _has_comment(layout: dict, start: int, end: int) -> bool:
    return any(begin < end and start < finish for begin, finish in layout["comments"])


def remove_item(text: str, line: int, index: int) -> str:
    """The source without the item ``index`` (from 0) of the collection of plain texts or numbers that
    starts on ``line``. Raises ValueError with a Czech sentence when the item cannot be removed."""
    source, tree, record = _open(text, line)
    name, shape, elements = record["name"], record["shape"], record["elements"]
    count = len(elements)
    if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < count:
        raise ValueError("Položka, která se má odebrat, v „%s“ není (počet položek: %d)." % (name, count))
    if count == 1:
        raise ValueError("V „%s“ je jediná položka; tu aplikace neodebírá." % name)
    layout = _structure(source, record, _REMOVE_FAILED)
    spans, commas = layout["spans"], layout["commas"]
    start, end = spans[index]
    comma = commas[index] if index < len(commas) else None
    last = index == count - 1
    # a tuple of one element needs its comma: ("a",)
    keep_comma = shape == "tuple" and count == 2
    after = comma[1] if comma else end
    line_start = source.starts[source.position(start)[0] - 1]
    line_end = source.line_end(after)
    rest = source.text[after:line_end].strip()
    own_line = not source.text[line_start:start].strip() and (not rest or rest.startswith("#"))
    edits = []
    if own_line:
        number = source.position(after)[0]
        edits.append((line_start, source.starts[number] if number < source.count else len(text), ""))
        if last and comma is None and not keep_comma:
            edits.append((commas[index - 1][0], commas[index - 1][1], ""))
    elif not last:
        following = spans[index + 1][0]
        if source.position(following)[0] == source.position(after)[0] or index == 0 or not (
                source.text[line_start:start].strip()):
            cut = (start, following)
        else:
            cut = (commas[index - 1][1], comma[1])
        edits.append((cut[0], cut[1], ""))
    elif comma is not None or keep_comma:
        edits.append((commas[index - 1][1], after, ""))
    else:
        edits.append((spans[index - 1][1], end, ""))
    if keep_comma and index == 0 and len(commas) < 2:
        edits.append((spans[1][1], spans[1][1], ","))
    # a cut across a comment would take away the note of a neighbour or comment out the bracket
    if not own_line and _has_comment(layout, edits[0][0], edits[0][1]):
        raise ValueError(_REMOVE_COMMENT)
    try:
        result = _apply(text, edits)
        node = record["node"]
        if shape == "dict":
            del node.keys[index]
            del node.values[index]
        else:
            del node.elts[index]
        # the whole file must mean what it meant before, minus exactly this item
        correct = _same_tree(tree, result)
    except Exception:      # noqa: BLE001
        correct = False
    if not correct:
        raise ValueError(_REMOVE_FAILED)
    return result
