"""Sending and getting news between two colleagues: a bare repository stands for GitHub, two clones for two
computers. The point of every case: after any failure the clone is exactly as it was before."""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from codemap import gittools

CONF = "".join("LINE_%02d = %d\n" % (number, number) for number in range(1, 21))
OTHER = "other = 1\n"
MARKERS = ("<<<<<<<", "=======", ">>>>>>>")


@unittest.skipUnless(gittools.available(), "git is not installed")
class TwoClones(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="codemap_git_")
        self.addCleanup(shutil.rmtree, self.temp, ignore_errors=True)
        blank = os.path.join(self.temp, "gitconfig")
        open(blank, "w").close()
        # the settings of the machine that runs the tests (signing, hooks, pull.rebase) must not decide the result
        patch = mock.patch.dict(os.environ, {"MAPA_KODU_HOME": os.path.join(self.temp, "home"),
                                             "GIT_CONFIG_GLOBAL": blank, "GIT_CONFIG_NOSYSTEM": "1"})
        patch.start()
        self.addCleanup(patch.stop)
        self.remote = os.path.join(self.temp, "remote.git")
        os.makedirs(self.remote)
        gittools.run(self.remote, "init", "-q", "--bare")
        gittools.run(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")
        self.a = self.clone("a", "Alena")
        gittools.run(self.a, "symbolic-ref", "HEAD", "refs/heads/main")
        self.write(self.a, "conf.py", CONF)
        self.write(self.a, "other.py", OTHER)
        gittools.run(self.a, "add", "-A")
        gittools.run(self.a, "commit", "-q", "-m", "start")
        gittools.run(self.a, "push", "-q", "-u", "origin", "main")
        self.b = self.clone("b", "Bohdan")

    def clone(self, name: str, author: str) -> str:
        path = os.path.join(self.temp, name)
        gittools.run(self.temp, "clone", "-q", self.remote, path)
        gittools.run(path, "config", "user.name", author)
        gittools.run(path, "config", "user.email", name + "@example.com")
        return path

    def write(self, root: str, path: str, text: str) -> None:
        with open(os.path.join(root, path), "w", encoding="utf-8", newline="") as out:
            out.write(text)

    def read(self, root: str, path: str) -> str:
        with open(os.path.join(root, path), encoding="utf-8", newline="") as handle:
            return handle.read()

    def edit(self, root: str, path: str, old: str, new: str) -> None:
        text = self.read(root, path)
        self.assertIn(old, text)
        self.write(root, path, text.replace(old, new))

    def commit(self, root: str, message: str) -> None:
        gittools.run(root, "add", "-A")
        gittools.run(root, "commit", "-q", "-m", message)

    def head(self, root: str, name: str = "HEAD") -> str:
        return gittools.run(root, "rev-parse", name).strip()

    def subjects(self, root: str, name: str = "HEAD") -> list:
        return gittools.run(root, "log", "--format=%s", name).split("\n")[:-1]

    def assert_untouched(self, root: str, head: str, files: dict) -> None:
        """The clone has the commit and the files it had before, and no joining is left under way."""
        self.assertEqual(self.head(root), head)
        self.assertFalse(gittools._joining(root))
        self.assertEqual(gittools.run(root, "stash", "list"), "")
        for path, text in files.items():
            now = self.read(root, path)
            self.assertEqual(now, text)
            for marker in MARKERS:
                self.assertNotIn(marker, now)
        self.assertNotIn("U", [item["code"] for item in gittools.status(root)["files"]])

    # --- send ---

    def test_plain_send(self):
        self.edit(self.a, "conf.py", "LINE_01 = 1\n", "LINE_01 = 100\n")
        self.assertEqual(gittools.send(self.a, "limit  100\n"), "Změny jsou odeslané na GitHub.")
        self.assertEqual(self.head(self.remote, "main"), self.head(self.a))
        self.assertEqual(self.subjects(self.remote, "main"), ["limit 100", "start"])
        state = gittools.status(self.a)
        self.assertEqual((state["files"], state["ahead"], state["behind"]), ([], 0, 0))

    def test_send_with_nothing_to_send(self):
        with self.assertRaises(gittools.GitError) as raised:
            gittools.send(self.a, "nic")
        self.assertEqual(str(raised.exception), "Nejsou žádné změny k odeslání.")

    def test_first_send_of_a_branch_without_upstream(self):
        gittools.run(self.a, "checkout", "-q", "-b", "pokus")
        self.write(self.a, "new.py", "x = 1\n")
        self.assertEqual(gittools.send(self.a, "pokus"), "Změny jsou odeslané na GitHub.")
        self.assertEqual(self.head(self.remote, "pokus"), self.head(self.a))
        self.assertEqual(gittools.upstream(self.a), "origin/pokus")

    def test_send_when_behind_without_overlap(self):
        """The dead end of the usability test: the colleague sent first. Both changes end on the remote."""
        self.edit(self.a, "conf.py", "LINE_01 = 1\n", "LINE_01 = 100\n")
        gittools.send(self.a, "alena")
        self.edit(self.b, "other.py", "other = 1", "other = 2")
        self.edit(self.b, "conf.py", "LINE_20 = 20\n", "LINE_20 = 2000\n")     # the same file, another place
        self.write(self.b, "new.py", "x = 1\n")
        message = gittools.send(self.b, "bohdan")
        self.assertEqual(message, "Změny jsou odeslané na GitHub. Mezitím přibyly změny kolegů (1), jsou stažené.")
        self.assertEqual(self.subjects(self.remote, "main"), ["bohdan", "alena", "start"])
        self.assertEqual(self.head(self.remote, "main"), self.head(self.b))
        state = gittools.status(self.b)
        self.assertEqual((state["files"], state["ahead"], state["behind"]), ([], 0, 0))
        text = self.read(self.b, "conf.py")
        self.assertIn("LINE_01 = 100\n", text)
        self.assertIn("LINE_20 = 2000\n", text)
        self.assertEqual(gittools.pull(self.a), "Novinky z GitHubu jsou stažené (1 změna).")
        self.assertEqual(self.read(self.a, "conf.py"), text)
        self.assertEqual(self.read(self.a, "new.py"), "x = 1\n")

    def test_send_with_overlap_keeps_the_local_commit(self):
        self.edit(self.a, "conf.py", "LINE_05 = 5\n", "LINE_05 = 500\n")
        gittools.send(self.a, "alena")
        remote = self.head(self.remote, "main")
        self.edit(self.b, "conf.py", "LINE_05 = 5\n", "LINE_05 = 555\n")
        self.edit(self.b, "other.py", "other = 1", "other = 2")
        mine = {"conf.py": self.read(self.b, "conf.py"), "other.py": self.read(self.b, "other.py")}
        with self.assertRaises(gittools.GitError) as raised:
            gittools.send(self.b, "bohdan")
        error = raised.exception
        self.assertEqual((error.kind, error.files), ("conflict", ["conf.py"]))
        self.assertEqual(str(error), "Kolega mezitím změnil stejné místo (soubor conf.py). Místní změny zůstaly "
                                     "v tomto počítači, nic se neztratilo; na GitHub odeslané nejsou. Spojení obou "
                                     "úprav je práce pro programátora nebo asistenta.")
        self.assertEqual(self.subjects(self.b), ["bohdan", "start"])           # the local commit is kept as it was
        self.assert_untouched(self.b, self.head(self.b), mine)
        self.assertEqual(gittools.status(self.b)["files"], [])
        self.assertEqual(self.head(self.remote, "main"), remote)
        # the same answer every time, never a half-joined state
        head = self.head(self.b)
        for action in (lambda: gittools.pull(self.b), lambda: gittools.send(self.b, "znovu")):
            with self.assertRaises(gittools.GitError) as raised:
                action()
            self.assertEqual(raised.exception.kind, "conflict")
            self.assert_untouched(self.b, head, mine)

    def test_send_when_somebody_sends_between_fetch_and_push(self):
        self.edit(self.b, "other.py", "other = 1", "other = 2")
        real, state = gittools._call, {"raced": False}

        def call(root, *args, **options):
            if args[:1] == ("push",) and root == self.b and not state["raced"]:
                state["raced"] = True
                self.edit(self.a, "conf.py", "LINE_01 = 1\n", "LINE_01 = 100\n")
                gittools.send(self.a, "alena")
            return real(root, *args, **options)

        with mock.patch.object(gittools, "_call", call):
            message = gittools.send(self.b, "bohdan")
        self.assertIn("změny kolegů (1)", message)
        self.assertEqual(self.subjects(self.remote, "main"), ["bohdan", "alena", "start"])

    def test_names_of_many_files(self):
        self.assertEqual(gittools._named(["a.py"]), " (soubor a.py)")
        self.assertEqual(gittools._named(["a.py", "b.py"]), " (soubory a.py, b.py)")
        self.assertEqual(gittools._named(list("abcde")), " (soubory a, b, c a 2 další)")
        self.assertEqual(gittools._named(list("abcdefgh")), " (soubory a, b, c a 5 dalších)")
        self.assertEqual(gittools._named([]), "")

    # --- pull ---

    def test_pull_when_up_to_date(self):
        self.assertEqual(gittools.pull(self.b), "Projekt je aktuální, na GitHubu nejsou žádné novinky.")

    def test_pull_counts_the_news(self):
        for number in (1, 2):
            self.edit(self.a, "other.py", "other = %d" % number, "other = %d" % (number + 1))
            gittools.send(self.a, "krok %d" % number)
        self.assertEqual(gittools.pull(self.b), "Novinky z GitHubu jsou stažené (2 změny).")
        self.assertEqual(self.read(self.b, "other.py"), "other = 3\n")

    def test_pull_with_unsent_commit(self):
        self.edit(self.b, "other.py", "other = 1", "other = 2")
        self.commit(self.b, "bohdan")
        self.edit(self.a, "conf.py", "LINE_01 = 1\n", "LINE_01 = 100\n")
        gittools.send(self.a, "alena")
        self.assertEqual(gittools.pull(self.b), "Novinky z GitHubu jsou stažené (1 změna).")
        self.assertEqual(self.subjects(self.b), ["bohdan", "alena", "start"])
        state = gittools.status(self.b)
        self.assertEqual((state["files"], state["ahead"], state["behind"]), ([], 1, 0))
        self.assertIn("LINE_01 = 100\n", self.read(self.b, "conf.py"))
        self.assertEqual(self.read(self.b, "other.py"), "other = 2\n")
        self.assertEqual(gittools.send(self.b, ""), "Změny jsou odeslané na GitHub.")

    def test_pull_with_unsent_commit_that_overlaps(self):
        self.edit(self.b, "conf.py", "LINE_05 = 5\n", "LINE_05 = 555\n")
        self.commit(self.b, "bohdan")
        head, mine = self.head(self.b), {"conf.py": self.read(self.b, "conf.py")}
        self.edit(self.a, "conf.py", "LINE_05 = 5\n", "LINE_05 = 500\n")
        gittools.send(self.a, "alena")
        with self.assertRaises(gittools.GitError) as raised:
            gittools.pull(self.b)
        self.assertEqual((raised.exception.kind, raised.exception.files), ("conflict", ["conf.py"]))
        self.assertIn("novinky stažené nejsou", str(raised.exception))
        self.assert_untouched(self.b, head, mine)

    def test_pull_with_uncommitted_edits(self):
        self.edit(self.b, "other.py", "other = 1", "other = 2")
        self.edit(self.b, "conf.py", "LINE_20 = 20\n", "LINE_20 = 2000\n")
        self.write(self.b, "notes.txt", "rozpracováno\n")                       # a new file git does not know yet
        self.edit(self.a, "conf.py", "LINE_01 = 1\n", "LINE_01 = 100\n")
        gittools.send(self.a, "alena")
        self.assertEqual(gittools.pull(self.b), "Novinky z GitHubu jsou stažené (1 změna).")
        self.assertEqual(self.head(self.b), self.head(self.remote, "main"))
        text = self.read(self.b, "conf.py")
        self.assertIn("LINE_01 = 100\n", text)
        self.assertIn("LINE_20 = 2000\n", text)
        self.assertEqual(self.read(self.b, "other.py"), "other = 2\n")
        self.assertEqual(self.read(self.b, "notes.txt"), "rozpracováno\n")
        changed = sorted(item["path"] for item in gittools.status(self.b)["files"])
        self.assertEqual(changed, ["conf.py", "notes.txt", "other.py"])          # still edits, not commits
        self.assertEqual(gittools.run(self.b, "stash", "list"), "")

    def test_pull_with_uncommitted_edits_that_overlap(self):
        self.edit(self.b, "conf.py", "LINE_05 = 5\n", "LINE_05 = 555\n")
        self.edit(self.b, "other.py", "other = 1", "other = 2")
        head = self.head(self.b)
        mine = {"conf.py": self.read(self.b, "conf.py"), "other.py": self.read(self.b, "other.py")}
        self.edit(self.a, "conf.py", "LINE_05 = 5\n", "LINE_05 = 500\n")
        gittools.send(self.a, "alena")
        with self.assertRaises(gittools.GitError) as raised:
            gittools.pull(self.b)
        self.assertEqual((raised.exception.kind, raised.exception.files), ("conflict", ["conf.py"]))
        self.assertIn("(soubor conf.py)", str(raised.exception))
        self.assert_untouched(self.b, head, mine)
        changed = sorted(item["path"] for item in gittools.status(self.b)["files"])
        self.assertEqual(changed, ["conf.py", "other.py"])

    def test_pull_with_unsent_commit_and_overlapping_edit(self):
        """The commit joins fine, the edit put aside does not: the commit goes back to where it was too."""
        self.edit(self.b, "other.py", "other = 1", "other = 2")
        self.commit(self.b, "bohdan")
        self.edit(self.b, "conf.py", "LINE_05 = 5\n", "LINE_05 = 555\n")
        head = self.head(self.b)
        mine = {"conf.py": self.read(self.b, "conf.py"), "other.py": self.read(self.b, "other.py")}
        self.edit(self.a, "conf.py", "LINE_05 = 5\n", "LINE_05 = 500\n")
        gittools.send(self.a, "alena")
        with self.assertRaises(gittools.GitError) as raised:
            gittools.pull(self.b)
        self.assertEqual(raised.exception.kind, "conflict")
        self.assert_untouched(self.b, head, mine)
        self.assertEqual([item["path"] for item in gittools.status(self.b)["files"]], ["conf.py"])

    def test_pull_does_not_overwrite_a_new_local_file(self):
        self.write(self.b, "new.py", "mine = 1\n")
        self.edit(self.b, "other.py", "other = 1", "other = 2")
        head = self.head(self.b)
        self.write(self.a, "new.py", "theirs = 1\n")
        gittools.send(self.a, "alena")
        with self.assertRaises(gittools.GitError) as raised:
            gittools.pull(self.b)
        self.assertTrue(str(raised.exception).startswith("Novinky by přepsaly neodeslané místní změny."))
        self.assert_untouched(self.b, head, {"new.py": "mine = 1\n", "other.py": "other = 2\n"})

    def test_pull_without_author_settings(self):
        """Putting edits aside makes a commit inside git; a missing name of the author must not stop the pull."""
        gittools.run(self.b, "config", "--unset", "user.name")
        gittools.run(self.b, "config", "--unset", "user.email")
        self.edit(self.b, "other.py", "other = 1", "other = 2")
        self.edit(self.a, "conf.py", "LINE_01 = 1\n", "LINE_01 = 100\n")
        gittools.send(self.a, "alena")
        with mock.patch.dict(os.environ, {"HOME": self.temp, "XDG_CONFIG_HOME": self.temp}):
            for name in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL", "EMAIL"):
                os.environ.pop(name, None)
            gittools.run(self.b, "config", "user.useConfigOnly", "true")     # no guessing from the login name
            self.assertEqual(gittools.pull(self.b), "Novinky z GitHubu jsou stažené (1 změna).")
        self.assertEqual(self.read(self.b, "other.py"), "other = 2\n")

    def test_unfinished_rebase_from_a_terminal_is_not_touched(self):
        self.edit(self.b, "conf.py", "LINE_05 = 5\n", "LINE_05 = 555\n")
        self.commit(self.b, "bohdan")
        self.edit(self.a, "conf.py", "LINE_05 = 5\n", "LINE_05 = 500\n")
        gittools.send(self.a, "alena")
        gittools.run(self.b, "fetch", "-q")
        gittools.run(self.b, "rebase", "origin/main", check=False)
        self.assertTrue(gittools._joining(self.b))
        for action in (lambda: gittools.pull(self.b), lambda: gittools.send(self.b, "x")):
            with self.assertRaises(gittools.GitError) as raised:
                action()
            self.assertIn("rozpracované spojování změn", str(raised.exception))
        self.assertTrue(gittools._joining(self.b))

    def test_pull_without_upstream(self):
        gittools.run(self.b, "checkout", "-q", "-b", "pokus")
        with self.assertRaises(gittools.GitError) as raised:
            gittools.pull(self.b)
        self.assertEqual(str(raised.exception), "Větev zatím není na GitHubu, není odkud stahovat novinky.")

    # --- incoming, log ---

    def test_incoming(self):
        self.assertEqual(gittools.incoming(self.b), {"count": 0, "commits": [], "overlap": [], "conflicts": []})
        started = int(time.time())
        self.edit(self.a, "conf.py", "LINE_01 = 1\n", "LINE_01 = 100\n")
        gittools.send(self.a, "limit 100")
        self.edit(self.a, "other.py", "other = 1", "other = 2")
        self.write(self.a, "příloha č. 1.txt", "text\n")
        gittools.send(self.a, "druhá změna")
        head = self.head(self.b)
        self.edit(self.b, "other.py", "other = 1", "other = 5")                 # not committed, the same file
        found = gittools.incoming(self.b)
        self.assertEqual(found["count"], 2)
        self.assertEqual([item["subject"] for item in found["commits"]], ["druhá změna", "limit 100"])
        first = found["commits"][0]
        self.assertEqual(first["author"], "Alena")
        self.assertEqual(first["files"], ["other.py", "příloha č. 1.txt"])
        self.assertEqual(first["id"], self.head(self.a))
        self.assertIsInstance(first["time"], int)
        self.assertLessEqual(abs(first["time"] - started), 120)
        self.assertEqual(found["commits"][1]["files"], ["conf.py"])
        self.assertEqual(found["overlap"], ["other.py"])
        self.assertIn(found["conflicts"], (["other.py"], None))                 # None: a git older than 2.38
        self.assertNotIn("error", found)
        self.assertEqual(self.head(self.b), head)                               # nothing was merged
        self.assertEqual(self.read(self.b, "other.py"), "other = 5\n")
        self.assertEqual(gittools.incoming(self.b, limit=1)["count"], 2)
        self.assertEqual(len(gittools.incoming(self.b, limit=1)["commits"]), 1)

    def test_incoming_names_overlap_with_unsent_commits(self):
        self.edit(self.b, "conf.py", "LINE_20 = 20\n", "LINE_20 = 2000\n")
        self.commit(self.b, "bohdan")
        self.edit(self.a, "conf.py", "LINE_01 = 1\n", "LINE_01 = 100\n")
        gittools.send(self.a, "alena")
        found = gittools.incoming(self.b)
        self.assertEqual(found["overlap"], ["conf.py"])
        self.assertIn(found["conflicts"], ([], None))            # the same file, another place: it can be joined

    def test_incoming_foretells_what_send_and_pull_then_do(self):
        self.edit(self.a, "conf.py", "LINE_05 = 5\n", "LINE_05 = 500\n")
        self.edit(self.a, "other.py", "other = 1", "other = 2")
        gittools.send(self.a, "alena")
        self.edit(self.b, "conf.py", "LINE_05 = 5\n", "LINE_05 = 555\n")
        self.commit(self.b, "bohdan")
        self.edit(self.b, "other.py", "other = 1", "other = 3")           # not committed
        head, status = self.head(self.b), gittools.status(self.b)
        found = gittools.incoming(self.b)
        self.assertEqual(found["overlap"], ["conf.py", "other.py"])
        if found["conflicts"] is not None:
            self.assertEqual(found["conflicts"], ["conf.py", "other.py"])
        self.assertEqual((self.head(self.b), gittools.status(self.b)["files"]), (head, status["files"]))
        self.assertEqual(gittools.run(self.b, "stash", "list"), "")
        with self.assertRaises(gittools.GitError) as raised:
            gittools.pull(self.b)
        self.assertEqual(raised.exception.kind, "conflict")

    def test_older_git_cannot_foretell_conflicts(self):
        self.edit(self.a, "conf.py", "LINE_05 = 5\n", "LINE_05 = 500\n")
        gittools.send(self.a, "alena")
        self.edit(self.b, "conf.py", "LINE_05 = 5\n", "LINE_05 = 555\n")
        real = gittools._call

        def call(root, *args, **options):
            if args[:1] == ("merge-tree",):
                return 129, "", "usage: git merge-tree <base-tree> <branch1> <branch2>"
            return real(root, *args, **options)

        with mock.patch.object(gittools, "_call", call):
            found = gittools.incoming(self.b)
        self.assertEqual((found["count"], found["overlap"], found["conflicts"]), (1, ["conf.py"], None))

    def test_send_without_a_remote_says_why(self):
        alone = os.path.join(self.temp, "alone")
        os.makedirs(alone)
        gittools.run(alone, "init", "-q")
        gittools.run(alone, "config", "user.name", "Cyril")
        gittools.run(alone, "config", "user.email", "c@example.com")
        self.write(alone, "a.py", "x = 1\n")
        with self.assertRaises(gittools.GitError) as raised:
            gittools.send(alone, "první")
        self.assertTrue(str(raised.exception).startswith("Projekt nemá nastavenou adresu repozitáře na GitHubu"))
        self.assertEqual(gittools.status(alone)["files"], [])              # the commit itself was made
        self.assertEqual(gittools.incoming(alone)["error"], "Větev zatím není na GitHubu, novinky kolegů nejde "
                                                            "zjistit.")
        self.assertEqual([row["unsent"] for row in gittools.log(alone)], [True])

    def test_incoming_errors_are_sentences(self):
        gittools.run(self.b, "checkout", "-q", "-b", "pokus")
        found = gittools.incoming(self.b)
        self.assertEqual((found["count"], found["commits"]), (0, []))
        self.assertEqual(found["error"], "Větev zatím není na GitHubu, novinky kolegů nejde zjistit.")
        plain = os.path.join(self.temp, "plain")
        os.makedirs(plain)
        self.assertEqual(gittools.incoming(plain)["error"], "Projekt není v gitu, novinky kolegů nejde zjistit.")
        gittools.run(self.a, "remote", "set-url", "origin", os.path.join(self.temp, "missing.git"))
        found = gittools.incoming(self.a)
        self.assertEqual((found["count"], found["commits"]), (0, []))
        self.assertTrue(found["error"].startswith("Projekt nemá nastavenou adresu"))
        self.assertNotIn("\n", found["error"])
        self.assertIn("missing.git", found["detail"])

    def test_log(self):
        self.edit(self.a, "conf.py", "LINE_01 = 1\n", "LINE_01 = 100\n")
        gittools.send(self.a, "odeslaná změna")
        self.edit(self.a, "other.py", "other = 1", "other = 2")
        self.write(self.a, "new.py", "x = 1\n")
        self.commit(self.a, "neodeslaná změna")
        rows = gittools.log(self.a)
        self.assertEqual([row["subject"] for row in rows], ["neodeslaná změna", "odeslaná změna", "start"])
        self.assertEqual([row["unsent"] for row in rows], [True, False, False])
        self.assertEqual(rows[0]["files"], ["new.py", "other.py"])
        self.assertEqual(rows[2]["files"], ["conf.py", "other.py"])
        self.assertEqual(rows[0]["id"], self.head(self.a))
        self.assertEqual(rows[0]["author"], "Alena")
        self.assertIsInstance(rows[0]["time"], int)
        self.assertEqual(sorted(rows[0]), ["author", "files", "id", "subject", "time", "unsent"])
        self.assertEqual(len(gittools.log(self.a, limit=2)), 2)

    def test_log_lists_files_of_a_merge(self):
        gittools.run(self.a, "checkout", "-q", "-b", "side")
        self.write(self.a, "side.py", "x = 1\n")
        self.commit(self.a, "side")
        gittools.run(self.a, "checkout", "-q", "main")
        self.edit(self.a, "other.py", "other = 1", "other = 2")
        self.commit(self.a, "main change")
        gittools.run(self.a, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        rows = gittools.log(self.a)
        self.assertEqual([row["subject"] for row in rows], ["merge side", "main change", "side", "start"])
        self.assertEqual(rows[0]["files"], ["side.py"])

    def test_log_of_odd_folders(self):
        plain = os.path.join(self.temp, "plain")
        os.makedirs(plain)
        self.assertEqual(gittools.log(plain), [])
        gittools.run(plain, "init", "-q")
        self.assertEqual(gittools.log(plain), [])                               # a repository without a commit

    # --- git must never wait for a person ---

    def test_git_cannot_prompt_or_open_an_editor(self):
        seen = {}

        def fake(command, **options):
            seen["command"], seen["options"] = command, options
            return mock.Mock(returncode=0, stdout=b"", stderr=b"")

        with mock.patch.object(gittools.subprocess, "run", fake):
            gittools.run(self.a, "status")
        env = seen["options"]["env"]
        self.assertEqual((env["GIT_TERMINAL_PROMPT"], env["GIT_EDITOR"], env["GIT_SEQUENCE_EDITOR"]),
                         ("0", "true", "true"))
        self.assertIn("core.editor=true", seen["command"])
        self.assertIs(seen["options"]["stdin"], gittools.subprocess.DEVNULL)

    def test_explain_keeps_the_original_text(self):
        text = gittools.explain(" ! [rejected] main -> main (fetch first)")
        self.assertTrue(text.startswith("Na GitHubu jsou novější změny."))
        self.assertIn("[rejected]", text)
        self.assertEqual(gittools.explain(""), "Git ohlásil chybu.")
        self.assertEqual(gittools.explain("something odd"), "something odd")
        self.assertTrue(gittools.explain("git@github.com: Permission denied (publickey).").startswith("GitHub"))
        self.assertTrue(gittools.explain("error: unable to create file a.py: Permission denied")
                        .startswith("Git nemohl přepsat soubor"))


if __name__ == "__main__":
    unittest.main()
