"""Data shared by the analysers: symbols found in one file and references between them."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Kinds of nodes on the map
PROJECT, FOLDER, FILE, CLASS, FUNCTION, VALUE = "project", "folder", "file", "class", "function", "value"
CODE = "code"          # statements of a file outside functions and classes ("free code")
SECTION = "section"    # part of a large file or class, made only to keep the map readable

# Kinds of links between nodes
CALL, USE, IMPORT, INHERIT, FILE_REF = "call", "use", "import", "inherit", "file"

# A comment that divides a file into sections: "# ---- title ----", "/* ===== title ===== */"
SECTION_MARK = re.compile(r"^\s*(?:#+|//+|/\*+|<!--|rem\b|--|;+)\s*[-=#*_~]{3,}\s*(.*?)\s*[-=#*_~]*\s*(?:\*/|-->)?\s*$",
                          re.I)

ROOT_ID = "/"
SEP = "::"


class ProjectError(Exception):
    """A request that cannot be done; the message is a Czech sentence for the user."""


def symbol_id(path: str, qual: str) -> str:
    return path + SEP + qual


@dataclass
class Symbol:
    """A class, a function or a named value inside one file."""

    qual: str            # name including parents, unique in the file: "Database.save"
    name: str
    kind: str            # CLASS | FUNCTION | VALUE | CODE
    start: int           # first line (1-based)
    end: int             # last line (inclusive)
    parent: str = ""     # qual of the parent symbol, "" = directly in the file
    doc: str = ""
    signature: str = ""
    bases: list = field(default_factory=list)   # classes: base names as written


@dataclass
class Ref:
    """A name used in the code; the project resolver turns it into a link."""

    source: str          # qual of the symbol that contains it, "" = code of the file itself
    chain: tuple         # ("module", "function") or ("method",)
    line: int
    call: bool = False
    mode: str = "global"  # global | self | super | typed | unknown
    type_chain: tuple = ()  # mode "typed": class the receiver is an instance of


@dataclass
class ImportRec:
    line: int
    module: str          # "a.b" (Python), "a.b.C" (Kotlin/Java), "./x.js" (JavaScript)
    name: str = ""       # Python: "from module import name"
    alias: str = ""      # name bound in the file
    level: int = 0       # Python relative import


@dataclass
class FileInfo:
    path: str
    lang: str
    line_count: int = 0
    symbols: list = field(default_factory=list)
    refs: list = field(default_factory=list)
    imports: list = field(default_factory=list)
    doc: str = ""
    problem: str = ""                       # the file could not be analysed (syntax error…)
    attr_types: dict = field(default_factory=dict)   # Python: class qual -> {attribute: type chain}
    package: str = ""                       # Kotlin/Java package
    extra: dict = field(default_factory=dict)


@dataclass
class Link:
    source: str
    target: str
    kind: str
    line: int = 0
    guess: bool = False
