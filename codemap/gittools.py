"""Git for a non-programmer: what changed, take a file back, send the changes, get news.

Sending and getting news never leave the project half way: when the changes of a colleague cannot be joined
with the local ones automatically, the state before the attempt is restored and the reason is said in plain
words. Nothing here opens an editor or waits for an answer in a terminal."""
from __future__ import annotations

import os
import shutil
import subprocess

from . import history, textio

TIMEOUT = 120
FETCH_TIMEOUT = 60          # the question "is there news" must not block the page for two minutes
PUSH_ATTEMPTS = 3           # somebody else may send between our fetch and push
LISTED_FILES = 3            # files named in one sentence; the rest is given by count

SENT = "Změny jsou odeslané na GitHub."
UP_TO_DATE = "Projekt je aktuální, na GitHubu nejsou žádné novinky."
NOTHING_TO_SEND = "Nejsou žádné změny k odeslání."
NO_UPSTREAM = "Větev zatím není na GitHubu"
UNFINISHED = ("V projektu je rozpracované spojování změn z příkazového řádku (rebase nebo merge). "
              "Jeho dokončení je práce pro programátora nebo asistenta.")
STASH_LABEL = "Mapa kódu: místní úpravy před stažením novinek"


class GitError(Exception):
    """A step of git that did not pass, in plain Czech. `kind` is "conflict" when both sides changed the same
    place (`files` then names the files), otherwise ""."""

    def __init__(self, message: str, kind: str = "", files=()):
        super().__init__(message)
        self.kind = kind
        self.files = list(files)


def available() -> bool:
    return shutil.which("git") is not None


def is_repo(root: str) -> bool:
    return available() and os.path.exists(os.path.join(root, ".git"))


def _call(root: str, *args: str, timeout: int = TIMEOUT) -> tuple:
    """(exit code, stdout, stderr) of one git command that can neither prompt nor open an editor."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C", GIT_EDITOR="true", GIT_SEQUENCE_EDITOR="true",
               GIT_MERGE_AUTOEDIT="no")
    command = ["git", "-c", "core.quotepath=off", "-c", "core.editor=true", *args]
    try:
        done = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise GitError("Git neodpověděl včas. Zkontrolujte připojení k internetu a přihlášení ke GitHubu.")
    except OSError as error:
        raise GitError(f"Git se nepodařilo spustit: {error}")
    return (done.returncode, done.stdout.decode("utf-8", errors="replace"),
            done.stderr.decode("utf-8", errors="replace"))


def run(root: str, *args: str, check: bool = True, timeout: int = TIMEOUT) -> str:
    code, output, errors = _call(root, *args, timeout=timeout)
    if check and code != 0:
        raise GitError(explain(errors or output))
    return output


HINTS = [
    ("please tell me who you are", "Git nemá nastavené jméno a e-mail autora. Jednorázově se nastaví v příkazovém "
                                   "řádku: git config --global user.name \"Jméno\" a git config --global "
                                   "user.email \"e-mail\"."),
    ("authentication failed", "Přihlášení ke GitHubu se nezdařilo."),
    ("could not read username", "Git nemá uložené přihlášení ke GitHubu. Stačí se jednou přihlásit přes GitHub "
                                "Desktop nebo příkazem git push v příkazovém řádku."),
    ("permission denied (publickey", "GitHub přístup odmítl (chybí oprávnění k repozitáři)."),
    ("denied to ", "GitHub přístup odmítl (chybí oprávnění k repozitáři)."),
    ("unable to create file", "Git nemohl přepsat soubor projektu. Soubor může být otevřený v jiném programu."),
    ("unable to unlink", "Git nemohl přepsat soubor projektu. Soubor může být otevřený v jiném programu."),
    ("permission denied", "GitHub přístup odmítl (chybí oprávnění k repozitáři)."),
    ("non-fast-forward", "Na GitHubu jsou novější změny. Nejdřív je potřeba stáhnout novinky."),
    ("fetch first", "Na GitHubu jsou novější změny. Nejdřív je potřeba stáhnout novinky."),
    ("not possible to fast-forward", "Novinky nejde stáhnout automaticky: místní a vzdálené změny se rozcházejí."),
    ("would be overwritten", "Novinky by přepsaly neodeslané místní změny. Nejdřív je potřeba změny odeslat "
                             "nebo vrátit."),
    ("could not resolve host", "Nepodařilo se připojit ke GitHubu (internet nebo firemní síť)."),
    ("unable to access", "Nepodařilo se připojit ke GitHubu (internet nebo firemní síť)."),
    ("does not appear to be a git repository", "Projekt nemá nastavenou adresu repozitáře na GitHubu, nebo na ní "
                                               "repozitář není."),
    ("could not read from remote repository", "Nepodařilo se připojit k repozitáři na GitHubu (adresa, síť nebo "
                                              "oprávnění)."),
    ("no tracking information", NO_UPSTREAM + "."),
    ("no upstream", NO_UPSTREAM + "."),
    ("index.lock", "S repozitářem právě pracuje jiný program (zámek .git/index.lock). Akci lze po chvíli zopakovat."),
    ("nothing to commit", NOTHING_TO_SEND),
    ("conflict", "Změny se dostaly do konfliktu se změnami na GitHubu."),
]


def _plain(message: str) -> tuple:
    """(plain Czech sentence or "", the original text of git)."""
    text = message.strip()
    lowered = text.lower()
    for needle, plain in HINTS:
        if needle in lowered:
            return plain, text
    return "", text


def explain(message: str) -> str:
    """Typical git errors in plain words; the original text follows."""
    plain, text = _plain(message)
    if plain:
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


# --- the local branch against GitHub ----------------------------------------------------------------------------

def _rev(root: str, name: str) -> str:
    code, output, _ = _call(root, "rev-parse", "--verify", "--quiet", name)
    return output.strip() if code == 0 else ""


def upstream(root: str) -> str:
    """Name of the branch on the remote that the local branch follows ("origin/main"), "" when there is none."""
    code, output, _ = _call(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    return output.strip() if code == 0 else ""


def _counts(root: str) -> tuple:
    """(local commits the remote lacks, commits of the remote the local branch lacks), as of the last fetch."""
    code, output, _ = _call(root, "rev-list", "--left-right", "--count", "HEAD...@{u}")
    parts = output.split()
    if code != 0 or len(parts) != 2 or not all(part.isdigit() for part in parts):
        return 0, 0
    return int(parts[0]), int(parts[1])


def _lines(text: str) -> list:
    return [line for line in text.split("\n") if line.strip()]


def _unmerged(root: str) -> list:
    return _lines(_call(root, "diff", "--name-only", "--diff-filter=U")[1])


def _joining(root: str) -> bool:
    """A rebase or a merge is under way (started here or in a terminal)."""
    for name in ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD"):
        path = _call(root, "rev-parse", "--git-path", name)[1].strip()
        if path and os.path.exists(os.path.join(root, path)):
            return True
    return False


def _refuse_unfinished(root: str) -> None:
    if _joining(root) or _unmerged(root):
        raise GitError(UNFINISHED)


def plural(count: int, one: str, few: str, many: str) -> str:
    """Czech count with its noun: 1 změna, 2 změny, 5 změn."""
    if count == 1:
        return f"{count} {one}"
    if 2 <= count <= 4:
        return f"{count} {few}"
    return f"{count} {many}"


def _named(files: list) -> str:
    if not files:
        return ""
    shown = ", ".join(files[:LISTED_FILES])
    rest = len(files) - LISTED_FILES
    if rest > 0:
        shown += " a " + plural(rest, "další", "další", "dalších")
    return " (%s %s)" % ("soubor" if len(files) == 1 else "soubory", shown)


def conflict_message(files: list, outcome: str) -> str:
    return ("Kolega mezitím změnil stejné místo%s. Místní změny zůstaly v tomto počítači, nic se neztratilo; %s. "
            "Spojení obou úprav je práce pro programátora nebo asistenta." % (_named(files), outcome))


def _identity(root: str) -> list:
    """A stash is a commit, so git wants an author even for it; the stash never leaves this computer."""
    if _call(root, "config", "user.name")[1].strip() and _call(root, "config", "user.email")[1].strip():
        return []
    return ["-c", "user.name=Mapa kódu", "-c", "user.email=mapa-kodu@localhost"]


def _dirty(root: str) -> bool:
    return bool(_call(root, "status", "--porcelain", "--untracked-files=no")[1].strip())


def _stash(root: str) -> str:
    """Puts uncommitted edits of tracked files aside; returns the id of the stash ("" = nothing was put aside)."""
    if not _dirty(root):
        return ""
    before = _rev(root, "refs/stash")
    run(root, *_identity(root), "stash", "push", "--quiet", "-m", STASH_LABEL)
    after = _rev(root, "refs/stash")
    return after if after != before else ""


def _restore(root: str, before: str, stashed: str) -> None:
    """Back to the commit and the files as they were before the attempt to join the changes."""
    if _joining(root):
        if _call(root, "rebase", "--abort")[0] != 0:
            _call(root, "merge", "--abort")
    if stashed and _rev(root, "refs/stash") != stashed:
        # the edits are not where they were put aside, so nothing may be thrown away now
        raise GitError("Novinky se nepodařilo spojit s místními úpravami a původní stav se nepodařilo obnovit "
                       "automaticky. Obnovení je práce pro programátora nebo asistenta (git status, git stash list).")
    # safe: the tree was clean when the attempt started, or its edits are in the stash checked above
    if _rev(root, "HEAD") != before or _dirty(root):
        run(root, "reset", "--hard", "--quiet", before)
    if stashed:
        code, _, errors = _call(root, *_identity(root), "stash", "pop", "--quiet", "--index")
        if code != 0:
            code, _, errors = _call(root, *_identity(root), "stash", "pop", "--quiet")
        if code != 0:
            raise GitError("Místní úpravy se nepodařilo vrátit do souborů. Jsou uložené v odkladu gitu (git stash); "
                           "jejich obnovení je práce pro programátora nebo asistenta.\n\n" + errors.strip())


def _integrate(root: str, outcome: str) -> int:
    """Joins the fetched news with the local branch: unsent commits are replayed on top of the news, uncommitted
    edits are put aside and returned. Returns the number of commits that arrived. When the two sides cannot be
    joined, the state before is restored and GitError says which files both sides changed."""
    ahead, behind = _counts(root)
    if not behind:
        return 0
    before = _rev(root, "HEAD")
    stashed = _stash(root)
    if ahead:
        code, output, errors = _call(root, "rebase", "@{u}")
    else:
        code, output, errors = _call(root, "merge", "--ff-only", "--quiet", "@{u}")
    if code == 0 and stashed:
        code, output, errors = _call(root, *_identity(root), "stash", "pop", "--quiet")
    if code == 0:
        return behind
    files = _unmerged(root)
    _restore(root, before, stashed)
    if files:
        raise GitError(conflict_message(files, outcome), kind="conflict", files=files)
    raise GitError(explain(errors or output))


def send(root: str, message: str) -> str:
    """Commits everything, joins the commits with what colleagues sent meanwhile and pushes. Files of the project
    can change on the way (news of colleagues), so the caller reloads the project afterwards."""
    message = " ".join((message or "").split()) or "Úpravy v editoru Mapa kódu"
    state = status(root)
    _refuse_unfinished(root)
    target = upstream(root)
    if state["files"]:
        run(root, "add", "-A")
        run(root, "commit", "-m", message)
    elif target and not state["ahead"]:
        raise GitError(NOTHING_TO_SEND)
    if not target:
        run(root, "push", "-u", "origin", "HEAD")
        return SENT
    arrived = 0
    for attempt in range(PUSH_ATTEMPTS):
        run(root, "fetch", "--quiet")
        arrived += _integrate(root, "na GitHub odeslané nejsou")
        code, output, errors = _call(root, "push")
        if code == 0:
            break
        raced = "fetch first" in errors or "non-fast-forward" in errors
        if not raced or attempt == PUSH_ATTEMPTS - 1:
            raise GitError(explain(errors or output))
    if arrived:
        return "%s Mezitím přibyly změny kolegů (%d), jsou stažené." % (SENT, arrived)
    return SENT


def pull(root: str) -> str:
    """Gets the news. Unsent commits and uncommitted edits stay; when they cannot be joined with the news,
    nothing changes and GitError says why."""
    _refuse_unfinished(root)
    if not upstream(root):
        raise GitError(NO_UPSTREAM + ", není odkud stahovat novinky.")
    run(root, "fetch", "--quiet")
    arrived = _integrate(root, "novinky stažené nejsou")
    if not arrived:
        return UP_TO_DATE
    return "Novinky z GitHubu jsou stažené (%s)." % plural(arrived, "změna", "změny", "změn")


# --- lists of commits -------------------------------------------------------------------------------------------

RECORD, FIELD = "\x1e", "\x1f"


def _commits(root: str, revisions: str, limit: int) -> list:
    """Commits of a range, newest first: {"id", "author", "time", "subject", "files"}."""
    layout = "--format=%x1e%H%x1f%an%x1f%at%x1f%s%x1f"
    # -m lists the files of a merge too (against each parent); only the first listing of a commit is kept
    code, output, _ = _call(root, "log", "-m", "--name-only", layout, "-n", str(max(0, int(limit))), revisions, "--")
    if code != 0:
        return []
    found, seen = [], set()
    for record in output.split(RECORD)[1:]:
        parts = record.split(FIELD)
        if len(parts) < 5 or parts[0] in seen:
            continue
        seen.add(parts[0])
        found.append({"id": parts[0], "author": parts[1], "time": int(parts[2]) if parts[2].isdigit() else 0,
                      "subject": parts[3], "files": _lines(parts[4])})
    return found


def _would_conflict(root: str):
    """Files in which the news and the local changes (unsent commits and edits of files git knows) change the
    same place, found by joining the two sides in memory; nothing in the project changes. None when this git
    cannot tell (older than 2.38). Sending replays the local commits one by one, so with several unsent commits
    touching the same lines the real result can differ."""
    mine = "HEAD"
    if _dirty(root):
        code, output, _ = _call(root, *_identity(root), "stash", "create")
        if code != 0 or not output.strip():
            return None
        mine = output.strip()
    code, output, _ = _call(root, "merge-tree", "--write-tree", "--name-only", "--no-messages", mine, "@{u}")
    if code == 0:
        return []
    if code == 1:
        return _lines(output)[1:]           # the first line is the id of the joined tree
    return None


def incoming(root: str, limit: int = 50) -> dict:
    """What GitHub has and the local branch lacks, after a fetch; nothing is merged.

    {"count": n, "commits": [{"id", "author", "time", "subject", "files"}], "overlap": [paths],
    "conflicts": [paths] or None}: `count` is the full number (the list holds at most `limit`), `overlap` are
    the files changed both there and here (in unsent commits or in edits not committed yet), `conflicts` those
    of them where both sides changed the same place (None = this git cannot tell). When it cannot be found out:
    {"count": 0, "commits": [], "overlap": [], "conflicts": [], "error": Czech sentence}."""
    empty = {"count": 0, "commits": [], "overlap": [], "conflicts": []}
    if not available():
        return dict(empty, error="V počítači není nainstalovaný git, novinky kolegů nejde zjistit.")
    if not is_repo(root):
        return dict(empty, error="Projekt není v gitu, novinky kolegů nejde zjistit.")
    try:
        if not upstream(root):
            return dict(empty, error=NO_UPSTREAM + ", novinky kolegů nejde zjistit.")
        code, output, errors = _call(root, "fetch", "--quiet", timeout=FETCH_TIMEOUT)
        if code != 0:
            plain, raw = _plain(errors or output)
            return dict(empty, error=plain or "Novinky z GitHubu se nepodařilo zjistit.", detail=raw)
        count = _counts(root)[1]
        if not count:
            return empty
        theirs = set(_lines(_call(root, "diff", "--name-only", "HEAD...@{u}")[1]))
        ours = set(_lines(_call(root, "diff", "--name-only", "@{u}...HEAD")[1]))
        ours.update(item["path"] for item in status(root)["files"])
        return {"count": count, "commits": _commits(root, "HEAD..@{u}", limit), "overlap": sorted(theirs & ours),
                "conflicts": _would_conflict(root)}
    except GitError as error:
        return dict(empty, error=str(error).split("\n")[0])


def log(root: str, limit: int = 20) -> list:
    """The last commits of the local branch, newest first: {"id", "author", "time", "subject", "files", "unsent"}.
    `unsent` = the commit is not on GitHub (in no branch of the remote as known after the last fetch)."""
    if not is_repo(root):
        return []
    try:
        found = _commits(root, "HEAD", limit)
        unsent = set(_lines(_call(root, "rev-list", "-n", "1000", "HEAD", "--not", "--remotes")[1]))
    except GitError:
        return []
    for item in found:
        item["unsent"] = item["id"] in unsent
    return found
