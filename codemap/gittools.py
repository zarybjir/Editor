"""Git for a non-programmer: what changed, take a file back, send the changes, get news."""
from __future__ import annotations

import os
import shutil
import subprocess

from . import history, textio

TIMEOUT = 120


class GitError(Exception):
    pass


def available() -> bool:
    return shutil.which("git") is not None


def is_repo(root: str) -> bool:
    return available() and os.path.exists(os.path.join(root, ".git"))


def run(root: str, *args: str, check: bool = True, timeout: int = TIMEOUT) -> str:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        done = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=root, env=env, capture_output=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        raise GitError("Git neodpověděl včas. Zkontrolujte připojení k internetu a přihlášení ke GitHubu.")
    except OSError as error:
        raise GitError(f"Git se nepodařilo spustit: {error}")
    output = done.stdout.decode("utf-8", errors="replace")
    if check and done.returncode != 0:
        raise GitError(explain(done.stderr.decode("utf-8", errors="replace") or output))
    return output


HINTS = [
    ("please tell me who you are", "Git nemá nastavené jméno a e-mail autora. Jednorázově se nastaví v příkazovém "
                                   "řádku: git config --global user.name \"Jméno\" a git config --global "
                                   "user.email \"e-mail\"."),
    ("authentication failed", "Přihlášení ke GitHubu se nezdařilo."),
    ("could not read username", "Git nemá uložené přihlášení ke GitHubu. Stačí se jednou přihlásit přes GitHub "
                                "Desktop nebo příkazem git push v příkazovém řádku."),
    ("permission denied", "GitHub přístup odmítl (chybí oprávnění k repozitáři)."),
    ("non-fast-forward", "Na GitHubu jsou novější změny. Nejdřív je potřeba stáhnout novinky."),
    ("fetch first", "Na GitHubu jsou novější změny. Nejdřív je potřeba stáhnout novinky."),
    ("not possible to fast-forward", "Novinky nejde stáhnout automaticky: místní a vzdálené změny se rozcházejí."),
    ("would be overwritten", "Novinky by přepsaly neodeslané místní změny. Nejdřív je potřeba změny odeslat "
                             "nebo vrátit."),
    ("could not resolve host", "Nepodařilo se připojit ke GitHubu (internet nebo firemní síť)."),
    ("unable to access", "Nepodařilo se připojit ke GitHubu (internet nebo firemní síť)."),
    ("no upstream", "Větev zatím není na GitHubu."),
    ("nothing to commit", "Nejsou žádné změny k odeslání."),
    ("conflict", "Změny se dostaly do konfliktu se změnami na GitHubu."),
]


def explain(message: str) -> str:
    """Typical git errors in plain words; the original text follows."""
    text = message.strip()
    lowered = text.lower()
    for needle, plain in HINTS:
        if needle in lowered:
            return f"{plain}\n\n{text}"
    return text or "Git ohlásil chybu."


STATUS_TEXT = {"M": "změněno", "A": "nový soubor", "D": "smazáno", "R": "přejmenováno", "?": "nový soubor",
               "U": "konflikt", "C": "zkopírováno", "T": "změněn typ"}


def status(root: str) -> dict:
    if not available():
        return {"available": False, "repo": False, "files": []}
    if not is_repo(root):
        return {"available": True, "repo": False, "files": []}
    raw = run(root, "status", "--porcelain=v1", "-b", "-z", "--untracked-files=all")
    parts = raw.split("\0")
    result = {"available": True, "repo": True, "branch": "", "ahead": 0, "behind": 0, "upstream": False,
              "files": []}
    index = 0
    while index < len(parts):
        item = parts[index]
        index += 1
        if not item:
            continue
        if item.startswith("## "):
            head = item[3:]
            result["branch"] = head.split("...")[0].replace("No commits yet on ", "")
            result["upstream"] = "..." in head
            if "[" in head:
                for piece in head[head.index("[") + 1: head.rindex("]")].split(","):
                    kind, _, count = piece.strip().partition(" ")
                    if kind in ("ahead", "behind") and count.isdigit():
                        result[kind] = int(count)
            continue
        code, path = item[:2], item[3:]
        if code[0] in "RC":
            index += 1          # the original name follows
        letter = "?" if code == "??" else (code[1] if code[1] != " " else code[0])
        if "U" in code:
            letter = "U"
        result["files"].append({"path": path, "code": letter, "status": STATUS_TEXT.get(letter, "změněno"),
                                "untracked": code == "??"})
    return result


def head_text(root: str, path: str) -> str:
    """Content of the file in the last committed version ("" for a new file)."""
    try:
        done = subprocess.run(["git", "show", f"HEAD:{path}"], cwd=root, capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if done.returncode != 0:
        return ""
    try:
        return textio.decode(done.stdout).text
    except textio.NotText:
        return ""


def diff(root: str, path: str) -> list:
    absolute = os.path.join(root, path)
    try:
        current = textio.read(absolute).text if os.path.isfile(absolute) else ""
    except (textio.NotText, OSError):
        return []
    return history.diff_lines(head_text(root, path), current)


def revert(root: str, path: str) -> None:
    listed = {item["path"]: item for item in status(root)["files"]}
    item = listed.get(path)
    if item is None:
        raise GitError("Soubor nemá žádné neodeslané změny.")
    if item["untracked"]:
        raise GitError("Nový soubor není v poslední verzi, není k čemu se vrátit.")
    absolute = os.path.join(root, path)
    if os.path.isfile(absolute):
        try:
            before = textio.read(absolute).text
            history.record(root, path, before, head_text(root, path), "Návrat k poslední odeslané verzi")
        except (textio.NotText, OSError):
            pass
    run(root, "checkout", "HEAD", "--", path)


def send(root: str, message: str) -> str:
    message = " ".join((message or "").split()) or "Úpravy v editoru Mapa kódu"
    state = status(root)
    if state["files"]:
        run(root, "add", "-A")
        run(root, "commit", "-m", message)
    elif not state["ahead"] and state["upstream"]:
        raise GitError("Nejsou žádné změny k odeslání.")
    if state["upstream"]:
        run(root, "push")
    else:
        run(root, "push", "-u", "origin", "HEAD")
    return "Změny jsou odeslané na GitHub."


def pull(root: str) -> str:
    output = run(root, "pull", "--ff-only")
    if "Already up to date" in output:
        return "Projekt je aktuální, na GitHubu nejsou žádné novinky."
    return "Novinky z GitHubu jsou stažené."
