"""Reading and writing text files so that an edit changes only what the user changed
(encoding, byte order mark and line endings stay as they were)."""
from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass


class NotText(Exception):
    pass


@dataclass
class TextFile:
    text: str            # line endings normalised to "\n"
    encoding: str        # "utf-8" | "utf-8-sig" | "utf-16" | "cp1250"
    eol: str             # "\n" | "\r\n"
    digest: str          # hash of the bytes on disk

    @property
    def lines(self) -> list:
        return self.text.split("\n")


def digest_of(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def decode(data: bytes) -> TextFile:
    if data.startswith(b"\xef\xbb\xbf"):
        encoding, raw = "utf-8-sig", data[3:].decode("utf-8", errors="replace")
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding, raw = "utf-16", data.decode("utf-16", errors="replace")
    else:
        if b"\x00" in data[:8192]:
            raise NotText("binary file")
        try:
            encoding, raw = "utf-8", data.decode("utf-8")
        except UnicodeDecodeError:
            encoding, raw = "cp1250", data.decode("cp1250", errors="replace")
    eol = "\r\n" if "\r\n" in raw else "\n"
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    return TextFile(text, encoding, eol, digest_of(data))


def read(path: str) -> TextFile:
    with open(path, "rb") as handle:
        return decode(handle.read())


def encode(text: str, encoding: str, eol: str) -> bytes:
    raw = text.replace("\r\n", "\n").replace("\r", "\n")
    if eol != "\n":
        raw = raw.replace("\n", eol)
    return raw.encode(encoding, errors="replace")


def write_bytes(path: str, data: bytes) -> None:
    """Atomic write: a temporary file in the same folder, then replace."""
    folder = os.path.dirname(path) or "."
    handle, temp = tempfile.mkstemp(prefix=".~mapa_", dir=folder)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        try:
            os.chmod(temp, os.stat(path).st_mode & 0o7777)
        except OSError:
            pass
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def write(path: str, text: str, encoding: str, eol: str) -> str:
    data = encode(text, encoding, eol)
    write_bytes(path, data)
    return digest_of(data)
