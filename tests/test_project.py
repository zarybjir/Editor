"""The project as a whole: the map, saving with checks, history, notes and the local server."""
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from codemap import gittools, history, textio, window
from codemap.project import Project, ProjectError
from codemap.server import App, make_server

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "obchod")


class Workspace(unittest.TestCase):
    """A throwaway copy of the example project; saved versions go to a throwaway home folder."""

    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="codemap_test_")
        self.root = os.path.join(self.temp, "obchod")
        shutil.copytree(EXAMPLE, self.root)
        self.old_home = os.environ.get("MAPA_KODU_HOME")
        os.environ["MAPA_KODU_HOME"] = os.path.join(self.temp, "home")
        self.project = Project(self.root)

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("MAPA_KODU_HOME", None)
        else:
            os.environ["MAPA_KODU_HOME"] = self.old_home
        shutil.rmtree(self.temp, ignore_errors=True)

    def read(self, path: str) -> str:
        with open(os.path.join(self.root, path), encoding="utf-8", newline="") as handle:
            return handle.read()

    def edges(self, graph: dict) -> set:
        ids = [node["id"] for node in graph["nodes"]]
        return {(ids[edge[0]], ids[edge[1]], edge[2]) for edge in graph["edges"]}

    def replace_line(self, path: str, old: str, new: str, force: bool = False) -> dict:
        source = self.project.source(path)
        lines = source["text"].split("\n")
        number = next(index for index, line in enumerate(lines, 1) if old in line)
        return self.project.save(path, number, number, lines[number - 1].replace(old, new), source["digest"], force)


class GraphTest(Workspace):
    def test_tree(self):
        graph = self.project.graph()
        nodes = {node["id"]: node for node in graph["nodes"]}
        self.assertEqual(nodes["/"]["kind"], "project")
        self.assertEqual(nodes["dir:obchod"]["parent"], "/")
        self.assertEqual(nodes["obchod/kosik.py"]["parent"], "dir:obchod")
        self.assertEqual(nodes["obchod/kosik.py::Kosik"]["kind"], "class")
        self.assertEqual(nodes["obchod/kosik.py::Kosik.soucet"]["parent"], "obchod/kosik.py::Kosik")
        self.assertEqual(nodes["obchod/nastaveni.py::SLEVA_PROCENT"]["kind"], "value")
        for node in graph["nodes"]:
            self.assertTrue(node["parent"] is None or node["parent"] in nodes, node["id"])

    def test_links(self):
        edges = self.edges(self.project.graph())
        self.assertIn(("obchod/ceny.py::sleva_pro", "obchod/nastaveni.py::SLEVA_PROCENT", "use"), edges)
        self.assertIn(("obchod/kosik.py::Kosik.sleva", "obchod/ceny.py::sleva_pro", "call"), edges)
        self.assertIn(("obchod/ceny.py::sleva_pro", "obchod/ceny.py::zaokrouhli", "call"), edges)
        # a file name written in the code is a link to that file
        self.assertTrue(any(target == "data/pozdrav.txt" and kind == "file" for _, target, kind in edges))

    def test_descriptions_from_readme(self):
        nodes = {node["id"]: node for node in self.project.graph()["nodes"]}
        self.assertTrue(nodes["obchod/kosik.py"]["desc"])

    def test_search(self):
        found = self.project.search("Děkujeme")
        self.assertIn(("data/pozdrav.txt", 1), {(item["path"], item["line"]) for item in found})
        self.assertTrue(any(item["path"] == "obchod/uctenka.py" for item in found))

    def test_large_file_is_split_into_sections(self):
        lines = []
        for group in ("first", "second"):
            lines.append(f"# ---- {group} part ----")
            lines += [f"def {group}_{index}():\n    return {index}\n" for index in range(30)]
        with open(os.path.join(self.root, "big.py"), "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
        nodes = Project(self.root).graph()["nodes"]
        sections = [node for node in nodes if node["kind"] == "section" and node["path"] == "big.py"]
        self.assertEqual([node["name"] for node in sections], ["first part", "second part"])
        inside = [node for node in nodes if node["parent"] == sections[1]["id"]]
        self.assertEqual(len(inside), 30)

    def test_paths_outside_the_project_are_refused(self):
        for path in ("../secret.txt", "/etc/passwd", "obchod/../../x.py"):
            with self.assertRaises(ProjectError):
                self.project.absolute(path)


class SaveTest(Workspace):
    def test_save_changes_only_the_given_lines(self):
        before = self.read("obchod/nastaveni.py")
        result = self.replace_line("obchod/nastaveni.py", "SLEVA_PROCENT = 5", "SLEVA_PROCENT = 15")
        self.assertTrue(result["ok"])
        self.assertEqual(self.read("obchod/nastaveni.py"), before.replace("SLEVA_PROCENT = 5", "SLEVA_PROCENT = 15"))

    def test_syntax_error_is_not_saved(self):
        before = self.read("obchod/ceny.py")
        result = self.replace_line("obchod/ceny.py", "return 0.0", "return (0.0")
        self.assertFalse(result["ok"])
        self.assertEqual(result["problems"][0]["severity"], "error")
        self.assertEqual(self.read("obchod/ceny.py"), before)
        # an error in the syntax cannot be forced
        result = self.replace_line("obchod/ceny.py", "return 0.0", "return (0.0", force=True)
        self.assertFalse(result["ok"])
        self.assertEqual(self.read("obchod/ceny.py"), before)
        self.assertEqual(history.listing(self.root), [])

    def test_removed_name_needs_confirmation(self):
        before = self.read("obchod/ceny.py")
        result = self.replace_line("obchod/ceny.py", "def zaokrouhli(", "def zaokrouhleni(")
        self.assertFalse(result["ok"])
        self.assertEqual(result["problems"][0]["severity"], "warning")
        self.assertIn("zaokrouhli", result["problems"][0]["message"])
        self.assertEqual(self.read("obchod/ceny.py"), before)
        result = self.replace_line("obchod/ceny.py", "def zaokrouhli(", "def zaokrouhleni(", force=True)
        self.assertTrue(result["ok"])
        self.assertIn("def zaokrouhleni(", self.read("obchod/ceny.py"))

    def test_file_changed_on_disk_is_a_conflict(self):
        source = self.project.source("obchod/nastaveni.py")
        with open(os.path.join(self.root, "obchod", "nastaveni.py"), "a", encoding="utf-8") as handle:
            handle.write("\nNOVE = 1\n")
        after = self.read("obchod/nastaveni.py")
        result = self.project.save("obchod/nastaveni.py", 1, 1, "X = 1", source["digest"])
        self.assertTrue(result.get("conflict"))
        self.assertEqual(self.read("obchod/nastaveni.py"), after)

    def test_encoding_and_line_ends_are_kept(self):
        path = os.path.join(self.root, "win.py")
        with open(path, "wb") as handle:
            handle.write("\ufeffNAZEV = 'Žluťoučký'\r\nPOCET = 1\r\n".encode("utf-8"))
        project = Project(self.root)
        source = project.source("win.py")
        self.assertEqual(source["text"], "NAZEV = 'Žluťoučký'\nPOCET = 1\n")
        self.assertTrue(project.save("win.py", 2, 2, "POCET = 2", source["digest"])["ok"])
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), "\ufeffNAZEV = 'Žluťoučký'\r\nPOCET = 2\r\n".encode("utf-8"))

    def test_history_and_restore(self):
        before = self.read("obchod/nastaveni.py")
        self.replace_line("obchod/nastaveni.py", "SLEVA_PROCENT = 5", "SLEVA_PROCENT = 15")
        entries = history.listing(self.root)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["path"], "obchod/nastaveni.py")
        rows = history.diff_lines(history.content(self.root, entries[0]["id"], "before"),
                                  history.content(self.root, entries[0]["id"], "after"))
        self.assertEqual([row["text"] for row in rows if row["kind"] == "add"], ["SLEVA_PROCENT = 15"])
        self.project.restore(entries[0]["id"])
        self.assertEqual(self.read("obchod/nastaveni.py"), before)
        self.assertEqual(len(history.listing(self.root)), 2)     # the return itself is recorded too
        self.assertFalse(os.path.exists(os.path.join(self.root, ".mapa-kodu")))   # versions live outside the project

    def test_notes(self):
        self.project.set_note("obchod/ceny.py::zaokrouhli", "Zaokrouhlení na haléře.")
        with open(os.path.join(self.root, ".mapa-kodu.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["popisy"]["obchod/ceny.py::zaokrouhli"], "Zaokrouhlení na haléře.")
        nodes = {node["id"]: node for node in Project(self.root).graph()["nodes"]}
        self.assertEqual(nodes["obchod/ceny.py::zaokrouhli"]["note"], "Zaokrouhlení na haléře.")
        self.project.set_note("obchod/ceny.py::zaokrouhli", "")
        with open(os.path.join(self.root, ".mapa-kodu.json"), encoding="utf-8") as handle:
            self.assertNotIn("obchod/ceny.py::zaokrouhli", json.load(handle)["popisy"])


class AddTest(Workspace):
    def ids(self) -> set:
        return {node["id"] for node in self.project.graph()["nodes"]}

    def test_new_function_and_value_appear_on_the_map(self):
        before = self.read("obchod/ceny.py")
        result = self.project.add_part("obchod/ceny.py", "function", "doprava", "Cena dopravy.")
        self.assertTrue(result["ok"])
        self.assertEqual(result["id"], "obchod/ceny.py::doprava")
        self.assertTrue(self.read("obchod/ceny.py").startswith(before.rstrip("\n")))
        self.assertIn('def doprava():\n    """Cena dopravy."""\n    return None\n', self.read("obchod/ceny.py"))
        self.assertTrue(self.project.add_part("obchod/nastaveni.py", "value", "DOPRAVA", "Cena dopravy v korunách.")["ok"])
        self.assertIn("# Cena dopravy v korunách.\nDOPRAVA = 0\n", self.read("obchod/nastaveni.py"))
        self.assertLessEqual({"obchod/ceny.py::doprava", "obchod/nastaveni.py::DOPRAVA"}, self.ids())

    def test_wrong_or_used_names_are_refused(self):
        before = self.read("obchod/ceny.py")
        for name in ("sleva_pro", "cena dopravy", "1krok", "return", "čaj"):
            with self.assertRaises(ProjectError, msg=name):
                self.project.add_part("obchod/ceny.py", "function", name)
        with self.assertRaises(ProjectError):
            self.project.add_part("README.md", "function", "neco")
        self.assertEqual(self.read("obchod/ceny.py"), before)

    def test_new_file(self):
        path = self.project.create_file("obchod", "doprava.py", "Výpočet ceny dopravy.")
        self.assertEqual(path, "obchod/doprava.py")
        self.assertEqual(self.read(path), '"""Výpočet ceny dopravy."""\n')
        self.assertIn(path, self.ids())
        for folder, name in (("obchod", "doprava.py"), ("obchod", "bez_pripony"), ("..", "ven.py"), ("obchod", "../ven.py"),
                             ("neni", "a.py"), ("obchod", "a b.py")):
            with self.assertRaises(ProjectError, msg=f"{folder}/{name}"):
                self.project.create_file(folder, name)
        self.assertFalse(os.path.exists(os.path.join(self.temp, "ven.py")))


class TextTest(unittest.TestCase):
    def test_binary_file_is_not_text(self):
        with self.assertRaises(textio.NotText):
            textio.decode(b"\x89PNG\r\n\x00\x00\x00")

    def test_legacy_encoding_round_trip(self):
        data = "cena = 'Kč'\r\n".encode("cp1250")
        file = textio.decode(data)
        self.assertEqual(file.text, "cena = 'Kč'\n")
        self.assertEqual(textio.encode(file.text, file.encoding, file.eol), data)


@unittest.skipUnless(gittools.available(), "git is not installed")
class GitTest(Workspace):
    def git(self, *args: str) -> None:
        gittools.run(self.root, "-c", "user.name=Test", "-c", "user.email=test@example.com", *args)

    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "start")

    def test_status_diff_and_revert(self):
        self.assertEqual(gittools.status(self.root)["files"], [])
        before = self.read("obchod/nastaveni.py")
        self.replace_line("obchod/nastaveni.py", "SLEVA_PROCENT = 5", "SLEVA_PROCENT = 15")
        status = gittools.status(self.root)
        self.assertEqual([item["path"] for item in status["files"]], ["obchod/nastaveni.py"])
        rows = gittools.diff(self.root, "obchod/nastaveni.py")
        self.assertEqual([row["text"] for row in rows if row["kind"] == "del"], ["SLEVA_PROCENT = 5"])
        gittools.revert(self.root, "obchod/nastaveni.py")
        self.assertEqual(self.read("obchod/nastaveni.py"), before)
        self.assertEqual(gittools.status(self.root)["files"], [])

    def test_send_without_a_remote_explains_the_problem(self):
        self.replace_line("obchod/nastaveni.py", "SLEVA_PROCENT = 5", "SLEVA_PROCENT = 15")
        with self.assertRaises(gittools.GitError) as raised:
            gittools.send(self.root, "sleva 15 %")
        self.assertTrue(str(raised.exception))


class ServerTest(Workspace):
    def setUp(self):
        super().setUp()
        self.app = App()
        self.app.open(self.root)
        self.server = make_server(self.app, 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        super().tearDown()

    def call(self, route: str, payload=None, token=None, host=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{route}",
                                         data=None if payload is None else json.dumps(payload).encode("utf-8"))
        if token is not None:
            request.add_header("X-Mapa-Token", token)
        if host:
            request.add_header("Host", host)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def test_page_carries_the_token(self):
        status, body = self.call("/")
        self.assertEqual(status, 200)
        self.assertIn(self.app.token.encode("ascii"), body)
        self.assertNotIn(b"__TOKEN__", body)

    def test_interface_needs_the_token(self):
        self.assertEqual(self.call("/api/graph")[0], 403)
        self.assertEqual(self.call("/api/graph", token="wrong")[0], 403)
        status, body = self.call("/api/graph", token=self.app.token)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["name"], "obchod")

    def test_foreign_host_is_refused(self):
        self.assertEqual(self.call("/", host="example.com")[0], 403)
        self.assertEqual(self.call("/api/graph", token=self.app.token, host=f"example.com:{self.port}")[0], 403)

    def test_static_files_stay_inside_the_web_folder(self):
        self.assertEqual(self.call("/app.js")[0], 200)
        self.assertEqual(self.call("/../server.py")[0], 404)
        self.assertEqual(self.call("/%2e%2e/server.py")[0], 404)

    def test_save_through_the_interface(self):
        status, body = self.call("/api/source?path=obchod/nastaveni.py", token=self.app.token)
        source = json.loads(body)
        number = source["text"].split("\n").index("SLEVA_PROCENT = 5") + 1
        status, body = self.call("/api/save", {"path": "obchod/nastaveni.py", "start": number, "end": number,
                                               "text": "SLEVA_PROCENT = 7", "digest": source["digest"]},
                                 token=self.app.token)
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertTrue(result["ok"])
        self.assertIn("graph", result)
        self.assertIn("SLEVA_PROCENT = 7", self.read("obchod/nastaveni.py"))
        status, body = self.call("/api/source?path=../x", token=self.app.token)
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))


class WindowTest(unittest.TestCase):
    def test_chosen_browser_and_app_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            browser = os.path.join(folder, "browser")
            open(browser, "w").close()
            self.assertEqual(window.find_browser("linux", {"MAPA_KODU_BROWSER": browser}), browser)
            self.assertEqual(window.find_browser("win32", {"ProgramFiles": folder}), "")
            edge = os.path.join(folder, "Microsoft", "Edge", "Application")
            os.makedirs(edge)
            open(os.path.join(edge, "msedge.exe"), "w").close()
            self.assertEqual(window.find_browser("win32", {"ProgramFiles": folder}), os.path.join(edge, "msedge.exe"))
            old_home = os.environ.get("MAPA_KODU_HOME")
            os.environ["MAPA_KODU_HOME"] = folder
            try:
                parts = window.command(browser, "http://127.0.0.1:1/")
            finally:
                if old_home is None:
                    os.environ.pop("MAPA_KODU_HOME", None)
                else:
                    os.environ["MAPA_KODU_HOME"] = old_home
            self.assertIn("--app=http://127.0.0.1:1/", parts)
            self.assertTrue(any(part.startswith("--user-data-dir=" + folder) for part in parts))


if __name__ == "__main__":
    unittest.main()
