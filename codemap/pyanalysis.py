"""Python files: exact structure from the ast module and resolving of names to symbols.

`analyze` works on one file and knows nothing about the others; `PyResolver` then connects the
references of all files (imports, attributes of `self`, simple type inference from annotations and
from `x = ClassName(...)`).
"""
from __future__ import annotations

import ast
import os

from .model import (CALL, CLASS, CODE, FUNCTION, IMPORT, INHERIT, SECTION_MARK, USE, VALUE, FileInfo, ImportRec, Link, Ref, Symbol,
                    symbol_id)

DOC_LIMIT = 400

# Method names so common in libraries (Qt, str, list, dict, files) that a guess by name alone would mislead.
COMMON_METHODS = {
    "show", "hide", "close", "open", "read", "write", "get", "set", "add", "remove", "update", "clear", "append",
    "extend", "insert", "copy", "items", "keys", "values", "join", "split", "strip", "format", "connect",
    "emit", "exec", "start", "stop", "text", "value", "count", "index", "find", "replace", "sort", "setText",
    "name", "data", "rows", "columns", "apply", "reset", "refresh", "encode", "decode", "lower", "upper",
}

WRAPPERS = {"Optional", "Union", "Annotated", "Final", "ClassVar", "Type", "type"}


def first_paragraph(doc: str, limit: int = DOC_LIMIT) -> str:
    text = (doc or "").strip()
    if not text:
        return ""
    paragraph = " ".join(line.strip() for line in text.split("\n\n")[0].splitlines()).strip()
    return paragraph if len(paragraph) <= limit else paragraph[: limit - 1].rstrip() + "…"


def attr_chain(node):
    """`a.b.c` -> ("a", "b", "c"); anything else (calls, indexing) -> None."""
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        names.append(node.id)
        return tuple(reversed(names))
    return None


def annotation_chain(node):
    """Class named by a type annotation: `AppState`, `store.Database`, `Optional[X]`, `"X"`, `X | None`."""
    if node is None:
        return None
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            try:
                return annotation_chain(ast.parse(node.value, mode="eval").body)
            except SyntaxError:
                return None
        return None
    if isinstance(node, (ast.Name, ast.Attribute)):
        chain = attr_chain(node)
        return chain if chain and chain[-1] != "None" else None
    if isinstance(node, ast.Subscript):
        outer = attr_chain(node.value)
        if outer and outer[-1] in WRAPPERS:
            inner = node.slice
            if isinstance(inner, ast.Tuple) and inner.elts:
                inner = inner.elts[0]
            return annotation_chain(inner)
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return annotation_chain(node.left) or annotation_chain(node.right)
    return None


class _Scope:
    """Names local to one function and what is known about their types."""

    def __init__(self, node, in_class: bool):
        self.locals = set()
        self.types = {}
        self.self_name = ""
        args = node.args
        ordered = list(args.posonlyargs) + list(args.args)
        every = ordered + list(args.kwonlyargs) + [a for a in (args.vararg, args.kwarg) if a]
        for arg in every:
            self.locals.add(arg.arg)
            chain = annotation_chain(arg.annotation)
            if chain:
                self.types[arg.arg] = chain
        static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in node.decorator_list)
        if in_class and ordered and not static:
            self.self_name = ordered[0].arg
            self.types.pop(self.self_name, None)
        global_names = set()
        for child in ast.walk(node):
            if child is node:
                continue
            if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                self.locals.add(child.id)
            elif isinstance(child, ast.arg):
                self.locals.add(child.arg)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.locals.add(child.name)
            elif isinstance(child, ast.ExceptHandler) and child.name:
                self.locals.add(child.name)
            elif isinstance(child, (ast.Global, ast.Nonlocal)):
                global_names.update(child.names)
            if isinstance(child, ast.Assign) and len(child.targets) == 1 and isinstance(child.targets[0], ast.Name):
                if isinstance(child.value, ast.Call):
                    chain = attr_chain(child.value.func)
                    if chain and chain[0] not in self.locals:
                        self.types.setdefault(child.targets[0].id, chain)
            elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                chain = annotation_chain(child.annotation)
                if chain:
                    self.types[child.target.id] = chain
        self.locals -= global_names
        self.locals.discard(self.self_name)


class _Collector:
    def __init__(self, info: FileInfo, lines: list):
        self.info = info
        self.lines = lines
        self.quals = set()
        self.seen_refs = set()

    # --- symbols

    def unique(self, parent: str, name: str) -> str:
        base = f"{parent}.{name}" if parent else name
        qual, number = base, 1
        while qual in self.quals:
            number += 1
            qual = f"{base}#{number}"
        self.quals.add(qual)
        return qual

    def comment_above(self, line: int) -> str:
        found = []
        index = line - 2
        while (index >= 0 and self.lines[index].strip().startswith("#")
               and not SECTION_MARK.match(self.lines[index])):
            found.append(self.lines[index].strip().lstrip("#").strip())
            index -= 1
        return first_paragraph(" ".join(reversed(found)))

    def module(self, tree) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.info.imports.append(ImportRec(node.lineno, alias.name, "", alias.asname or ""))
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    self.info.imports.append(ImportRec(node.lineno, node.module or "", alias.name,
                                                       alias.asname or alias.name, node.level or 0))
        self.body(tree.body, "", in_class=False)

    def body(self, statements, parent: str, in_class: bool) -> None:
        free = []      # consecutive statements of the file outside functions: one "free code" symbol

        def flush() -> None:
            if free:
                qual = self.unique("", "@code")
                start, end = free[0].lineno, free[-1].end_lineno or free[-1].lineno
                name = " ".join(self.lines[start - 1].split())
                self.info.symbols.append(Symbol(qual, name[:60], CODE, start, end, "",
                                                self.comment_above(start), ""))
                for statement in free:
                    self.refs(statement, qual, None)
                free.clear()

        for node in statements:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                flush()
                self.function(node, parent, in_class)
            elif isinstance(node, ast.ClassDef):
                flush()
                self.klass(node, parent)
            elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                flush()
                self.assign(node, parent, in_class)
            elif isinstance(node, ast.AnnAssign):
                flush()
                self.ann_assign(node, parent, in_class)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            elif isinstance(node, (ast.If, ast.Try)) and not in_class and self.has_definitions(node):
                flush()
                self.conditional(node, parent)
            elif in_class:
                self.refs(node, parent, None)
            elif not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)):
                free.append(node)
        flush()

    @staticmethod
    def has_definitions(node) -> bool:
        return any(isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                   for child in ast.walk(node))

    def conditional(self, node, parent: str) -> None:
        """Module level `if` / `try`: functions and classes inside are symbols, the rest is file code."""
        blocks = [node.body, node.orelse]
        if isinstance(node, ast.If):
            self.refs(node.test, parent, None)
        else:
            blocks.append(node.finalbody)
            for handler in node.handlers:
                blocks.append(handler.body)
        for block in blocks:
            for child in block:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.function(child, parent, False)
                elif isinstance(child, ast.ClassDef):
                    self.klass(child, parent)
                elif isinstance(child, (ast.If, ast.Try)):
                    self.conditional(child, parent)
                elif not isinstance(child, (ast.Import, ast.ImportFrom)):
                    self.refs(child, parent, None)

    def function(self, node, parent: str, in_class: bool) -> None:
        qual = self.unique(parent, node.name)
        start = min([d.lineno for d in node.decorator_list] + [node.lineno])
        args = node.args
        names = [a.arg for a in list(args.posonlyargs) + list(args.args)]
        if args.vararg:
            names.append("*" + args.vararg.arg)
        names += [a.arg for a in args.kwonlyargs]
        if args.kwarg:
            names.append("**" + args.kwarg.arg)
        doc = first_paragraph(ast.get_docstring(node) or "") or self.comment_above(start)
        self.info.symbols.append(Symbol(qual, node.name, FUNCTION, start, node.end_lineno or node.lineno, parent,
                                        doc, f"{node.name}({', '.join(names)})"))
        scope = _Scope(node, in_class)
        if in_class and scope.self_name:
            self.self_attributes(node, parent, scope)
        self.refs(node, qual, scope)

    def self_attributes(self, node, class_qual: str, scope: _Scope) -> None:
        """`self.x = ClassName(...)`, `self.x = typed_parameter`, `self.x: T = ...` -> type of the attribute."""
        types = self.info.attr_types.setdefault(class_qual, {})
        for child in ast.walk(node):
            target, chain = None, None
            if isinstance(child, ast.Assign) and len(child.targets) == 1:
                target = child.targets[0]
                if isinstance(child.value, ast.Call):
                    chain = attr_chain(child.value.func)
                    if chain and chain[0] in scope.locals:
                        chain = None
                elif isinstance(child.value, ast.Name):
                    chain = scope.types.get(child.value.id)
            elif isinstance(child, ast.AnnAssign):
                target, chain = child.target, annotation_chain(child.annotation)
            if (chain and isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                    and target.value.id == scope.self_name):
                types.setdefault(target.attr, chain)

    def klass(self, node, parent: str) -> None:
        qual = self.unique(parent, node.name)
        start = min([d.lineno for d in node.decorator_list] + [node.lineno])
        bases = [chain for chain in (attr_chain(base) for base in node.bases) if chain]
        doc = first_paragraph(ast.get_docstring(node) or "") or self.comment_above(start)
        self.info.symbols.append(Symbol(qual, node.name, CLASS, start, node.end_lineno or node.lineno, parent, doc,
                                        node.name, bases))
        for part in list(node.bases) + [k.value for k in node.keywords] + list(node.decorator_list):
            self.refs(part, qual, None)
        self.body(node.body, qual, in_class=True)

    def assign(self, node, parent: str, in_class: bool) -> None:
        target = node.targets[0]
        qual = self.value(node, target.id, parent)
        if isinstance(node.value, ast.Call):
            chain = attr_chain(node.value.func)
            if chain:
                self.info.attr_types.setdefault(parent, {}).setdefault(target.id, chain)
        self.refs(node.value, qual, None)

    def ann_assign(self, node, parent: str, in_class: bool) -> None:
        chain = annotation_chain(node.annotation)
        if isinstance(node.target, ast.Name) and chain:
            self.info.attr_types.setdefault(parent, {}).setdefault(node.target.id, chain)
        if in_class or not isinstance(node.target, ast.Name) or node.value is None:
            self.refs(node, parent, None)
            return
        qual = self.value(node, node.target.id, parent)
        self.refs(node.annotation, qual, None)
        self.refs(node.value, qual, None)

    def value(self, node, name: str, parent: str) -> str:
        qual = self.unique(parent, name)
        self.info.symbols.append(Symbol(qual, name, VALUE, node.lineno, node.end_lineno or node.lineno, parent,
                                        self.comment_above(node.lineno), name))
        return qual

    # --- references

    def emit(self, source: str, scope, chain: tuple, line: int, call: bool, mode: str = "global") -> None:
        type_chain = ()
        if mode == "global" and scope is not None:
            base = chain[0]
            if base == scope.self_name:
                if len(chain) == 1:
                    return
                mode, chain = "self", chain[1:]
            elif base in scope.locals:
                if len(chain) == 1:
                    return
                known = scope.types.get(base)
                if known:
                    mode, type_chain, chain = "typed", known, chain[1:]
                elif call:
                    mode, chain = "unknown", chain[-1:]
                else:
                    return
        key = (source, chain, line, mode, call)
        if key in self.seen_refs:
            return
        self.seen_refs.add(key)
        self.info.refs.append(Ref(source, chain, line, call, mode, type_chain))

    def refs(self, root, source: str, scope) -> None:
        stack = [(root, False)]
        while stack:
            node, call = stack.pop()
            if isinstance(node, ast.Attribute):
                chain = attr_chain(node)
                if chain:
                    self.emit(source, scope, chain, node.lineno, call)
                    continue
                names = []
                base = node
                while isinstance(base, ast.Attribute):
                    names.append(base.attr)
                    base = base.value
                is_super = (isinstance(base, ast.Call) and isinstance(base.func, ast.Name)
                            and base.func.id == "super")
                if is_super:
                    self.emit(source, scope, tuple(reversed(names)), node.lineno, call, "super")
                elif call:
                    self.emit(source, scope, (names[0],), node.lineno, True, "unknown")
                stack.append((base, False))
            elif isinstance(node, ast.Name):
                if isinstance(node.ctx, ast.Load):
                    self.emit(source, scope, (node.id,), node.lineno, call)
            elif isinstance(node, ast.Call):
                stack.append((node.func, True))
                for arg in node.args:
                    stack.append((arg, False))
                for keyword in node.keywords:
                    stack.append((keyword.value, False))
            else:
                for child in ast.iter_child_nodes(node):
                    stack.append((child, False))


def analyze(path: str, text: str) -> FileInfo:
    lines = text.split("\n")
    info = FileInfo(path, "python", len(lines))
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        info.problem = f"řádek {error.lineno or 1}: {error.msg}"
        return info
    except (ValueError, RecursionError) as error:
        info.problem = str(error)
        return info
    info.doc = first_paragraph(ast.get_docstring(tree) or "")
    _Collector(info, lines).module(tree)
    return info


# --- project level ---------------------------------------------------------------------------------


def module_names(path: str) -> list:
    """All dotted names a file can be imported by: the full one first, then shorter suffixes."""
    parts = path[:-3].split("/") if path.endswith(".py") else os.path.splitext(path)[0].split("/")
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return [".".join(parts[index:]) for index in range(len(parts))] if parts else []


class PyResolver:
    def __init__(self, files: dict):
        self.files = {path: info for path, info in files.items() if info.lang == "python"}
        self.full = {}
        self.suffixes = {}
        self.prefixes = set()
        self.top = {}
        self.members = {}
        self.symbols = {}
        self.import_map = {}
        self.methods = {}
        for path, info in self.files.items():
            names = module_names(path)
            if names:
                self.full[names[0]] = path
            for name in names:
                self.suffixes.setdefault(name, []).append(path)
                parts = name.split(".")
                for size in range(1, len(parts) + 1):
                    self.prefixes.add(".".join(parts[:size]))
            top = self.top.setdefault(path, {})
            for symbol in info.symbols:
                self.symbols[(path, symbol.qual)] = symbol
                if symbol.parent:
                    self.members.setdefault((path, symbol.parent), {}).setdefault(symbol.name, symbol)
                else:
                    top.setdefault(symbol.name, symbol)
            bound = self.import_map.setdefault(path, {})
            for record in info.imports:
                if record.name == "*":
                    continue
                bound[record.alias or record.module.split(".")[0]] = record
        for path, info in self.files.items():
            for symbol in info.symbols:
                parent = self.symbols.get((path, symbol.parent)) if symbol.parent else None
                if symbol.kind == FUNCTION and parent is not None and parent.kind == CLASS:
                    self.methods.setdefault(symbol.name, []).append((path, symbol))

    # --- modules

    def absolute(self, module: str, level: int, from_path: str) -> str:
        if not level:
            return module
        parts = from_path.split("/")[:-1]
        if level > 1:
            parts = parts[: len(parts) - (level - 1)] if level - 1 <= len(parts) else []
        return ".".join(parts + ([module] if module else []))

    def module_file(self, dotted: str, from_path: str):
        if not dotted:
            return None
        if dotted in self.full:
            return self.full[dotted]
        found = self.suffixes.get(dotted) or []
        if len(found) == 1:
            return found[0]
        if not found:
            return None
        folder = from_path.split("/")[:-1]

        def shared(path: str) -> int:
            count = 0
            for mine, other in zip(folder, path.split("/")):
                if mine != other:
                    break
                count += 1
            return count

        return max(found, key=shared)

    # --- entities: ("mod", dotted, from_path) | ("sym", path, Symbol) | ("inst", path, class Symbol)

    def global_name(self, path: str, name: str, depth: int = 0):
        symbol = self.top.get(path, {}).get(name)
        if symbol is not None:
            return ("sym", path, symbol)
        record = self.import_map.get(path, {}).get(name)
        if record is None or depth > 5:
            return None
        module = self.absolute(record.module, record.level, path)
        if record.name:
            target = self.module_file(module, path)
            if target and target != path:
                found = self.global_name(target, record.name, depth + 1)
                if found:
                    return found
            sub = f"{module}.{record.name}" if module else record.name
            return ("mod", sub, path) if sub in self.prefixes else None
        dotted = module if record.alias else module.split(".")[0]
        return ("mod", dotted, path) if dotted in self.prefixes else None

    def member(self, entity, attr: str, depth: int = 0):
        if entity is None or depth > 8:
            return None
        if entity[0] == "mod":
            _, dotted, from_path = entity
            target = self.module_file(dotted, from_path)
            if target:
                found = self.global_name(target, attr, depth + 1)
                if found:
                    return found
            sub = f"{dotted}.{attr}"
            return ("mod", sub, from_path) if sub in self.prefixes else None
        _, path, symbol = entity
        if symbol.kind == VALUE:
            instance = self.typed(path, self.files[path].attr_types.get(symbol.parent, {}).get(symbol.name))
            return self.member(instance, attr, depth + 1) if instance else None
        if symbol.kind != CLASS:
            return None
        found = self.class_member(path, symbol, attr, set())
        if found:
            return found
        return self.attribute_type(path, symbol, attr, set())

    def base_classes(self, path: str, symbol: Symbol):
        for chain in symbol.bases:
            entity = self.resolve_chain(path, chain)
            if entity and entity[0] == "sym" and entity[2].kind == CLASS:
                yield entity

    def class_member(self, path: str, symbol: Symbol, name: str, seen: set):
        if (path, symbol.qual) in seen:
            return None
        seen.add((path, symbol.qual))
        found = self.members.get((path, symbol.qual), {}).get(name)
        if found is not None:
            return ("sym", path, found)
        for _, base_path, base in self.base_classes(path, symbol):
            inherited = self.class_member(base_path, base, name, seen)
            if inherited:
                return inherited
        return None

    def attribute_type(self, path: str, symbol: Symbol, attr: str, seen: set):
        if (path, symbol.qual) in seen:
            return None
        seen.add((path, symbol.qual))
        instance = self.typed(path, self.files[path].attr_types.get(symbol.qual, {}).get(attr))
        if instance:
            return instance
        for _, base_path, base in self.base_classes(path, symbol):
            inherited = self.attribute_type(base_path, base, attr, seen)
            if inherited:
                return inherited
        return None

    def typed(self, path: str, chain):
        """Instance of the class named by `chain` (as written in file `path`)."""
        if not chain:
            return None
        entity = self.resolve_chain(path, chain)
        if entity and entity[0] == "sym" and entity[2].kind == CLASS:
            return ("inst", entity[1], entity[2])
        return None

    def resolve_chain(self, path: str, chain):
        entity = self.global_name(path, chain[0])
        for attr in chain[1:]:
            if entity is None:
                return None
            entity = self.member(entity, attr)
        return entity

    # --- references

    def enclosing_class(self, path: str, qual: str):
        symbol = self.symbols.get((path, qual))
        while symbol is not None and symbol.kind != CLASS:
            symbol = self.symbols.get((path, symbol.parent)) if symbol.parent else None
        return symbol

    def resolve(self, path: str, ref: Ref):
        """-> (path, Symbol, guess) or None."""
        klass = self.enclosing_class(path, ref.source) if ref.mode in ("self", "super") else None
        entity, rest, may_guess = None, ref.chain, False
        if ref.mode == "global":
            entity, rest = self.global_name(path, ref.chain[0]), ref.chain[1:]
        elif ref.mode == "self":
            entity = ("inst", path, klass) if klass else None
            may_guess = len(ref.chain) >= 2
        elif ref.mode == "super":
            rest = ref.chain[1:]
            if klass:
                for base in self.base_classes(path, klass):
                    entity = self.member(base, ref.chain[0])
                    if entity:
                        break
        elif ref.mode == "typed":
            entity = self.typed(path, ref.type_chain)
        else:
            may_guess = True
        best = entity if entity and entity[0] == "sym" else None
        for attr in rest:
            if entity is None:
                break
            entity = self.member(entity, attr)
            if entity and entity[0] == "sym":
                best = entity
        if best is not None:
            return best[1], best[2], False
        if may_guess and ref.call:
            name = ref.chain[-1]
            found = self.methods.get(name, [])
            if len(found) == 1 and len(name) >= 4 and not name.startswith("__") and name not in COMMON_METHODS:
                return found[0][0], found[0][1], True
        return None

    def links(self) -> list:
        result = []
        for path, info in self.files.items():
            for record in info.imports:
                module = self.absolute(record.module, record.level, path)
                target = None
                if record.name and record.name != "*":
                    target = self.module_file(f"{module}.{record.name}" if module else record.name, path)
                    if target and f"{module}.{record.name}".strip(".") not in self.suffixes:
                        target = None
                target = target or self.module_file(module, path)
                if target and target != path:
                    result.append(Link(path, target, IMPORT, record.line))
            for symbol in info.symbols:
                if symbol.kind == CLASS:
                    for _, base_path, base in self.base_classes(path, symbol):
                        result.append(Link(symbol_id(path, symbol.qual), symbol_id(base_path, base.qual), INHERIT,
                                           symbol.start))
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
