"""File types: which files are code, which are plain text and which are left out."""
from __future__ import annotations

import os

# extension -> language analysed for classes and functions
CODE = {
    ".py": "python", ".pyw": "python",
    ".kt": "kotlin", ".kts": "kotlin",
    ".java": "java",
    ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript",
    ".html": "html", ".htm": "html",
    ".cs": "csharp", ".go": "go", ".rs": "rust", ".swift": "swift",
}

# extension -> text file shown on the map as one piece (editable, no inner structure)
TEXT = {
    ".md": "markdown", ".txt": "text", ".rst": "text",
    ".json": "json", ".yml": "yaml", ".yaml": "yaml", ".toml": "toml", ".ini": "ini", ".cfg": "ini",
    ".xml": "xml", ".css": "css", ".scss": "css", ".svg": "xml",
    ".bat": "batch", ".cmd": "batch", ".sh": "shell", ".ps1": "shell",
    ".gradle": "text", ".properties": "ini", ".sql": "sql", ".csv": "text", ".qss": "css",
    ".c": "text", ".h": "text", ".cpp": "text", ".hpp": "text", ".dart": "text", ".php": "text", ".rb": "text",
}

TEXT_NAMES = {".gitignore": "text", "dockerfile": "text", "makefile": "text", "requirements.txt": "text",
              "license": "text", ".editorconfig": "ini", ".gitattributes": "text"}

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "env", "build", "dist", ".gradle", ".idea",
             ".vscode", ".pytest_cache", ".mypy_cache", ".ruff_cache", "target", "out", ".next", ".kotlin",
             ".mapa-kodu"}

MAX_BYTES = 2_000_000

LANGUAGE_NAMES = {
    "python": "Python", "kotlin": "Kotlin", "java": "Java", "javascript": "JavaScript", "typescript": "TypeScript",
    "html": "HTML", "csharp": "C#", "go": "Go", "rust": "Rust", "swift": "Swift", "markdown": "Markdown",
    "json": "JSON", "yaml": "YAML", "toml": "TOML", "ini": "nastavení", "xml": "XML", "css": "CSS",
    "batch": "dávkový soubor", "shell": "skript", "sql": "SQL", "text": "text",
}


def language_of(path: str) -> str:
    """Language of a file by its name, "" = not shown on the map."""
    name = os.path.basename(path).lower()
    ext = os.path.splitext(name)[1]
    if ext in CODE:
        return CODE[ext]
    if ext in TEXT:
        return TEXT[ext]
    return TEXT_NAMES.get(name, "")


def is_code(lang: str) -> bool:
    return lang in set(CODE.values())
