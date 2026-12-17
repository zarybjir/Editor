"""Languages with braces (Kotlin, Java, JavaScript/TypeScript, HTML scripts, C#, Go, Rust, Swift).

There is no real parser here: comments and strings are blanked out (`mask`), braces are paired and
declarations are recognised by keywords and by the text in front of a brace. The result is the same
shape of data as from `pyanalysis` – good enough for a map, not a compiler.
"""
from __future__ import annotations

import bisect
import posixpath
import re
from dataclasses import dataclass, field

from .model import (CALL, CLASS, CODE, FUNCTION, IMPORT, INHERIT, SECTION_MARK, USE, VALUE, FileInfo, ImportRec, Link, Ref, Symbol,
                    symbol_id)
from .pyanalysis import COMMON_METHODS, first_paragraph


@dataclass
class Spec:
    family: str
    func_kw: tuple = ()
    class_kw: tuple = ()
    value_kw: tuple = ()
    value_in_class: bool = False     # values are also collected directly inside classes
    clike: bool = False              # methods without a keyword: `void name(args) {`
    js: bool = False
    char_quote: bool = True          # 'x' is one character, not a string
    triple: bool = False             # """multi-line string"""
    backtick: bool = False           # `string`
    newline_ends: bool = False       # a statement usually ends with the line (no semicolons)
    brace_call: bool = False         # `name { ... }` is a call with a trailing block
    params: str = "typed"            # typed `name: Type` | all | last `Type name` | first `name Type`


SPECS = {
    "kotlin": Spec("jvm", ("fun",), ("class", "interface", "object"), ("val", "var"), True, triple=True,
                   newline_ends=True, brace_call=True),
    "java": Spec("jvm", (), ("class", "interface", "enum", "record"), (), clike=True, params="last"),
    "javascript": Spec("js", ("function",), ("class",), ("const", "let", "var"), js=True, char_quote=False,
                       backtick=True, newline_ends=True, params="all"),
    "typescript": Spec("js", ("function",), ("class", "interface", "enum", "namespace"), ("const", "let", "var"),
                       js=True, char_quote=False, backtick=True, newline_ends=True, params="all"),
    "csharp": Spec("csharp", (), ("class", "interface", "enum", "struct", "record"), (), clike=True, params="last"),
    "go": Spec("go", ("func",), (), ("const", "var"), backtick=True, newline_ends=True, params="first"),
    "rust": Spec("rust", ("fn",), ("struct", "enum", "trait", "impl", "mod"), ("const", "static"), True),
    "swift": Spec("swift", ("func",), ("class", "struct", "enum", "protocol", "extension", "actor"),
                  ("let", "var"), True, triple=True, newline_ends=True, brace_call=True),
}
SPECS["html"] = SPECS["javascript"]

KEYWORDS = set("""
abstract actual annotation as assert async await break by case catch class companion const constructor continue
crossinline data debugger default defer delete do dynamic else enum expect export extends external false final
finally for from fun func function get if implements import in infix init inline inner instanceof interface
internal is it lateinit let match mod mut native new noinline null object of open operator out override package
private protected public pub reified return sealed self set static struct super suspend switch synchronized
tailrec this throw throws trait true try type typealias typeof undefined use val var vararg void volatile when
where while with yield
""".split())

# Names built into the languages: never a link to a part of the project, but a part may carry such a name
# (`const double = ...` in JavaScript).
BUILTINS = set("""
String Int Long Boolean Double Float Unit Any Nothing List Map Set Array boolean int long
double float char byte short number string console window document Math JSON Object Promise Error
""".split())
NOT_REFERENCES = KEYWORDS | BUILTINS

CONTROL = {"if", "for", "while", "switch", "catch", "synchronized", "try", "do", "else", "return", "new", "using",
           "lock", "foreach", "fixed", "when", "with", "function", "throw", "typeof", "await", "super"}

IDENT = re.compile(r"[A-Za-z_$][\w$]*")
TOKEN = re.compile(r"[A-Za-z_$][\w$]*|[(){}\[\]]")
INTEREST = re.compile(r"//|/\*|[\"'`/]")
DQ_END = re.compile(r'(?:\\.|[^"\\\n])*"?')
SQ_END = re.compile(r"(?:\\.|[^'\\\n])*'?")
CHAR = re.compile(r"'(?:\\[^\n']{1,8}|[^\\'\n])'")
TEMPLATE = re.compile(r"`(?:\\.|[^`\\])*`?", re.S)
REGEX = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])*/[a-z]*")
SCRIPT = re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", re.S | re.I)

CONT_END = set("+-*/%=&|,([{.:?\\<")
CONT_START = (".", "?.", "?:", "&&", "||", "=", ":", "?", "->", "+", "*", "%", "|", "&", "else", "catch", "finally",
              "get()", "get() ", "set(", "private set", "protected set", "internal set", "by ", "where ", "as ",
              "{")

JS_FUNC = r"(?:async\s+)?(?:function\b[^{]*|\((?:.|\n)*\)\s*(?::[^=>{]+)?=>|[A-Za-z_$][\w$]*\s*=>)\s*$"
JS_VAR_FUNC = re.compile(r"(?:^|[\s;])(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)"
                         r"\s*(?::[^=]+)?=\s*" + JS_FUNC)
JS_MEMBER_FUNC = re.compile(r"(?:^|[\s;])([A-Za-z_$][\w$.]*)\.([A-Za-z_$][\w$]*)\s*=\s*" + JS_FUNC)
JS_METHOD = re.compile(r"^,?\s*(?:(?:static|async|get|set|public|private|protected|readonly|override|abstract)\s+)*"
                       r"\*?\s*(#?[A-Za-z_$][\w$]*)\s*(?:<[^>(]*>)?\s*\((?:.|\n)*\)\s*(?::\s*[^{]+)?$")
JS_PROP_FUNC = re.compile(r"^,?\s*([A-Za-z_$][\w$]*)\s*:\s*" + JS_FUNC)
JS_FIELD_FUNC = re.compile(r"^(?:(?:static|public|private|protected|readonly)\s+)*(#?[A-Za-z_$][\w$]*)"
                           r"\s*(?::[^=]+)?=\s*" + JS_FUNC)
JS_NAMESPACE = re.compile(r"(?:^|[\s;])(?:export\s+)?(?:(?:const|let|var)\s+([A-Za-z_$][\w$]*)|([A-Za-z_$][\w$.]*))"
                          r"\s*(?::[^=]+)?=\s*$")
CLIKE_METHOD = re.compile(
    r"^(?:@[\w.]+(?:\([^)]*\))?\s*|\[[^\]]*\]\s*)*"
    r"(?:(?:public|private|protected|static|final|abstract|synchronized|native|default|override|virtual|async"
    r"|internal|sealed|extern|unsafe|partial)\s+)*(?:<[^>]+>\s*)?(?:[\w.<>\[\],?]+(?:\s*<[^(]*>)?(?:\[\])*\s+)?"
    r"([A-Za-z_$][\w$]*)\s*\(((?:.|\n)*)\)\s*(?:throws\s+[\w.,\s]+|where\s+[^{]+|:\s*(?:base|this)\s*\([^{]*\))?$")
CLIKE_VALUE = re.compile(r"\b(?:static\s+final|final\s+static|const|static\s+readonly)\b[^=;(){}]*?"
                         r"\b([A-Za-z_]\w*)\s*=(?!=)")
JS_ARROW = re.compile(r"\s*(?::[^=]+)?=\s*(?:async\s+)?(?:\([^()]*\)|[A-Za-z_$][\w$]*)\s*=>")
JS_IMPORT = re.compile(r"""import\s+(?:([A-Za-z_$][\w$]*)\s*,?\s*)?(?:\*\s*as\s+([A-Za-z_$][\w$]*)\s*)?"""
                       r"""(?:\{([^}]*)\}\s*)?from\s*['"]([^'"]+)['"]""")
JS_SIDE_IMPORT = re.compile(r"""import\s*['"]([^'"]+)['"]""")
JS_REQUIRE = re.compile(r"""(?:const|let|var)\s+(?:([A-Za-z_$][\w$]*)|\{([^}]*)\})\s*=\s*require\(\s*['"]([^'"]+)"""
                        r"""['"]\s*\)""")
JVM_IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+?)(\.\*)?(?:\s+as\s+(\w+))?\s*;?\s*$", re.M)
JVM_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)", re.M)


def _blank(chars: list, start: int, end: int) -> None:
    for index in range(start, end):
        if chars[index] != "\n":
            chars[index] = " "


def mask(text: str, spec: Spec, problems=None) -> str:
    """Same text with comments and the content of strings replaced by spaces (line breaks stay)."""
    chars = list(text)
    size = len(text)
    position = 0
    while True:
        found = INTEREST.search(text, position)
        if not found:
            break
        start = found.start()
        token = found.group()
        if token == "//":
            end = text.find("\n", start)
            end = size if end < 0 else end
            _blank(chars, start, end)
        elif token == "/*":
            end = text.find("*/", start + 2)
            if end < 0:
                end = size
                if problems is not None:
                    problems.append((text.count("\n", 0, start) + 1, "Komentář /* není ukončený znaky */."))
            else:
                end += 2
            _blank(chars, start, end)
        elif token == '"':
            if spec.triple and text.startswith('"""', start):
                end = text.find('"""', start + 3)
                end = size if end < 0 else end + 3
                while end < size and text[end] == '"':
                    end += 1
                _blank(chars, start + 1, end - 1)
            else:
                end = DQ_END.match(text, start + 1).end()
                closed = end > start + 1 and text[end - 1] == '"' and not _escaped(text, end - 1, start)
                if not closed and problems is not None:
                    problems.append((text.count("\n", 0, start) + 1, 'Text v uvozovkách " není na řádku ukončený.'))
                _blank(chars, start + 1, end - 1 if closed else end)
        elif token == "'":
            if spec.char_quote:
                char = CHAR.match(text, start)
                end = char.end() if char else start + 1
                if char:
                    _blank(chars, start + 1, end - 1)
            else:
                end = SQ_END.match(text, start + 1).end()
                closed = end > start + 1 and text[end - 1] == "'" and not _escaped(text, end - 1, start)
                if not closed and problems is not None:
                    problems.append((text.count("\n", 0, start) + 1, "Text v apostrofech ' není na řádku ukončený."))
                _blank(chars, start + 1, end - 1 if closed else end)
        elif token == "`":
            if spec.backtick:
                end = TEMPLATE.match(text, start).end()
                _blank(chars, start + 1, max(start + 1, end - 1))
            else:
                end = start + 1
        else:  # a single slash: division or a JavaScript regular expression
            end = start + 1
            if spec.js and _regex_allowed(text, start):
                regex = REGEX.match(text, start)
                if regex:
                    end = regex.end()
                    _blank(chars, start + 1, end - 1)
        position = max(end, start + 1)
    return "".join(chars)


def _escaped(text: str, index: int, floor: int) -> bool:
    count = 0
    index -= 1
    while index > floor and text[index] == "\\":
        count += 1
        index -= 1
    return count % 2 == 1


def _regex_allowed(text: str, index: int) -> bool:
    cursor = index - 1
    while cursor >= 0 and text[cursor] in " \t":
        cursor -= 1
    if cursor < 0 or text[cursor] in "(,=:[!&|?{};\n":
        return True
    tail = text[max(0, cursor - 6): cursor + 1]
    return bool(re.search(r"\b(?:return|typeof|case)$", tail))


def script_only(text: str) -> str:
    """HTML: everything except the content of inline scripts is blanked out."""
    chars = [char if char == "\n" else " " for char in text]
    for found in SCRIPT.finditer(text):
        attributes = found.group(1).lower()
        if "src=" in attributes:
            continue
        kind = re.search(r"type\s*=\s*[\"']?([^\"'\s>]+)", attributes)
        if kind and kind.group(1) not in ("text/javascript", "module", "application/javascript"):
            continue
        chars[found.start(2): found.end(2)] = text[found.start(2): found.end(2)]
    return "".join(chars)


class Block:
    __slots__ = ("open", "close", "parent", "pdepth", "kind", "decl")

    def __init__(self, open_pos: int, parent: int, pdepth: int):
        self.open = open_pos
        self.close = -1
        self.parent = parent
        self.pdepth = pdepth
        self.kind = ""       # "" unknown | class | function | objlit | other
        self.decl = None


@dataclass
class Decl:
    kind: str
    name: str
    pos: int                 # where the declaration starts
    end: int                 # last character
    name_pos: int = -1
    body: int = -1           # index of the block with the body
    container: int = -1      # block the declaration sits in
    bases: list = field(default_factory=list)
    signature: str = ""
    parent: object = None
    qual: str = ""
    locals: frozenset = frozenset()
    types: dict = field(default_factory=dict)   # local name -> class name
    objlit: bool = False


class _File:
    def __init__(self, path: str, text: str, lang: str):
        self.path = path
        self.lang = lang
        self.spec = SPECS[lang]
        self.text = text
        source = script_only(text) if lang == "html" else text
        self.masked = mask(source, self.spec)
        self.import_spans = []
        if self.spec.js:
            patterns = (JS_IMPORT, JS_SIDE_IMPORT)
        elif self.spec.family == "jvm":
            patterns = (JVM_IMPORT, JVM_PACKAGE)
        else:
            patterns = ()
        for pattern in patterns:
            for found in pattern.finditer(source if self.spec.js else self.masked):
                if self.masked[found.start(): found.start() + 6].strip():
                    self.import_spans.append((found.start(), found.end()))
        self.import_spans.sort()
        self.size = len(self.masked)
        self.line_starts = [0] + [found.end() for found in re.finditer("\n", text)]
        self.blocks = []
        self.block_at = {}
        self.idents = []
        self.decls = []
        self.scan()

    def line(self, pos: int) -> int:
        return bisect.bisect_right(self.line_starts, max(0, pos))

    def scan(self) -> None:
        stack, paren_stack, paren = [], [], 0
        for found in TOKEN.finditer(self.masked):
            token = found.group()
            if token == "{":
                self.blocks.append(Block(found.start(), stack[-1] if stack else -1, paren))
                self.block_at[found.start()] = len(self.blocks) - 1
                stack.append(len(self.blocks) - 1)
                paren_stack.append(paren)
                paren = 0
            elif token == "}":
                if stack:
                    self.blocks[stack.pop()].close = found.start()
                    paren = paren_stack.pop()
            elif token in "([":
                paren += 1
            elif token in ")]":
                paren = max(0, paren - 1)
            else:
                self.idents.append((found.start(), token, stack[-1] if stack else -1, paren))
        for block in self.blocks:
            if block.close < 0:
                block.close = self.size

    # --- small helpers over the masked text

    def skip_space(self, pos: int, newlines: bool = False) -> int:
        blanks = " \t\r\n" if newlines else " \t\r"
        while pos < self.size and self.masked[pos] in blanks:
            pos += 1
        return pos

    def previous(self, pos: int) -> int:
        pos -= 1
        while pos >= 0 and self.masked[pos] in " \t\r\n":
            pos -= 1
        return pos

    def balanced(self, pos: int) -> int:
        """`pos` is at an opening bracket; returns the position after the matching closing one."""
        depth = 0
        while pos < self.size:
            char = self.masked[pos]
            if char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
                if depth <= 0:
                    return pos + 1
            pos += 1
        return self.size

    def statement_end(self, pos: int) -> int:
        """Last character of the statement that continues from `pos`."""
        text, depth, last = self.masked, 0, pos - 1
        index = pos
        while index < self.size:
            char = text[index]
            if char in "([{":
                depth += 1
            elif char in ")]}":
                if depth == 0:
                    return last
                depth -= 1
            elif char == ";" and depth == 0:
                return index
            elif char == "\n" and depth == 0:
                following = self.skip_space(index, True)
                before = text[last] if last >= pos else "="
                if before in CONT_END or text[max(0, last - 1): last + 1] == "->":
                    index = following
                    continue
                if following < self.size and text.startswith(CONT_START, following):
                    index = following
                    continue
                return last
            if not char.isspace():
                last = index
            index += 1
        return last

    def header_start(self, open_pos: int) -> int:
        """Start of the text that belongs to the brace at `open_pos` (the statement in front of it)."""
        text, depth = self.masked, 0
        index = open_pos - 1
        floor = max(0, open_pos - 3000)
        while index >= floor:
            char = text[index]
            if char in ")]":
                depth += 1
            elif char in "([":
                if depth == 0:
                    return index + 1
                depth -= 1
            elif depth == 0 and (char in ";{}" or (char == "\n" and self.spec.newline_ends
                                                   and text[index + 1: open_pos].strip())):
                return index + 1
            index -= 1
        return floor

    # --- declarations

    def declarations(self) -> None:
        spec = self.spec
        for pos, name, block, paren in self.idents:
            before = self.previous(pos)
            if before >= 0 and self.masked[before] in ".:":
                continue
            decl = None
            if name in spec.func_kw:
                decl = self.function_at(pos, pos + len(name))
            elif name in spec.class_kw:
                decl = self.class_at(name, pos, pos + len(name))
            elif self.lang == "go" and name == "type":
                decl = self.go_type(pos)
            if decl:
                decl.container = block
                self.decls.append(decl)
        if spec.js or spec.clike:
            self.header_declarations()
        taken = {decl.pos for decl in self.decls} | {decl.name_pos for decl in self.decls}
        self.values(taken)
        self.link_parents()

    def function_at(self, start: int, after: int):
        text = self.masked
        index = self.skip_space(after)
        if self.spec.js and index < self.size and text[index] == "*":
            index = self.skip_space(index + 1)
        if index < self.size and text[index] == "<":
            close = text.find(">", index)
            while close >= 0 and text.count("<", index, close + 1) > text.count(">", index, close + 1):
                close = text.find(">", close + 1)
            if close < 0:
                return None
            index = self.skip_space(close + 1)
        if self.lang == "go" and index < self.size and text[index] == "(":
            index = self.skip_space(self.balanced(index))
        cursor = index
        while cursor < self.size and (text[cursor].isalnum() or text[cursor] in "_$.<>?, \t`"):
            cursor += 1
        if cursor >= self.size or text[cursor] != "(":
            return None
        head = text[index:cursor]
        names = list(IDENT.finditer(head))
        if not names:
            return None
        name = names[-1].group()
        if "`" in head:
            name = head.strip().strip("`")
        params_end = self.balanced(cursor)
        signature = f"{name}({' '.join(self.text[cursor + 1: params_end - 1].split())[:120]})"
        decl = Decl(FUNCTION, name, start, params_end - 1, index + names[-1].start(), signature=signature)
        cursor = params_end
        while cursor < self.size:
            char = text[cursor]
            if char == "{":
                decl.body = self.block_at[cursor]
                decl.end = self.blocks[decl.body].close
                return decl
            if char == "=" and text[cursor + 1: cursor + 2] not in ("=", ">"):
                decl.end = self.statement_end(cursor + 1)
                return decl
            if char in ";)}]":
                decl.end = cursor if char == ";" else self.previous(cursor)
                return decl
            if char == "\n":
                following = self.skip_space(cursor, True)
                if following < self.size and (text[following] in "{=:" or text.startswith(
                        ("where", "->", "throws"), following)):
                    cursor = following
                    continue
                decl.end = self.previous(cursor)
                return decl
            if char in "([":
                cursor = self.balanced(cursor)
                continue
            cursor += 1
        decl.end = self.size - 1
        return decl

    def class_at(self, keyword: str, start: int, after: int):
        text = self.masked
        index = self.skip_space(after)
        found = IDENT.match(text, index)
        name, cursor = "", index
        if keyword == "object":
            companion = text[max(0, start - 12): start].rstrip().endswith("companion")
            if found and found.group() not in KEYWORDS:
                name, cursor = found.group(), found.end()
            elif companion:
                name = "Companion"
            else:
                return None
        elif keyword == "impl":
            brace = text.find("{", index)
            if brace < 0:
                return None
            head = re.sub(r"<[^{]*?>", " ", text[index:brace])
            words = IDENT.findall(head.split(" for ")[-1])
            if not words:
                return None
            name, cursor = words[0], brace
        else:
            if not found or found.group() in CONTROL:
                return None
            name, cursor = found.group(), found.end()
        decl = Decl(CLASS, name, start, cursor, index, signature=name)
        header_from = cursor
        while cursor < self.size:
            char = text[cursor]
            if char == "{":
                decl.body = self.block_at[cursor]
                decl.end = self.blocks[decl.body].close
                break
            if char in "([":
                cursor = self.balanced(cursor)
                continue
            if char in ";)}]=":
                decl.end = cursor if char == ";" else self.previous(cursor)
                break
            if char == "\n":
                following = self.skip_space(cursor, True)
                before = self.previous(cursor)
                more = following < self.size and (text[following] in "{:,(" or text.startswith(
                    ("where", "extends", "implements", "constructor"), following))
                if more or text[before] in ",:(":
                    cursor = following
                    continue
                decl.end = before
                break
            cursor += 1
        else:
            decl.end = self.size - 1
        decl.bases = self.bases(text[header_from: cursor])
        return decl

    def bases(self, header: str) -> list:
        header = re.sub(r"\([^()]*\)", " ", re.sub(r"<[^<>]*>", " ", header))
        header = re.sub(r"\([^()]*\)", " ", header)
        if self.spec.family in ("jvm", "swift", "csharp") and self.lang != "java":
            if ":" not in header:
                return []
            listed = header.split(":", 1)[1]
        else:
            found = re.search(r"\b(?:extends|implements)\b(.*)", header, re.S)
            if not found:
                return []
            listed = re.sub(r"\b(?:extends|implements)\b", ",", found.group(1))
        result = []
        for part in listed.split(","):
            words = IDENT.findall(part.split(" by ")[0])
            if words and words[-1] not in NOT_REFERENCES:
                result.append(words[-1])
        return result

    def go_type(self, pos: int):
        found = re.compile(r"type\s+([A-Za-z_]\w*)\s+(?:struct|interface)\s*\{").match(self.masked, pos)
        if not found:
            return None
        body = self.block_at[found.end() - 1]
        return Decl(CLASS, found.group(1), pos, self.blocks[body].close, found.start(1), body=body,
                    signature=found.group(1))

    def header_declarations(self) -> None:
        spec = self.spec
        for decl in self.decls:
            if decl.body >= 0:
                self.blocks[decl.body].kind = "class" if decl.kind == CLASS else "function"
                self.blocks[decl.body].decl = decl
        for number, block in enumerate(self.blocks):
            if block.kind:
                continue
            before = self.previous(block.open)
            last = self.masked[before] if before >= 0 else ""
            parent_kind = self.blocks[block.parent].kind if block.parent >= 0 else ""
            block.kind = "other"
            if block.pdepth == 0:
                start = self.header_start(block.open)
                header = self.masked[start: block.open]
                offset = start + len(header) - len(header.lstrip())
                header = header.strip()
                decl = None
                if spec.js:
                    decl = self.js_header(header, offset, number, parent_kind)
                elif spec.clike and parent_kind == "class":
                    found = CLIKE_METHOD.match(header)
                    if (found and found.group(1) not in CONTROL
                            and not re.search(r"\bnew\s+[\w.<>\[\]]+\s*\($", header[: found.end(1) + 1] + "(")
                            and "=" not in header[: found.start(1)]):
                        params = " ".join(found.group(2).split())[:120]
                        decl = Decl(FUNCTION, found.group(1), offset, block.close, offset + found.start(1),
                                    signature=f"{found.group(1)}({params})")
                if decl:
                    decl.body, decl.container = number, block.parent
                    block.kind = "class" if decl.kind == CLASS else "function"
                    block.decl = decl
                    self.decls.append(decl)
                    continue
            if spec.js and (last in "=(,:[?" or self.masked[max(0, before - 5): before + 1].endswith("return")):
                if self.masked[max(0, before - 1): before + 1] != "=>":
                    block.kind = "objlit"

    def js_header(self, header: str, offset: int, number: int, parent_kind: str):
        block = self.blocks[number]
        found = JS_VAR_FUNC.search(header)
        if found:
            return Decl(FUNCTION, found.group(1), offset + found.start(1) - self._lead(header, found),
                        block.close, offset + found.start(1), signature=found.group(1) + "()")
        found = JS_MEMBER_FUNC.search(header)
        if found:
            return Decl(FUNCTION, found.group(2), offset + found.start(1), block.close, offset + found.start(2),
                        signature=found.group(2) + "()")
        if parent_kind in ("class", "objlit"):
            for pattern in (JS_METHOD, JS_PROP_FUNC, JS_FIELD_FUNC):
                found = pattern.match(header)
                if found and found.group(1) not in CONTROL:
                    return Decl(FUNCTION, found.group(1), offset, block.close, offset + found.start(1),
                                signature=found.group(1) + "()")
        found = JS_NAMESPACE.search(header)
        if found:
            name = found.group(1) or found.group(2).split(".")[-1]
            start = found.start(1) if found.group(1) else found.start(2)
            return Decl(CLASS, name, offset + start - (self._lead(header, found) if found.group(1) else 0),
                        self.statement_end(block.close + 1) if block.close + 1 < self.size else block.close,
                        offset + start, signature=name, objlit=True)
        return None

    @staticmethod
    def _lead(header: str, found) -> int:
        """Characters between the declaring keyword (`const`, `export`) and the name."""
        before = header[: found.start(1)]
        keyword = re.search(r"(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+$", before)
        return len(keyword.group()) if keyword else 0

    def values(self, taken: set) -> None:
        spec = self.spec
        text = self.masked
        name_starts = {decl.name_pos for decl in self.decls}

        def scope_ok(block: int) -> bool:
            if block < 0:
                return True
            kind = self.blocks[block].kind
            if not kind and self.blocks[block].decl is None:
                owner = next((d for d in self.decls if d.body == block), None)
                kind = "class" if owner and owner.kind == CLASS else ""
            return spec.value_in_class and kind == "class"

        if spec.value_kw:
            for decl in self.decls:
                if decl.body >= 0 and not self.blocks[decl.body].kind:
                    self.blocks[decl.body].kind = "class" if decl.kind == CLASS else "function"
                    self.blocks[decl.body].decl = decl
            pattern = re.compile(r"(?:<[^>]*>\s*)?((?:[A-Za-z_$][\w$<>?, ]*\.)?[A-Za-z_$][\w$]*)")
            for pos, name, block, paren in self.idents:
                if name not in spec.value_kw or paren or not scope_ok(block):
                    continue
                before = self.previous(pos)
                if before >= 0 and text[before] in ".(":
                    continue
                found = pattern.match(text, self.skip_space(pos + len(name)))
                if not found:
                    continue
                words = list(IDENT.finditer(found.group(1)))
                if not words or words[-1].group() in KEYWORDS:
                    continue
                name_pos = found.start(1) + words[-1].start()
                if name_pos in name_starts:
                    continue
                kind = VALUE
                if spec.js and JS_ARROW.match(text, found.end()):
                    kind = FUNCTION
                self.decls.append(Decl(kind, words[-1].group(), pos, self.statement_end(found.end()), name_pos,
                                       container=block,
                                       signature=words[-1].group() + ("()" if kind == FUNCTION else "")))
        if spec.clike:
            info = {pos: (block, paren) for pos, _, block, paren in self.idents}
            for found in CLIKE_VALUE.finditer(text):
                block, paren = info.get(found.start(), (-1, 1))
                if paren or block < 0 or self.blocks[block].kind != "class":
                    continue
                self.decls.append(Decl(VALUE, found.group(1), found.start(), self.statement_end(found.end()),
                                       found.start(1), container=block, signature=found.group(1)))

    def link_parents(self) -> None:
        owners = {decl.body: decl for decl in self.decls if decl.body >= 0}
        for decl in self.decls:
            block = decl.container
            while block >= 0:
                owner = owners.get(block)
                if owner is not None and owner.kind == CLASS and owner is not decl:
                    decl.parent = owner
                    break
                block = self.blocks[block].parent
        # A JavaScript object without functions is a value, not a group of functions.
        with_functions = {id(decl.parent) for decl in self.decls if decl.kind == FUNCTION and decl.parent}
        for decl in self.decls:
            if decl.objlit and id(decl) not in with_functions:
                decl.kind = VALUE
                for child in self.decls:
                    if child.parent is decl:
                        child.parent = decl.parent
        self.decls.sort(key=lambda decl: (decl.pos, -decl.end))
        seen = set()
        for decl in self.decls:
            base = f"{decl.parent.qual}.{decl.name}" if decl.parent else decl.name
            qual, number = base, 1
            while qual in seen:
                number += 1
                qual = f"{base}#{number}"
            seen.add(qual)
            decl.qual = qual

    # --- lines, descriptions, local names

    def first_line(self, decl: Decl, floor: int):
        """Line where the declaration starts including annotations and the comment above it."""
        lines_masked = self.masked_lines
        lines = self.text_lines
        start = self.line(decl.pos)
        comment = []
        while start - 1 > floor:
            above_masked = lines_masked[start - 2].strip()
            above = lines[start - 2].strip()
            if not above or SECTION_MARK.match(above):
                break
            if above_masked.startswith("@") or (above_masked.startswith("[") and above_masked.endswith("]")):
                start -= 1
            elif not above_masked and (above.startswith(("//", "/*", "*")) or above.endswith("*/")):
                comment.append(above)
                start -= 1
            else:
                break
        words = []
        for line in reversed(comment):
            cleaned = re.sub(r"^(/\*+|\*/|\*+|//+|<!--)\s?", "", line)
            cleaned = re.sub(r"\s*\*/$", "", cleaned).strip()
            if cleaned and not cleaned.startswith("@"):
                words.append(cleaned)
        return start, first_paragraph(" ".join(words))

    def name_types(self, span: str) -> dict:
        """Class names of variables written in a piece of code (only the obvious forms)."""
        types = {}
        if self.spec.clike:
            pairs = re.findall(r"\b([A-Z][\w.]*)(?:<[^>;(){}]*>)?\s+([a-z_]\w*)\s*(?=[=;,)])", span)
            types.update({name: kind for kind, name in pairs})
        else:
            types.update(dict(re.findall(r"\b([A-Za-z_$][\w$]*)\s*\??\s*:\s*([A-Z][\w$]*)", span)))
            types.update(dict(re.findall(
                r"\b(?:val|var|let|const)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:new\s+)?([A-Z][\w$]*)\s*\(", span)))
        return types

    def local_names(self, decl: Decl) -> frozenset:
        if decl.kind == CLASS:
            decl.types = self.name_types(self.masked[decl.pos: decl.end + 1])
        if decl.kind != FUNCTION:
            return frozenset()
        text = self.masked
        decl.types = self.name_types(text[decl.pos: decl.end + 1])
        names = set()
        open_paren = text.find("(", decl.name_pos, decl.end + 1)
        body_from = decl.name_pos
        if open_paren >= 0:
            close = self.balanced(open_paren)
            params = text[open_paren + 1: close - 1]
            body_from = close
            if self.spec.params == "all":
                names.update(IDENT.findall(params))
            elif self.spec.params == "last":
                names.update(re.findall(r"([A-Za-z_$][\w$]*)\s*(?:,|$)", params))
            elif self.spec.params == "first":
                names.update(re.findall(r"(?:^|,)\s*([A-Za-z_]\w*)", params))
            names.update(re.findall(r"([A-Za-z_$][\w$]*)\s*\??\s*:", params))
        body = text[body_from: decl.end + 1]
        names.update(re.findall(r"\b(?:val|var|let|const)\s+([A-Za-z_$][\w$]*)", body))
        names.update(re.findall(r"\bfor\s*\(\s*(?:(?:val|var|let|const)\s+)?([A-Za-z_$][\w$]*)\s+(?:in|of)\b", body))
        return frozenset(names)

    # --- references

    def references(self, info: FileInfo) -> None:
        text, spec = self.masked, self.spec
        own = {decl.name_pos for decl in self.decls}
        ordered = sorted(self.decls, key=lambda decl: (decl.pos, -decl.end))
        upcoming, active, seen, span = 0, [], set(), 0
        declared = {decl.name for decl in self.decls}
        for pos, name, block, paren in self.idents:
            while upcoming < len(ordered) and ordered[upcoming].pos <= pos:
                active.append(ordered[upcoming])
                upcoming += 1
            while active and active[-1].end < pos:
                active.pop()
            if name in KEYWORDS or pos in own or name in BUILTINS and name not in declared:
                continue
            while span < len(self.import_spans) and self.import_spans[span][1] <= pos:
                span += 1
            if span < len(self.import_spans) and self.import_spans[span][0] <= pos:
                continue
            current = None
            for decl in reversed(active):
                if decl.pos <= pos <= decl.end:
                    current = decl
                    break
            before = self.previous(pos)
            dotted, receiver = False, ""
            if before >= 0 and text[before] == "." and text[before - 1: before] != ".":
                dotted = True
                cursor = before - 1
                while cursor >= 0 and text[cursor] in "?! \t":
                    cursor -= 1
                end = cursor + 1
                while cursor >= 0 and (text[cursor].isalnum() or text[cursor] in "_$"):
                    cursor -= 1
                receiver = text[cursor + 1: end] or "?"
                if cursor >= 0 and text[cursor] == ".":
                    receiver = "?" if receiver not in ("Companion",) else receiver
            following = self.skip_space(pos + len(name))
            after = text[following] if following < self.size else ""
            call = after == "(" or (spec.brace_call and after == "{" and not dotted and name[:1].isupper())
            if after == "=" and paren and text[following + 1: following + 2] not in ("=", ">"):
                continue
            if after == ":" and not dotted and text[following + 1: following + 2] != ":":
                continue
            if not dotted and current is not None:
                function = current
                while function is not None and function.kind != FUNCTION:
                    function = function.parent if function.kind == VALUE else None
                if function is not None and name in function.locals:
                    continue
            source = current.qual if current else ""
            line = self.line(pos)
            if dotted and receiver not in ("?", "this", "self", "super"):
                scope = current
                while scope is not None:
                    if receiver in scope.types:
                        receiver = scope.types[receiver]
                        break
                    scope = scope.parent
            chain = (receiver, name) if dotted else (name,)
            key = (source, chain, line)
            if key in seen:
                continue
            seen.add(key)
            info.refs.append(Ref(source, chain, line, call, "member" if dotted else "global"))

    def result(self) -> FileInfo:
        self.text_lines = self.text.split("\n")
        self.masked_lines = self.masked.split("\n")
        info = FileInfo(self.path, self.lang, len(self.text_lines))
        self.declarations()
        last_end = {}
        for decl in self.decls:
            parent = decl.parent
            opened = self.line(self.blocks[parent.body].open) if parent is not None and parent.body >= 0 else 0
            start, doc = self.first_line(decl, last_end.get(id(parent), opened))
            end = max(start, self.line(decl.end))
            last_end[id(parent)] = max(last_end.get(id(parent), 0), end)
            decl.locals = self.local_names(decl)
            info.symbols.append(Symbol(decl.qual, decl.name, decl.kind, start, end,
                                       parent.qual if parent else "", doc, decl.signature, list(decl.bases)))
        self.free_code(info)
        self.references(info)
        self.imports(info)
        return info

    def free_code(self, info: FileInfo) -> None:
        """Lines of the file outside all declarations become "free code" symbols."""
        count = len(self.masked_lines)
        covered = [False] * (count + 2)
        for symbol in info.symbols:
            if not symbol.parent:
                for line in range(symbol.start, min(symbol.end, count) + 1):
                    covered[line] = True
        for start, end in self.import_spans:
            for line in range(self.line(start), self.line(max(start, end - 1)) + 1):
                covered[line] = True
        runs, current = [], None
        for line in range(1, count + 1):
            if covered[line]:
                current = None
            elif self.masked_lines[line - 1].strip():
                if current is None:
                    current = [line, line]
                    runs.append(current)
                current[1] = line
        number = 0
        for start, end in runs:
            content = "".join(self.masked_lines[start - 1: end])
            if not IDENT.search(content):
                continue
            number += 1
            qual = "@code" if number == 1 else f"@code#{number}"
            name = " ".join(self.text_lines[start - 1].split())[:60]
            decl = Decl(CODE, name, self.line_starts[start - 1],
                        (self.line_starts[end] - 1) if end < len(self.line_starts) else self.size, qual=qual)
            self.decls.append(decl)
            info.symbols.append(Symbol(qual, name, CODE, start, end, "", "", ""))

    def imports(self, info: FileInfo) -> None:
        text = self.text
        if self.spec.family == "jvm":
            package = JVM_PACKAGE.search(self.masked)
            info.package = package.group(1) if package else ""
            for found in JVM_IMPORT.finditer(self.masked):
                name = "*" if found.group(2) else found.group(1).split(".")[-1]
                info.imports.append(ImportRec(self.line(found.start(1)), found.group(1), name,
                                              found.group(3) or name))
        elif self.spec.js:
            source = script_only(text) if self.lang == "html" else text
            for found in JS_IMPORT.finditer(source):
                line = self.line(found.start())
                default, namespace, named, module = found.groups()
                if default:
                    info.imports.append(ImportRec(line, module, "default", default))
                if namespace:
                    info.imports.append(ImportRec(line, module, "*", namespace))
                for part in (named or "").split(","):
                    words = IDENT.findall(part)
                    if words:
                        info.imports.append(ImportRec(line, module, words[0], words[-1]))
                if not (default or namespace or named):
                    info.imports.append(ImportRec(line, module))
            for found in JS_SIDE_IMPORT.finditer(source):
                info.imports.append(ImportRec(self.line(found.start()), found.group(1)))
            for found in JS_REQUIRE.finditer(source):
                line = self.line(found.start())
                whole, named, module = found.groups()
                if whole:
                    info.imports.append(ImportRec(line, module, "*", whole))
                for part in (named or "").split(","):
                    words = IDENT.findall(part)
                    if words:
                        info.imports.append(ImportRec(line, module, words[0], words[-1]))


def analyze(path: str, text: str, lang: str) -> FileInfo:
    try:
        return _File(path, text, lang).result()
    except (RecursionError, IndexError, KeyError) as error:   # heuristics must never stop the whole map
        info = FileInfo(path, lang, text.count("\n") + 1)
        info.problem = f"soubor se nepodařilo rozebrat ({type(error).__name__})"
        return info


def bracket_problems(text: str, lang: str) -> list:
    """Unclosed and unmatched brackets and unterminated strings -> [(line, message)]."""
    spec = SPECS.get(lang) or Spec("other", char_quote=False)
    problems = []
    source = script_only(text) if lang == "html" else text
    masked = mask(source, spec, problems)
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    line = 1
    for char in masked:
        if char == "\n":
            line += 1
        elif char in "([{":
            stack.append((char, line))
        elif char in pairs:
            if not stack:
                problems.append((line, f"Závorka {char} nemá otevírací protějšek."))
                break
            opened, opened_line = stack.pop()
            if opened != pairs[char]:
                problems.append((line, f"Závorka {char} neodpovídá závorce {opened} z řádku {opened_line}."))
                break
    else:
        if stack:
            opened, opened_line = stack[-1]
            problems.append((opened_line, f"Závorka {opened} není uzavřená."))
    return sorted(problems)


# --- project level ---------------------------------------------------------------------------------

JS_SUFFIXES = ("", ".js", ".ts", ".mjs", ".jsx", ".tsx", ".cjs", "/index.js", "/index.ts")


class BraceResolver:
    def __init__(self, files: dict):
        self.files = {path: info for path, info in files.items() if info.lang in SPECS}
        self.symbols, self.top, self.members = {}, {}, {}
        self.family_top, self.family_members, self.packages = {}, {}, {}
        for path, info in self.files.items():
            family = SPECS[info.lang].family
            top = self.top.setdefault(path, {})
            if family == "jvm":
                self.packages.setdefault(info.package or posixpath.dirname(path), []).append(path)
            for symbol in info.symbols:
                self.symbols[(path, symbol.qual)] = symbol
                if symbol.parent:
                    self.members.setdefault((path, symbol.parent), {}).setdefault(symbol.name, symbol)
                    self.family_members.setdefault((family, symbol.name), []).append((path, symbol))
                else:
                    top.setdefault(symbol.name, symbol)
                    self.family_top.setdefault((family, symbol.name), []).append((path, symbol))
        self.known = {name for _, name in self.family_top} | {name for _, name in self.family_members}
        self.imported = {path: self.import_names(path, info) for path, info in self.files.items()}

    def js_file(self, from_path: str, module: str):
        if not module.startswith((".", "/")):
            return None
        base = posixpath.normpath(posixpath.join(posixpath.dirname(from_path), module)).lstrip("/")
        for suffix in JS_SUFFIXES:
            if base + suffix in self.files:
                return base + suffix
        return None

    def import_names(self, path: str, info: FileInfo) -> dict:
        """Name bound in the file -> ("sym", path, Symbol) | ("file", path)."""
        result = {}
        family = SPECS[info.lang].family
        for record in info.imports:
            if family == "js":
                target = self.js_file(path, record.module)
                if not target:
                    continue
                if record.name in ("*", ""):
                    if record.alias:
                        result[record.alias] = ("file", target)
                    continue
                symbol = self.top.get(target, {}).get(record.alias if record.name == "default" else record.name)
                result[record.alias] = ("sym", target, symbol) if symbol else ("file", target)
            elif family == "jvm" and record.name != "*":
                package, _, name = record.module.rpartition(".")
                for candidate in self.packages.get(package, []):
                    symbol = self.top.get(candidate, {}).get(name)
                    if symbol:
                        result[record.alias] = ("sym", candidate, symbol)
                        break
                else:
                    outer, _, owner = package.rpartition(".")
                    for candidate in self.packages.get(outer, []):
                        symbol = self.members.get((candidate, owner), {}).get(name)
                        if symbol:
                            result[record.alias] = ("sym", candidate, symbol)
                            break
        return result

    def class_members(self, path: str, symbol: Symbol, name: str, depth: int = 0):
        found = self.members.get((path, symbol.qual), {}).get(name)
        if found is None:
            found = self.members.get((path, symbol.qual + ".Companion"), {}).get(name)
        if found is not None and not (found.kind == FUNCTION and found.name == symbol.name):
            return path, found
        if depth < 6:
            for base in symbol.bases:
                target = self.lookup(path, symbol.parent, base)
                if target and target[1].kind == CLASS and target[1] is not symbol:
                    inherited = self.class_members(target[0], target[1], name, depth + 1)
                    if inherited:
                        return inherited
        return None

    def lookup(self, path: str, source: str, name: str):
        """A plain name used in `source` -> (path, Symbol, guess) or None."""
        qual = source
        while qual:
            symbol = self.symbols.get((path, qual))
            if symbol is None:
                break
            if symbol.kind == CLASS:
                found = self.class_members(path, symbol, name)
                if found:
                    return found[0], found[1], False
            qual = symbol.parent
        symbol = self.top.get(path, {}).get(name)
        if symbol is not None:
            return path, symbol, False
        imported = self.imported.get(path, {}).get(name)
        if imported and imported[0] == "sym":
            return imported[1], imported[2], False
        info = self.files[path]
        family = SPECS[info.lang].family
        if family == "jvm":
            for other in self.packages.get(info.package or posixpath.dirname(path), []):
                symbol = self.top.get(other, {}).get(name)
                if symbol is not None and other != path:
                    return other, symbol, False
        found = self.family_top.get((family, name), [])
        if len(found) == 1:
            return found[0][0], found[0][1], family != "js"
        return None

    def resolve(self, path: str, ref: Ref):
        name = ref.chain[-1]
        if name not in self.known:
            return None
        if ref.mode == "global":
            return self.lookup(path, ref.source, name)
        receiver = ref.chain[0]
        if receiver in ("this", "self", "super", "Self"):
            qual = ref.source
            while qual:
                symbol = self.symbols.get((path, qual))
                if symbol is None:
                    break
                if symbol.kind == CLASS:
                    found = self.class_members(path, symbol, name)
                    return (found[0], found[1], False) if found else None
                qual = symbol.parent
            return None
        if receiver != "?":
            imported = self.imported.get(path, {}).get(receiver)
            if imported and imported[0] == "file":
                symbol = self.top.get(imported[1], {}).get(name)
                return (imported[1], symbol, False) if symbol else None
            owner = self.lookup(path, ref.source, receiver)
            if owner and owner[1].kind == CLASS:
                found = self.class_members(owner[0], owner[1], name)
                return (found[0], found[1], False) if found else None
        if not ref.call or len(name) < 4 or name in COMMON_METHODS:
            return None
        family = SPECS[self.files[path].lang].family
        found = self.family_members.get((family, name), [])
        if len(found) == 1:
            return found[0][0], found[0][1], True
        return None

    def links(self) -> list:
        result = []
        for path, info in self.files.items():
            family = SPECS[info.lang].family
            for record in info.imports:
                target = None
                if family == "js":
                    target = self.js_file(path, record.module)
                elif family == "jvm":
                    bound = self.imported.get(path, {}).get(record.alias)
                    target = bound[1] if bound else None
                if target and target != path:
                    result.append(Link(path, target, IMPORT, record.line))
            for symbol in info.symbols:
                if symbol.kind != CLASS:
                    continue
                for base in symbol.bases:
                    found = self.lookup(path, symbol.parent, base)
                    if found and found[1].kind == CLASS and found[1] is not symbol:
                        result.append(Link(symbol_id(path, symbol.qual), symbol_id(found[0], found[1].qual), INHERIT,
                                           symbol.start, found[2]))
            for ref in info.refs:
                found = self.resolve(path, ref)
                if not found:
                    continue
                target_path, target, guess = found
                source = symbol_id(path, ref.source) if ref.source else path
                target_id = symbol_id(target_path, target.qual)
                if source == target_id:
                    continue
                kind = CALL if ref.call and target.kind in (FUNCTION, CLASS) else USE
                result.append(Link(source, target_id, kind, ref.line, guess))
        return result
