"""Running the project's own Python: does the program load, do its tests pass, errors in plain Czech."""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from codemap import runner

HAS_PYTEST = importlib.util.find_spec("pytest") is not None

CALC = """def add(a, b):
    return a + b


def ratio(a, b):
    return a / b
"""


class in_folder:
    """The current folder for a while."""

    def __init__(self, folder: str) -> None:
        self.folder = folder

    def __enter__(self) -> None:
        self.before = os.getcwd()
        os.chdir(self.folder)

    def __exit__(self, *details) -> None:
        os.chdir(self.before)


def gone(note: str, seconds: float = 10.0) -> bool:
    """True when the process whose number is written in the file `note` has ended."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with open(note, encoding="utf-8") as handle:
                pid = int(handle.read())
        except (OSError, ValueError):
            time.sleep(0.05)
            continue
        if os.name == "nt":
            listed = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid], capture_output=True, text=True).stdout
            alive = str(pid) in listed
        else:
            try:
                os.kill(pid, 0)
                alive = True
                # a process that has ended and waits for its parent to notice is not running any more
                with open("/proc/%d/stat" % pid) as handle:
                    alive = handle.read().rsplit(")", 1)[-1].split()[0] != "Z"
            except ProcessLookupError:
                alive = False
            except OSError:
                pass
        if not alive:
            return True
        time.sleep(0.05)
    return False


# starts a run of tests and ends at once, as the editor does when its window is closed during a run
LEAVING = """import sys, time
sys.path.insert(0, sys.argv[1])
from codemap import runner
run = runner.TestRun(sys.argv[2], sys.argv[3])
run.start()
deadline = time.monotonic() + 30
while run.state()["passed"] < 1 and time.monotonic() < deadline:
    time.sleep(0.05)
print(run.state()["state"], run.state()["passed"])
"""


class Sandbox(unittest.TestCase):
    """A throwaway project folder; the editor's own data folder is redirected too."""

    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="codemap_runner_")
        self.root = os.path.join(self.temp, "project")
        os.makedirs(self.root)
        self.old_home = os.environ.get("MAPA_KODU_HOME")
        os.environ["MAPA_KODU_HOME"] = os.path.join(self.temp, "home")

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("MAPA_KODU_HOME", None)
        else:
            os.environ["MAPA_KODU_HOME"] = self.old_home
        shutil.rmtree(self.temp, ignore_errors=True)

    def write(self, path: str, text: str) -> str:
        full = os.path.join(self.root, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return full

    def read(self, path: str) -> str:
        with open(os.path.join(self.root, *path.split("/")), encoding="utf-8", newline="") as handle:
            return handle.read()

    def leftovers(self) -> list:
        """Folders that a run of Python or pytest would leave behind in the project."""
        return [name for _, dirs, _ in os.walk(self.root) for name in dirs if name in ("__pycache__", ".pytest_cache")]

    def leave_during_a_run(self, kind: str) -> str:
        """Runs LEAVING over the project with its own folder for temporary files; -> that folder."""
        folder = os.path.join(self.temp, "tmp")
        os.makedirs(folder)
        env = dict(os.environ, TMPDIR=folder, TEMP=folder, TMP=folder, NOTE=os.path.join(self.temp, "pid.txt"))
        editor = os.path.dirname(os.path.dirname(os.path.abspath(runner.__file__)))
        done = subprocess.run([sys.executable, "-c", LEAVING, editor, self.root, kind], env=env, capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.stdout.split(), ["running", "1"], done.stderr)
        return folder

    def package(self) -> None:
        self.write("app/__init__.py", 'NAMES = ["a", "b"]\n')
        self.write("app/good.py", 'from app import NAMES\n\nPOSITION = NAMES.index("b")\n')
        self.write("app/bad.py", 'from app import NAMES\n\n\nPOSITION = NAMES.index("zz")\n')


class ExplainError(unittest.TestCase):
    def test_common_errors(self):
        cases = [
            ("ValueError", "'Status' is not in list", "Program hledá „Status“ v seznamu a nenachází ho."),
            ("TypeError", "'>' not supported between instances of 'NoneType' and 'int'",
             "Porovnává se prázdná hodnota s číslem."),
            ("TypeError", "'<' not supported between instances of 'str' and 'list'",
             "Porovnává se text se seznamem."),
            ("TypeError", "unsupported operand type(s) for +: 'NoneType' and 'float'",
             "Počítá se s prázdnou hodnotou."),
            ("TypeError", "unsupported operand type(s) for *: 'int' and 'NoneType'",
             "Počítá se s prázdnou hodnotou."),
            ("NameError", "name 'totl' is not defined",
             "Název „totl“ program nezná (překlep, nebo chybí načtení)."),
            ("KeyError", "'price'", "Ve slovníku chybí klíč „price“."),
            ("AttributeError", "'Contract' object has no attribute 'numbr'", "Část nemá nic jménem „numbr“."),
            ("ModuleNotFoundError", "No module named 'PySide6'", "Chybí soubor nebo balíček „PySide6“."),
            ("ImportError", "No module named 'app.missing'", "Chybí soubor nebo balíček „app.missing“."),
            ("ImportError", "cannot import name 'x' from 'y' (/somewhere/y.py)",
             "V „y“ není nic jménem „x“."),
            ("ValueError", "month must be in 1..12", "Měsíc je mimo rozsah 1–12."),
            ("ValueError", "day is out of range for month", "Den je mimo rozsah daného měsíce."),
            ("ZeroDivisionError", "division by zero", "Dělí se nulou."),
            ("ZeroDivisionError", "float division by zero", "Dělí se nulou."),
            ("IndexError", "list index out of range", "Sahá se na položku seznamu, která neexistuje."),
            ("SyntaxError", "invalid syntax", "Chyba v zápisu kódu."),
            ("IndentationError", "unexpected indent", "Chyba v zápisu kódu."),
            ("sqlite3.OperationalError", "no such column: price", "V databázi chybí sloupec „price“."),
            # the wording of newer versions of Python
            ("ValueError", "month must be in 1..12, not 0", "Měsíc je mimo rozsah 1–12."),
            ("ValueError", "day 31 must be in range 1..30 for month 4 in year 2026",
             "Den je mimo rozsah daného měsíce."),
            ("NameError", "name 'totl' is not defined. Did you mean: 'total'?",
             "Název „totl“ program nezná (překlep, nebo chybí načtení)."),
            ("TypeError", "'int' object is not subscriptable",
             "Vybírá se položka z hodnoty, která položky nemá (číslo)."),
            ("TypeError", "'Contract' object is not iterable",
             "Prochází se hodnota, která není seznam (Contract)."),
            ("TypeError", "'str' object is not callable", "Jako funkce se volá hodnota, která funkcí není (text)."),
            ("TypeError", "'NoneType' object is not subscriptable", "Z prázdné hodnoty se vybírá položka."),
            ("Failed", "DID NOT RAISE <class 'ValueError'>", "Test čekal chybu ValueError; žádná nenastala."),
        ]
        for type_name, message, expected in cases:
            with self.subTest(type_name=type_name, message=message):
                self.assertEqual(runner.explain_error(type_name, message), expected)

    def test_failed_comparison_of_a_test(self):
        explain = runner.explain_error
        self.assertEqual(explain("AssertionError", "assert 3 == 4"), "Test čekal 4, vyšlo 3.")
        # pytest prints the failed part of "a == b and c == d" in a bracket that closes after the details
        message = "assert ('On track' == 'Behind plan'\n  \n  - Behind plan\n  + On track)"
        self.assertEqual(explain("AssertionError", message), "Test čekal „Behind plan“, vyšlo „On track“.")
        message = "assert ('MWh' == 'MWh' and (1.0, 0.0) == (1.0, 2.0)\n  At index 1 diff: 0.0 != 2.0)"
        self.assertEqual(explain("AssertionError", message), "Test čekal (1.0, 2.0), vyšlo (1.0, 0.0).")
        self.assertEqual(explain("AssertionError", "assert 'a == b' == 'a and b'"),
                         "Test čekal „a and b“, vyšlo „a == b“.")
        # assertEqual of unittest has no usual order of the two values
        self.assertEqual(explain("AssertionError", "3 != 4 : note"), "Test porovnával 3 a 4; neshodují se.")
        self.assertEqual(explain("AssertionError", "assert 3 > 5"), "Podmínka testu neplatí: 3 > 5.")

    def test_failed_condition_without_two_values(self):
        explain = runner.explain_error
        # a bare assert may stand in the program as well as in a test: the sentence does not say which
        self.assertEqual(explain("AssertionError", ""), "Podmínka neplatí.")
        self.assertEqual(explain("AssertionError", "Contract not found\nassert False"),
                         "Podmínka neplatí: Contract not found.")
        self.assertEqual(explain("AssertionError", "Wrong unit!"), "Podmínka neplatí: Wrong unit.")
        self.assertEqual(explain("AssertionError", "assert False\n +  where False = f()"),
                         "Podmínka testu neplatí (vyšlo False).")
        self.assertEqual(explain("AssertionError", "assert 1.5 >= 2"), "Podmínka testu neplatí: 1.5 >= 2.")

    def test_other_forms_of_a_failed_test(self):
        cases = [
            ("assert '2 000 MWh' in 'dodáno 1 500 MWh'\n +  where 'dodáno 1 500 MWh' = text()",
             "Test hledal „2 000 MWh“ v „dodáno 1 500 MWh“ a nenašel."),
            ("assert 'Status' not in ['Period', 'Status']",
             "Test čekal, že „Status“ nebude v ['Period', 'Status']; je tam."),
            ("assert not 'a' in 'abc'", "Test čekal, že „a“ nebude v „abc“; je tam."),
            ("assert 3 is None", "Test čekal prázdnou hodnotu, vyšlo 3."),
            ("assert None is not None\n +  where None = f()", "Test čekal hodnotu, vyšla prázdná."),
            ("assert not ['No lines.', 'PoS X is twice in the selection.']",
             "Test čekal prázdnou hodnotu, vyšlo ['No lines.', 'PoS X is twice in the selection.']."),
            ("assert 5 != 5", "Test čekal dvě různé hodnoty; obě jsou 5."),
            ("assert not True\n +  where True = f()", "Podmínka testu neplatí (vyšlo True)."),
            # a value printed shortened leaves a quotation mark open
            ("the import must be clean\nassert ['No lines.',...e selection.'] == []",
             "Test čekal [], vyšlo ['No lines.',...e selection.']."),
            # what the checks of unittest print
            ("'a' not found in 'xyz'", "Test hledal „a“ v „xyz“ a nenašel."),
            ("'a' unexpectedly found in 'abc' : note", "Test čekal, že „a“ nebude v „abc“; je tam."),
            ("unexpectedly None", "Test čekal hodnotu, vyšla prázdná."),
            ("3 is not None", "Test čekal prázdnou hodnotu, vyšlo 3."),
            ("False is not true", "Podmínka testu neplatí (vyšlo False)."),
        ]
        for message, expected in cases:
            with self.subTest(message=message):
                self.assertEqual(runner.explain_error("AssertionError", message), expected)

    def test_words_that_unittest_adds_to_a_comparison(self):
        explain = runner.explain_error
        self.assertEqual(explain("AssertionError", "0.30000000000000004 != 0.4 within 7 places "
                                                   "(0.09999999999999998 difference)"),
                         "Test porovnával 0.30000000000000004 a 0.4; neshodují se.")
        differ = "Lists differ: [1, 2] != [1, 3]\n\nFirst differing element 1:\n2\n3"
        self.assertEqual(explain("AssertionError", differ), "Test porovnával [1, 2] a [1, 3]; neshodují se.")
        self.assertEqual(explain("AssertionError", "2 not greater than 5"), "Podmínka testu neplatí: 2 > 5.")
        self.assertEqual(explain("AssertionError", "2 not less than or equal to 1 : note"),
                         "Podmínka testu neplatí: 2 <= 1.")
        self.assertEqual(explain("AssertionError", "ValueError not raised"),
                         "Test čekal chybu ValueError; žádná nenastala.")
        self.assertEqual(explain("AssertionError", "ValueError not raised by parse"),
                         "Test čekal chybu ValueError; žádná nenastala.")
        self.assertEqual(explain("AssertionError", "2 == 2"), "Test čekal dvě různé hodnoty; obě jsou 2.")
        # a text of the program's author is not turned round
        self.assertEqual(explain("AssertionError", "rate == 0 is not allowed"),
                         "Podmínka neplatí: rate == 0 is not allowed.")

    def test_values_that_are_printed_the_same(self):
        explain = runner.explain_error
        self.assertEqual(explain("AssertionError", "assert nan == nan"),
                         "Test porovnával dvě hodnoty, které se vypisují stejně (nan); neshodují se.")
        self.assertEqual(explain("AssertionError", "nan != nan"),
                         "Test porovnával dvě hodnoty, které se vypisují stejně (nan); neshodují se.")

    def test_unknown_error_with_a_text_of_many_lines(self):
        text = "async def functions are not natively supported.\nYou need to install a plugin:\n  - anyio\n"
        self.assertEqual(runner.explain_error("Failed", text),
                         "Failed: async def functions are not natively supported …")

    def test_unknown_error_is_unchanged(self):
        self.assertEqual(runner.explain_error("StoreError", "file is locked"), "StoreError: file is locked")
        self.assertEqual(runner.explain_error("TypeError", "something new"), "TypeError: something new")
        self.assertEqual(runner.explain_error("Weird", ""), "Weird")
        self.assertEqual(runner.explain_error("", "text only"), "text only")

    def test_odd_input_does_not_raise(self):
        for type_name, message in [(None, None), ("KeyError", "{0} {x}"), ("ValueError", "'{' is not in list"),
                                   ("AssertionError", "assert ((((("), ("AssertionError", "assert 'a == "),
                                   ("TypeError", "\x00\r\n\t"), ("Příliš", "žluťoučký")]:
            self.assertIsInstance(runner.explain_error(type_name, message), str)

    def test_sentences_state_facts(self):
        for _, _, sentence in runner.ERROR_SENTENCES:
            if isinstance(sentence, str):
                self.assertTrue(sentence.endswith("."), sentence)
                self.assertNotIn("!", sentence)


class Wording(unittest.TestCase):
    def test_plural(self):
        forms = [runner.plural(count, "test", "testy", "testů") for count in (0, 1, 2, 4, 5, 22, 194)]
        self.assertEqual(forms, ["testů", "test", "testy", "testy", "testů", "testů", "testů"])

    def test_all_passed(self):
        self.assertEqual(runner.summarize(194, 0, 0, 194, []), "194 testů prošlo.")
        self.assertEqual(runner.summarize(1, 0, 0, 1, []), "1 test prošel.")
        self.assertEqual(runner.summarize(3, 0, 0, 3, []), "3 testy prošly.")
        self.assertEqual(runner.summarize(193, 0, 1, 194, []), "193 testů prošlo, 1 byl přeskočen.")
        self.assertEqual(runner.summarize(2, 0, 5, 7, []), "2 testy prošly, 5 bylo přeskočeno.")
        self.assertEqual(runner.summarize(0, 0, 0, 0, []), "Žádný test se nespustil.")

    @staticmethod
    def crash(test: str, line: int = 477) -> dict:
        return {"test": test, "path": "tests/test_domain.py", "line": 10, "kind": "crash", "type": "TypeError",
                "place": {"path": "pos_tool/domain/importer.py", "line": line},
                "text": "Porovnává se prázdná hodnota s číslem."}

    @staticmethod
    def expectation(test: str, line: int = 1590) -> dict:
        return {"test": test, "path": "tests/test_domain.py", "line": line, "kind": "expectation", "place": None,
                "type": "AssertionError", "text": "Test čekal 4, vyšlo 3."}

    def test_crashes_on_one_line_are_one_finding(self):
        failures = [self.crash("test_%d" % number) for number in range(5)]
        groups = runner.group_failures(failures)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["place"], {"path": "pos_tool/domain/importer.py", "line": 477})
        self.assertEqual(groups[0]["tests"], ["test_0", "test_1", "test_2", "test_3", "test_4"])
        self.assertEqual(groups[0]["text"], "Porovnává se prázdná hodnota s číslem.")
        self.assertEqual(runner.summarize(25, 5, 0, 30, failures),
                         "5 z 30 testů neprošlo: všechny končí chybou na pos_tool/domain/importer.py ř. 477.")
        self.assertEqual(runner.summarize(29, 1, 0, 30, failures[:1]),
                         "1 z 30 testů neprošel: končí chybou na pos_tool/domain/importer.py ř. 477.")

    def test_crashes_on_more_lines(self):
        failures = [self.crash("test_a"), self.crash("test_b", 480), self.crash("test_c", 480)]
        self.assertEqual(len(runner.group_failures(failures)), 2)
        self.assertEqual(runner.summarize(27, 3, 0, 30, failures),
                         "3 z 30 testů neprošly: končí chybou na 2 místech.")

    def test_expectations(self):
        one = [self.expectation("test_contract_fulfilment")]
        self.assertEqual(runner.summarize(193, 1, 0, 194, one),
                         "1 test čekal jiný výsledek: test_contract_fulfilment (tests/test_domain.py ř. 1590).")
        more = [self.expectation("test_%s" % name, line) for line, name in enumerate("abcde", 1)]
        self.assertEqual(runner.summarize(0, 2, 0, 2, more[:2]), "2 testy čekaly jiný výsledek: test_a, test_b.")
        self.assertEqual(runner.summarize(5, 5, 0, 10, more),
                         "5 testů čekalo jiný výsledek: test_a, test_b, test_c a 2 další.")
        # the same sentence in two different tests stays two findings
        self.assertEqual(len(runner.group_failures(more)), 5)

    def test_mixed_and_load(self):
        mixed = [self.crash("test_a"), self.crash("test_b"), self.expectation("test_c")]
        self.assertEqual(runner.summarize(27, 3, 0, 30, mixed),
                         "3 z 30 testů neprošly: 2 končí chybou, 1 čekal jiný výsledek.")
        load = dict(self.crash("tests.test_ui", 161), kind="load")
        self.assertEqual(runner.summarize(0, 1, 0, 1, [load]),
                         "1 soubor s testy se nenačetl: chyba na pos_tool/domain/importer.py ř. 161; "
                         "žádný test se nespustil.")
        self.assertEqual(runner.summarize(12, 1, 0, 13, [load]),
                         "1 soubor s testy se nenačetl: chyba na pos_tool/domain/importer.py ř. 161; "
                         "dalších 12 testů prošlo.")
        self.assertEqual(runner.summarize(10, 3, 0, 13, [load, self.crash("test_a"), self.crash("test_b")]),
                         "1 soubor s testy se nenačetl: chyba na pos_tool/domain/importer.py ř. 161; "
                         "další 2 testy neprošly.")
        two = [load, dict(self.crash("tests.test_store", 30), kind="load")]
        self.assertEqual(runner.summarize(0, 2, 0, 2, two),
                         "2 soubory s testy se nenačetly: chyby na 2 místech; žádný test se nespustil.")

    def test_failures_without_a_known_place(self):
        self.assertEqual(runner.summarize(0, 3, 0, 3, [{}, {"place": {}}, {"place": {"path": None}}]),
                         "3 testy neprošly.")
        self.assertEqual(runner.summarize(1, 1, 0, 2, [{"kind": "load"}]),
                         "1 soubor s testy se nenačetl; 1 další test prošel.")

    def test_summarize_takes_anything(self):
        self.assertEqual(runner.summarize(1, 2, 0, 3, None), "2 z 3 testů neprošly.")
        self.assertEqual(runner.summarize(0, 1, 0, 1, [None, "x", {}]), "1 test neprošel.")
        self.assertEqual(runner.summarize(None, None, None, None, "x"), "Žádný test se nespustil.")
        self.assertEqual(runner.summarize("2", "0", None, 2.0, []), "2 testy prošly.")
        self.assertEqual(runner.summarize(0, 1, 0, 1, [{"kind": "expectation", "test": None}]),
                         "1 test čekal jiný výsledek.")

    def test_group_failures_takes_anything(self):
        self.assertEqual(runner.group_failures(None), [])
        self.assertEqual(runner.group_failures([None, "x", {}])[0]["tests"], [""])


class LoadCheck(Sandbox):
    def test_reports_the_module_that_does_not_load(self):
        self.package()
        self.write("tests/__init__.py", "raise RuntimeError('tests are not part of the program')\n")
        self.write("app/test_inside.py", "raise RuntimeError('a test file')\n")
        self.write("script.py", "raise SystemExit('a script outside a package is not started')\n")
        result = runner.load_check(self.root)
        self.assertEqual((result["status"], result["modules"], result["total"]), ("failed", 2, 3))
        self.assertEqual(len(result["failures"]), 1)
        failure = result["failures"][0]
        self.assertEqual((failure["module"], failure["path"], failure["line"]), ("app.bad", "app/bad.py", 4))
        self.assertEqual((failure["type"], failure["message"]), ("ValueError", "'zz' is not in list"))
        self.assertEqual(failure["text"], "Program hledá „zz“ v seznamu a nenachází ho.")
        self.assertEqual(result["missing"], [])
        self.assertEqual(self.leftovers(), [])

    def test_changed_text_is_checked_without_being_written(self):
        self.package()
        before = self.read("app/good.py")
        proposed = 'from app import NAMES\n\nPOSITION = NAMES.index("c")\n'
        result = runner.load_check(self.root, {"app/good.py": proposed})
        found = {(f["path"], f["line"], f["message"]) for f in result["failures"]}
        self.assertIn(("app/good.py", 3, "'c' is not in list"), found)
        self.assertEqual(self.read("app/good.py"), before)
        self.assertEqual(self.leftovers(), [])
        # and the other way round: a proposed text that repairs the file on disk
        repaired = runner.load_check(self.root, {"app/bad.py": "POSITION = 0\n"})
        self.assertEqual((repaired["status"], repaired["modules"]), ("ok", 3))

    def test_changed_text_wins_over_stored_bytecode(self):
        self.package()
        self.write("app/bad.py", "POSITION = 0\n")
        import compileall
        compileall.compile_dir(self.root, quiet=1)
        result = runner.load_check(self.root, {"app/good.py": "raise KeyError('price')\n"})
        self.assertEqual([(f["type"], f["text"]) for f in result["failures"]],
                         [("KeyError", "Ve slovníku chybí klíč „price“.")])

    def test_one_error_is_one_finding(self):
        self.package()
        self.write("app/uses.py", "from app import bad\n")
        result = runner.load_check(self.root)
        self.assertEqual(len(result["failures"]), 1)
        self.assertEqual(result["failures"][0]["module"], "app.bad")
        self.assertEqual(result["failures"][0]["affected"], ["app.bad", "app.uses"])
        self.assertEqual((result["failures"][0]["path"], result["failures"][0]["line"]), ("app/bad.py", 4))

    def test_missing_package_is_not_a_failure(self):
        self.write("app/__init__.py", "")
        self.write("app/window.py", "import package_that_is_not_installed_anywhere\n")
        self.write("app/logic.py", "VALUE = 1\n")
        result = runner.load_check(self.root)
        self.assertEqual((result["status"], result["modules"], result["total"]), ("ok", 2, 3))
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["missing"], ["package_that_is_not_installed_anywhere"])
        self.assertEqual([item["module"] for item in result["blocked"]], ["app.window"])

    def test_missing_file_of_the_project_is_a_failure(self):
        self.write("app/__init__.py", "")
        self.write("app/window.py", "from app import nothing_here\n")
        self.write("app/other.py", "import app.nothing_there\n")
        result = runner.load_check(self.root)
        self.assertEqual(result["missing"], [])
        self.assertEqual(sorted(f["type"] for f in result["failures"]), ["ImportError", "ModuleNotFoundError"])

    def test_new_failures_keeps_only_what_the_change_caused(self):
        self.package()
        self.write("app/window.py", "import package_that_is_not_installed_anywhere\n")
        before = runner.load_check(self.root)
        same = runner.load_check(self.root, {"app/good.py": self.read("app/good.py") + "# note\n"})
        self.assertEqual(runner.new_failures(before, same), [])
        after = runner.load_check(self.root, {"app/good.py": "import jsno\n",
                                              "app/__init__.py": "NAMES = []\nprint(x)\n"})
        self.assertEqual([(f["module"], f["type"]) for f in runner.new_failures(before, after)], [("app", "NameError")])
        typo = runner.load_check(self.root, {"app/good.py": "import jsno\n"})
        new = runner.new_failures(before, typo)
        self.assertEqual([(f["module"], f["text"]) for f in new],
                         [("app.good", "Chybí soubor nebo balíček „jsno“.")])
        self.assertEqual(runner.new_failures(None, None), [])
        self.assertEqual(runner.new_failures({}, {"failures": "x"}), [])

    def test_new_module_given_only_as_text(self):
        self.package()
        result = runner.load_check(self.root, {"app/fresh.py": "from app import NAMES\nFIRST = NAMES[5]\n",
                                               "app/bad.py": "POSITION = 0\n"})
        self.assertEqual(result["total"], 4)
        self.assertEqual([(f["path"], f["line"], f["type"]) for f in result["failures"]],
                         [("app/fresh.py", 2, "IndexError")])
        self.assertFalse(os.path.exists(os.path.join(self.root, "app", "fresh.py")))

    def test_no_packages(self):
        self.write("script.py", "raise SystemExit(1)\n")
        self.write("data/readme.txt", "x")
        result = runner.load_check(self.root)
        self.assertEqual((result["status"], result["modules"]), ("skipped", 0))
        self.assertEqual(result["reason"], "Projekt nemá balíčky Pythonu, načtení se nezkouší.")
        missing = runner.load_check(os.path.join(self.root, "nowhere"))
        self.assertEqual(missing["status"], "skipped")

    def test_time_limit(self):
        self.package()
        started = time.monotonic()
        result = runner.load_check(self.root, {"app/good.py": "import time\ntime.sleep(60)\n"}, timeout=1)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["reason"], "Načtení programu trvalo déle než 1 s, kontrola se nedokončila.")
        self.assertEqual(result["module"], "app.good")

    def test_python_that_cannot_start(self):
        self.package()
        result = runner.load_check(self.root, python=os.path.join(self.temp, "no-python-here"))
        self.assertEqual(result["status"], "skipped")
        self.assertTrue(result["reason"].startswith("Python se nepodařilo spustit."))

    def test_python_that_ends_during_the_check(self):
        self.package()
        result = runner.load_check(self.root, {"app/good.py": "import os\nos._exit(3)\n"})
        self.assertEqual((result["status"], result["module"]), ("skipped", "app.good"))

    def test_odd_files(self):
        self.write("app/__init__.py", 'print("MAPA {\\"imported\\": 99} Příliš žluťoučký kůň")\n')
        self.write("app/crlf.py",
                   '# -*- coding: utf-8 -*-\r\nTEXT = "Příliš žluťoučký kůň"\r\nif TEXT:\r\n    N = 1\r\n')
        self.write("app/tabs.py", "def f():\n\treturn 1\n")
        self.write("app/empty.py", "")
        self.write("app/syntax.py", "def f(:\n    pass\n")
        self.write("app/exits.py", "import sys\nsys.exit(2)\n")
        self.write("app/bom.py", "\ufeffVALUE = 1\n")
        self.write("app/not-a-name.py", "raise RuntimeError('cannot be imported by name')\n")
        changed = {"app/crlf.py": self.read("app/crlf.py") + "M = 2\r\n", "app/empty.py": "", "../outside.py": "x = 1",
                   "app/data.txt": "text", "app/tabs.py": None}
        result = runner.load_check(self.root, changed)
        self.assertEqual((result["status"], result["modules"], result["total"]), ("failed", 5, 7))
        found = {failure["module"]: failure for failure in result["failures"]}
        self.assertEqual(sorted(found), ["app.exits", "app.syntax"])
        self.assertEqual((found["app.syntax"]["path"], found["app.syntax"]["line"]), ("app/syntax.py", 1))
        self.assertEqual(found["app.syntax"]["text"], "Chyba v zápisu kódu.")
        self.assertEqual(found["app.exits"]["text"], "Program se sám ukončil.")

    def test_condition_of_the_program_is_not_a_test(self):
        self.write("app/__init__.py", "LIMIT = 5\nassert LIMIT > 10, 'LIMIT is not None'\n")
        failure = runner.load_check(self.root)["failures"][0]
        self.assertEqual((failure["type"], failure["line"]), ("AssertionError", 2))
        self.assertEqual(failure["text"], "Podmínka, kterou si program sám hlídá, neplatí: LIMIT is not None.")

    def test_summary_states_what_was_loaded(self):
        self.write("app/__init__.py", "")
        self.assertEqual(runner.load_check(self.root)["summary"], "Načetl se 1 soubor programu.")
        self.write("app/a.py", "")
        self.write("app/b.py", "")
        self.assertEqual(runner.load_check(self.root)["summary"], "Načetly se všechny 3 soubory programu.")
        self.write("app/c.py", "")
        self.write("app/d.py", "")
        self.assertEqual(runner.load_check(self.root)["summary"], "Načetlo se všech 5 souborů programu.")
        one = runner.load_check(self.root, {"app/a.py": "VALUE = 1 / 0\n"})
        self.assertEqual(one["summary"], "Načtení programu končí chybou na app/a.py ř. 1: Dělí se nulou.")
        two = runner.load_check(self.root, {"app/a.py": "VALUE = 1 / 0\n", "app/b.py": "\nVALUE = [][1]\n"})
        self.assertEqual(two["summary"], "Načtení programu končí chybou na 2 místech.")
        self.write("app/window.py", "import package_that_is_not_installed_anywhere\n")
        self.assertEqual(runner.load_check(self.root)["summary"],
                         "Načetlo se 5 z 6 souborů programu; 1 se nenačetl, protože v tomto Pythonu chybí "
                         "balíček package_that_is_not_installed_anywhere.")
        self.write("app/sheet.py", "import another_package_that_is_not_installed\n")
        self.assertTrue(runner.load_check(self.root)["summary"].endswith(
            "2 se nenačetly, protože v tomto Pythonu chybí balíčky another_package_that_is_not_installed "
            "a package_that_is_not_installed_anywhere."))
        skipped = runner.load_check(os.path.join(self.root, "nowhere"))
        self.assertEqual(skipped["summary"], "Projekt nemá balíčky Pythonu, načtení se nezkouší.")

    def test_changed_file_that_was_not_loaded_is_named(self):
        self.package()
        self.write("run.py", "import app\n")
        self.write("tests/test_app.py", "")
        self.write("app/window.py", "import package_that_is_not_installed_anywhere\nVALUE = 1\n")
        changed = {"run.py": "import app\nraise SystemExit(1)\n", "tests/test_app.py": "VALUE = 1 / 0\n",
                   "app/good.py": self.read("app/good.py"), "app/window.py": self.read("app/window.py") + "X = 2\n",
                   "notes.txt": "text"}
        result = runner.load_check(self.root, changed)
        # the check says nothing about a script, a test and a file that stopped at a missing package
        self.assertEqual(result["unchecked"], ["app/window.py", "run.py", "tests/test_app.py"])
        self.assertTrue(result["summary"].endswith(
            " Změny v souborech app/window.py, run.py a tests/test_app.py se tím neověřily."), result["summary"])
        one = runner.load_check(self.root, {"run.py": "import app\n"})
        self.assertEqual(one["summary"], "Načtení programu končí chybou na app/bad.py ř. 4: Program hledá „zz“ "
                                         "v seznamu a nenachází ho. Změna v souboru run.py se tím neověřila.")
        self.write("app/bad.py", "class Locked(Exception):\n    pass\n\n\nraise Locked('file is locked')\n")
        own = runner.load_check(self.root, {"run.py": "import app\n"})
        self.assertEqual(own["summary"], "Načtení programu končí chybou na app/bad.py ř. 5: Locked: file is locked. "
                                         "Změna v souboru run.py se tím neověřila.")
        many = runner.load_check(self.root, {"s%d.py" % number: "" for number in range(5)})
        self.assertTrue(many["summary"].endswith(
            " Změny v souborech s0.py, s1.py, s2.py a 2 dalších se tím neověřily."), many["summary"])
        self.assertEqual(runner.load_check(self.root)["unchecked"], [])
        self.write("only.py", "VALUE = 1\n")
        shutil.rmtree(os.path.join(self.root, "app"))
        self.assertEqual(runner.load_check(self.root, {"only.py": "VALUE = 2\n"})["unchecked"], ["only.py"])

    def test_changed_file_stopped_by_an_error_elsewhere_is_not_checked(self):
        # the error was there before the change: nothing new is reported, and the changed text never ran
        self.write("app/__init__.py", "")
        self.write("app/base.py", "VALUE = [1].index(2)\n")
        self.write("app/user.py", "from app import base\nRATE = 1\n")
        before = runner.load_check(self.root)
        after = runner.load_check(self.root, {"app/user.py": "from app import base\nRATE = 1 / 0\n"})
        self.assertEqual(runner.new_failures(before, after), [])
        self.assertEqual(after["unchecked"], ["app/user.py"])
        # a changed file in which the error itself is found was checked
        own = runner.load_check(self.root, {"app/base.py": "VALUE = [1].index(3)\n"})
        self.assertEqual((own["failures"][0]["path"], own["unchecked"]), ("app/base.py", []))

    def test_change_behind_an_error_that_was_there_before(self):
        # the file stops at its old error: nothing new is found, and the changed line below it never ran
        self.write("app/__init__.py", "")
        self.write("app/old.py", "FIRST = {}['rate']\nSECOND = 1\n")
        self.write("app/fine.py", "VALUE = 1\n")
        before = runner.load_check(self.root)
        after = runner.load_check(self.root, {"app/old.py": "FIRST = {}['rate']\nSECOND = 1 / 0\n",
                                              "app/fine.py": "VALUE = 2\n", "run.py": "import app\n"})
        self.assertEqual(after["changed"], ["app/fine.py", "app/old.py", "run.py"])
        self.assertEqual(runner.new_failures(before, after), [])
        self.assertEqual(runner.unverified(before, after), ["app/old.py", "run.py"])
        # an error that the change brought is what the check says about the file
        broken = runner.load_check(self.root, {"app/fine.py": "VALUE = [][0]\n"})
        self.assertEqual(len(runner.new_failures(before, broken)), 1)
        self.assertEqual(runner.unverified(before, broken), [])
        # without a check of the unchanged project it is not known which errors are old
        self.assertEqual(runner.unverified(None, broken), ["app/fine.py"])
        self.assertEqual(runner.unverified(None, None), [])
        self.assertEqual(runner.unverified({}, {"unchecked": 3}), [])

    def test_changed_text_that_was_never_read_is_not_checked(self):
        # Python has its own "json" loaded already: the folder of the project with that name is not what loads
        self.write("json/__init__.py", "VALUE = 1\n")
        result = runner.load_check(self.root, {"json/__init__.py": "VALUE = 1 / 0\n"})
        self.assertEqual((result["status"], result["unchecked"]), ("ok", ["json/__init__.py"]))

    def test_file_of_python_that_cannot_be_taken_is_named(self):
        self.package()
        self.write("app/bad.py", "POSITION = 0\n")
        result = runner.load_check(self.root, {"start.pyw": "import app\n", "app/good.py": None, "notes.txt": "x"})
        self.assertEqual((result["status"], result["unchecked"]), ("ok", ["app/good.py", "start.pyw"]))

    def test_new_failures_without_a_finished_check_before(self):
        self.write("app/__init__.py", "")
        self.write("app/window.py", "import package_that_is_not_installed_anywhere\n")
        self.write("app/bad.py", "VALUE = 1 / 0\n")
        after = runner.load_check(self.root,
                                  {"app/window.py": "import package_that_is_not_installed_anywhere\nX = 1\n"})
        self.assertEqual(after["missing"], ["package_that_is_not_installed_anywhere"])
        skipped = runner.load_check(os.path.join(self.root, "nowhere"))
        # which packages were missing before is not known: only what really fails is returned
        self.assertEqual([f["module"] for f in runner.new_failures(skipped, after)], ["app.bad"])
        self.assertEqual([f["module"] for f in runner.new_failures(None, after)], ["app.bad"])
        self.assertEqual(runner.new_failures(runner.load_check(self.root), after), [])

    def test_module_with_a_name_in_czech_that_never_ends(self):
        self.write("app/__init__.py", "")
        self.write("app/a.py", "VALUE = 1\n")
        self.write("app/žluť.py", "print('Příliš žluťoučký kůň')\nwhile True:\n    pass\n")
        result = runner.load_check(self.root, timeout=2)
        self.assertEqual((result["status"], result["module"]), ("skipped", "app.žluť"))

    def test_process_that_the_program_leaves_running(self):
        # it keeps the output open: the check must neither wait for it nor leave it behind
        note = os.path.join(self.temp, "pid.txt")
        self.write("app/__init__.py",
                   "import subprocess\nimport sys\n\n"
                   "HELPER = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                   "with open(%r, 'w') as handle:\n    handle.write(str(HELPER.pid))\n" % note)
        started = time.monotonic()
        result = runner.load_check(self.root, timeout=20)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual((result["status"], result["modules"]), ("ok", 1))
        self.assertTrue(gone(note))

    def test_folder_that_is_not_given(self):
        self.package()
        with in_folder(self.root):
            result = runner.load_check("")
        self.assertEqual((result["status"], result["total"], result["failures"]), ("skipped", 0, []))
        self.assertEqual(result["reason"], "Projekt nemá balíčky Pythonu, načtení se nezkouší.")

    def test_time_limit_that_is_not_a_time(self):
        self.write("app/__init__.py", "")
        for limit in (0, -5):
            self.assertEqual(runner.load_check(self.root, timeout=limit)["status"], "ok")
        self.assertEqual(runner.load_check(self.root, timeout="soon")["status"], "skipped")

    def test_path_written_with_backslashes(self):
        self.package()
        result = runner.load_check(self.root, {"app\\good.py": "raise KeyError('price')\n"})
        self.assertIn(("app/good.py", 1, "KeyError"), {(f["path"], f["line"], f["type"]) for f in result["failures"]})
        self.assertEqual(result["unchecked"], [])

    def test_installed_package_that_cannot_be_loaded(self):
        self.write("app/__init__.py", "")
        self.write("app/window.py",
                   "raise ImportError('DLL load failed while importing QtCore', name='PySide6.QtCore')\n")
        self.write("app/wrong.py", "from json import nothing_like_this\n")
        result = runner.load_check(self.root)
        self.assertEqual(result["missing"], ["PySide6"])
        self.assertEqual([(f["module"], f["type"]) for f in result["failures"]], [("app.wrong", "ImportError")])
        self.assertEqual(result["failures"][0]["text"], "V „json“ není nic jménem „nothing_like_this“.")

    def test_package_of_the_project_wins_over_an_installed_one(self):
        self.write("src/tool/__init__.py", "VALUE = 1\n")
        installed = os.path.join(self.temp, "installed", "tool")
        os.makedirs(installed)
        with open(os.path.join(installed, "__init__.py"), "w", encoding="utf-8") as handle:
            handle.write("raise RuntimeError('this is not the file of the project')\n")
        with mock.patch.dict(os.environ, {"PYTHONPATH": os.path.dirname(installed)}):
            result = runner.load_check(self.root, {"src/tool/__init__.py": "VALUE = 2\n"})
        self.assertEqual((result["status"], result["modules"], result["failures"]), ("ok", 1, []))

    def test_package_below_a_plain_folder(self):
        self.write("src/tool/__init__.py", "")
        self.write("src/tool/core.py", "VALUE = [][0]\n")
        self.write(".hidden/secret/__init__.py", "raise RuntimeError('hidden folders are skipped')\n")
        self.write("venv/lib/thing/__init__.py", "raise RuntimeError('environments are skipped')\n")
        result = runner.load_check(self.root)
        self.assertEqual((result["modules"], result["total"]), (1, 2))
        self.assertEqual([(f["module"], f["path"], f["line"]) for f in result["failures"]],
                         [("tool.core", "src/tool/core.py", 1)])


class DetectTests(Sandbox):
    def test_no_tests(self):
        result = runner.detect_tests(self.root, ["app/__init__.py", "app/good.py", "venv/lib/test_x.py"])
        self.assertEqual(result, {"runner": "", "count_files": 0, "reason": "V projektu nejsou testy."})
        self.assertEqual(runner.detect_tests(self.root, None)["runner"], "")

    def test_pytest_when_this_python_has_it(self):
        with mock.patch.object(runner, "_has_pytest", return_value=True):
            paths = ["app/x.py", "tests/test_a.py", "tests\\calc_test.py", "tests/data.py"]
            result = runner.detect_tests(self.root, paths)
        self.assertEqual(result, {"runner": "pytest", "count_files": 2, "reason": ""})

    def test_without_pytest(self):
        self.write("tests/test_plain.py", "import unittest\n")
        self.write("tests/test_other.py", "def test_x():\n    assert True\n")
        with mock.patch.object(runner, "_has_pytest", return_value=False):
            result = runner.detect_tests(self.root, ["tests/test_plain.py", "tests/test_other.py"])
            self.assertEqual(result, {"runner": "unittest", "count_files": 1, "reason": ""})
            result = runner.detect_tests(self.root, ["tests/test_other.py", "tests/test_gone.py"])
        self.assertEqual(result["runner"], "")
        self.assertEqual(result["reason"], "Testy projektu potřebují balíček pytest; v tomto Pythonu není.")

    def test_asks_the_given_python(self):
        self.assertEqual(runner._has_pytest(self.root, sys.executable), HAS_PYTEST)
        self.assertFalse(runner._has_pytest(self.root, os.path.join(self.temp, "no-python-here")))
        # a Python that does not start says nothing about its packages
        found = runner.detect_tests(self.root, ["tests/test_calc.py"], python=os.path.join(self.temp, "no-python-here"))
        self.assertEqual(found, {"runner": "", "count_files": 1, "reason": "Python se nepodařilo spustit."})


PYTEST_TESTS = """import pytest
from app import calc


def test_add():
    assert calc.add(1, 2) == 3


def test_wrong():
    assert calc.add(1, 2) == 4


def test_crash():
    calc.ratio(1, 0)


@pytest.mark.skip(reason="later")
def test_later():
    pass
"""


@unittest.skipUnless(HAS_PYTEST, "pytest is not installed")
class PytestRun(Sandbox):
    def setUp(self):
        super().setUp()
        self.write("app/__init__.py", "")
        self.write("app/calc.py", CALC)

    def run_tests(self, select=None, timeout=120.0) -> dict:
        run = runner.TestRun(self.root, "pytest", select, timeout=timeout)
        run.start()
        self.assertTrue(run.join(60))
        return run.state()

    def test_passed_expectation_and_crash(self):
        self.write("tests/test_calc.py", PYTEST_TESTS)
        state = self.run_tests()
        self.assertEqual(state["state"], "done")
        self.assertEqual((state["passed"], state["failed"], state["skipped"], state["total"]), (1, 2, 1, 4))
        wrong, crash = state["failures"]
        self.assertEqual((wrong["test"], wrong["path"], wrong["line"], wrong["kind"]),
                         ("test_wrong", "tests/test_calc.py", 10, "expectation"))
        self.assertEqual((wrong["expected"], wrong["actual"], wrong["place"]), ("4", "3", None))
        self.assertEqual((wrong["type"], wrong["text"]), ("AssertionError", "Test čekal 4, vyšlo 3."))
        self.assertEqual(wrong["id"], "tests/test_calc.py::test_wrong")
        self.assertEqual((crash["test"], crash["line"], crash["kind"]), ("test_crash", 14, "crash"))
        self.assertEqual(crash["place"], {"path": "app/calc.py", "line": 6})
        self.assertEqual((crash["type"], crash["message"], crash["text"]),
                         ("ZeroDivisionError", "division by zero", "Dělí se nulou."))
        self.assertEqual(state["summary"], "2 z 4 testů neprošly: 1 končí chybou, 1 čekal jiný výsledek.")
        self.assertEqual(len(state["groups"]), 2)
        self.assertEqual(self.leftovers(), [])

    def test_all_passed(self):
        self.write("tests/test_calc.py", "from app import calc\n\n\ndef test_add():\n    assert calc.add(1, 2) == 3\n")
        state = self.run_tests()
        self.assertEqual((state["state"], state["passed"], state["total"], state["failures"]), ("done", 1, 1, []))
        self.assertEqual(state["summary"], "1 test prošel.")

    def test_selection(self):
        self.write("tests/test_calc.py", PYTEST_TESTS)
        state = self.run_tests(["tests/test_calc.py::test_add", "tests/test_calc.py::test_crash", "--version", ""])
        self.assertEqual((state["state"], state["passed"], state["failed"], state["total"]), ("done", 1, 1, 2))
        self.assertEqual(state["summary"], "1 z 2 testů neprošel: končí chybou na app/calc.py ř. 6.")
        missing = self.run_tests(["tests/test_calc.py::test_nothing"])
        self.assertEqual(missing["state"], "error")
        self.assertEqual(missing["message"], "Vybraný test se nenašel: tests/test_calc.py::test_nothing.")

    def test_crashes_on_one_line_are_grouped(self):
        tests = "import pytest\nfrom app import calc\n\n\n@pytest.mark.parametrize('n', [1, 2, 3])\n" \
                "def test_ratio(n):\n    assert calc.ratio(n, 0) == 1\n\n\n" \
                "def test_none():\n    assert calc.add(None, 1) > 0\n"
        self.write("tests/test_calc.py", tests)
        state = self.run_tests()
        self.assertEqual((state["failed"], state["total"]), (4, 4))
        groups = state["groups"]
        self.assertEqual([(g["place"], len(g["tests"])) for g in groups],
                         [({"path": "app/calc.py", "line": 6}, 3), ({"path": "app/calc.py", "line": 2}, 1)])
        self.assertEqual(groups[1]["text"], "Počítá se s prázdnou hodnotou.")
        self.assertEqual(state["summary"], "4 testy neprošly: končí chybou na 2 místech.")

    def test_which_side_is_expected(self):
        tests = "from app import calc\n\nLIMIT = 5\n\n\n" \
                "def test_left():\n    assert 3 == calc.add(1, 1), 'note'\n\n\n" \
                "def test_both():\n    assert calc.add(1, 1) == calc.add(2, 2)\n\n\n" \
                "def test_second_part():\n    assert calc.add(1, 1) == 2 and calc.add('a', 'b') == 'ba'\n\n\n" \
                "def test_constant():\n    assert calc.add(1, 1) == LIMIT\n\n\n" \
                "def test_message():\n    assert calc.add(1, 1) > LIMIT\n"
        self.write("tests/test_calc.py", tests)
        found = {failure["test"]: failure for failure in self.run_tests()["failures"]}
        self.assertEqual((found["test_left"]["expected"], found["test_left"]["actual"]), ("3", "2"))
        self.assertEqual(found["test_left"]["text"], "Test čekal 3, vyšlo 2.")
        # two computed values: the test does not show which one it expects
        self.assertEqual((found["test_both"]["expected"], found["test_both"]["actual"]), (None, None))
        self.assertEqual((found["test_both"]["left"], found["test_both"]["right"]), ("2", "4"))
        self.assertEqual(found["test_both"]["text"], "Test porovnával 2 a 4; neshodují se.")
        self.assertEqual(found["test_second_part"]["text"], "Test čekal „ba“, vyšlo „ab“.")
        self.assertEqual((found["test_constant"]["expected"], found["test_constant"]["actual"]), ("5", "2"))
        self.assertEqual(found["test_message"]["kind"], "expectation")
        self.assertEqual(found["test_message"]["text"], "Podmínka testu neplatí: 2 > 5.")

    def test_condition_is_quoted_from_the_test(self):
        tests = "from app import calc\n\n\n" \
                "def test_truth():\n    assert calc.add(0, 0)\n\n\n" \
                "def test_second_part():\n    assert calc.add(1, 1) and str(calc.add(1, 1)).startswith('3')\n\n\n" \
                "def test_in():\n    assert 'x' in calc.add('a', 'b')\n\n\n" \
                "def test_long():\n" \
                "    assert calc.add('one\\ntwo\\n', 'three\\n') * 9 == 'one\\n2\\nthree\\n' * 9\n\n\n" \
                "def test_list():\n" \
                "    assert [calc.add(n, 1) for n in range(40)] == list(range(1, 30)) + [0] + list(range(31, 41))" \
                "\n\n\n" \
                "def test_dict():\n" \
                "    assert {'name': 'a' * 60, 'unit': calc.add('MW', 'h')} == {'name': 'a' * 60, 'unit': 'kg'}\n"
        self.write("tests/test_calc.py", tests)
        found = {failure["test"]: failure for failure in self.run_tests()["failures"]}
        # pytest prints only "assert 0": the condition as it stands in the test says more
        self.assertEqual(found["test_truth"]["text"], "Podmínka testu neplatí: calc.add(0, 0).")
        self.assertEqual(found["test_second_part"]["text"],
                         "Podmínka testu neplatí: str(calc.add(1, 1)).startswith('3').")
        self.assertEqual(found["test_in"]["text"], "Test hledal „x“ v „ab“ a nenašel.")
        self.assertEqual((found["test_in"]["left"], found["test_in"]["right"]), ("'x'", "'ab'"))
        # long values are printed shortened: the sentence shows the place that differs and says that it is a piece
        self.assertEqual(found["test_long"]["text"],
                         "Test čekal „2“, vyšlo „two“ (část delšího textu, ve které se liší).")
        self.assertEqual(found["test_list"]["text"], "Test čekal 0, vyšlo 30 (30. položka seznamu).")
        self.assertEqual(found["test_dict"]["text"],
                         "Test čekal {'unit': 'kg'}, vyšlo {'unit': 'MWh'} (položka slovníku, která se liší).")
        # the fields stay the whole values as they were printed, never a piece of them
        for name in ("test_long", "test_list", "test_dict"):
            self.assertIn("...", found[name]["expected"] + found[name]["actual"], name)
        self.assertTrue(found["test_long"]["expected"].startswith("'one"))
        self.assertTrue(found["test_list"]["actual"].startswith("[1, 2, 3"))
        self.assertEqual({failure["kind"] for failure in found.values()}, {"expectation"})

    def test_file_of_tests_with_its_own_name(self):
        self.write("pytest.ini", "[pytest]\npython_files = check_*.py\n")
        self.write("checks/check_calc.py", "from app import calc\n\n\ndef test_wrong():\n"
                                           "    assert calc.add(1, 2) == 4\n\n\n"
                                           "def test_crash():\n    calc.ratio(1, 0)\n")
        wrong, crash = self.run_tests()["failures"]
        self.assertEqual((wrong["kind"], wrong["path"], wrong["line"], wrong["place"]),
                         ("expectation", "checks/check_calc.py", 5, None))
        self.assertEqual((crash["kind"], crash["place"]), ("crash", {"path": "app/calc.py", "line": 6}))

    def test_error_raised_while_handling_another(self):
        self.write("app/calc.py", CALC + "\n\ndef safe(a, b):\n    try:\n        return ratio(a, b)\n"
                                         "    except ZeroDivisionError:\n        return {}['rate']\n")
        self.write("tests/test_calc.py",
                   "from app import calc\n\n\ndef test_safe():\n    assert calc.safe(1, 0) == 0\n")
        failure = self.run_tests()["failures"][0]
        self.assertEqual((failure["type"], failure["kind"]), ("KeyError", "crash"))
        self.assertEqual(failure["place"], {"path": "app/calc.py", "line": 13})
        self.assertEqual(failure["text"], "Ve slovníku chybí klíč „rate“.")

    def test_tests_that_do_not_load(self):
        self.write("tests/test_calc.py",
                   "from app import calc\nfrom app import broken\n\n\ndef test_add():\n    pass\n")
        self.write("app/broken.py", "NAMES = ['a']\n\nPOSITION = NAMES.index('b')\n")
        state = self.run_tests()
        self.assertEqual((state["state"], state["failed"]), ("done", 1))
        failure = state["failures"][0]
        self.assertEqual((failure["kind"], failure["path"], failure["line"]), ("load", "tests/test_calc.py", 2))
        self.assertEqual(failure["place"], {"path": "app/broken.py", "line": 3})
        self.assertEqual(failure["text"], "Program hledá „b“ v seznamu a nenachází ho.")
        self.assertEqual(state["summary"],
                         "1 soubor s testy se nenačetl: chyba na app/broken.py ř. 3; žádný test se nespustil.")

    def test_test_file_with_an_error_in_writing(self):
        self.write("tests/test_calc.py", "def test_add(:\n    pass\n")
        failure = self.run_tests()["failures"][0]
        self.assertEqual((failure["kind"], failure["type"], failure["line"]), ("load", "SyntaxError", 1))
        self.assertEqual(failure["text"], "Chyba v zápisu kódu.")

    def test_no_test_collected(self):
        self.write("tests/test_calc.py", "VALUE = 1\n")
        state = self.run_tests()
        self.assertEqual((state["state"], state["total"], state["summary"]), ("done", 0, "Žádný test se nespustil."))

    def test_expected_error_and_condition_of_the_program(self):
        self.write("app/calc.py", CALC + "\n\ndef positive(a):\n    assert a > 0, 'a must be positive'\n    return a\n")
        self.write("tests/test_calc.py",
                   "import pytest\nfrom app import calc\n\n\ndef test_raises():\n"
                   "    with pytest.raises(ZeroDivisionError):\n        calc.ratio(1, 1)\n\n\n"
                   "def test_inner():\n    calc.positive(0)\n")
        found = {failure["test"]: failure for failure in self.run_tests()["failures"]}
        self.assertEqual((found["test_raises"]["kind"], found["test_raises"]["place"]), ("expectation", None))
        self.assertEqual(found["test_raises"]["text"], "Test čekal chybu ZeroDivisionError; žádná nenastala.")
        self.assertEqual((found["test_inner"]["kind"], found["test_inner"]["place"]),
                         ("crash", {"path": "app/calc.py", "line": 10}))
        self.assertEqual(found["test_inner"]["text"],
                         "Podmínka, kterou si program sám hlídá, neplatí: a must be positive.")

    def test_settings_of_the_project_that_change_the_output(self):
        self.write("pytest.ini", "[pytest]\naddopts = -v\n")
        self.write("tests/test_calc.py", PYTEST_TESTS)
        state = self.run_tests()
        self.assertEqual((state["state"], state["passed"], state["failed"], state["skipped"], state["total"]),
                         ("done", 1, 2, 1, 4))

    def test_result_does_not_wait_for_the_end_of_python(self):
        # a program with windows may need seconds to end after the last test
        self.write("tests/conftest.py", "import atexit\nimport time\n\natexit.register(time.sleep, 3)\n")
        self.write("tests/test_calc.py", "def test_quick():\n    pass\n")
        run = runner.TestRun(self.root, "pytest")
        run.start()
        self.assertTrue(run.join(30))
        state = run.state()
        self.assertEqual((state["state"], state["summary"]), ("done", "1 test prošel."))
        self.assertFalse(run.wait(0))
        self.assertTrue(run.wait(30))
        self.assertEqual(run.state(), state)
        self.assertEqual(self.leftovers(), [])

    def test_python_that_fails_at_its_end_keeps_the_results(self):
        self.write("tests/conftest.py", "import atexit\nimport os\n\natexit.register(os._exit, 13)\n")
        self.write("tests/test_calc.py", "def test_quick():\n    pass\n\n\ndef test_other():\n    assert 1 == 2\n")
        state = self.run_tests()
        self.assertEqual((state["state"], state["passed"], state["failed"]), ("done", 1, 1))

    def test_cancel_stops_the_run(self):
        self.write("tests/test_calc.py",
                   "import time\n\n\ndef test_quick():\n    pass\n\n\ndef test_slow():\n    time.sleep(60)\n")
        run = runner.TestRun(self.root, "pytest")
        run.start()
        deadline = time.monotonic() + 30
        while run.state()["passed"] < 1 and time.monotonic() < deadline:
            time.sleep(0.05)
        running = run.state()
        self.assertEqual((running["state"], running["passed"]), ("running", 1))
        self.assertEqual(running["summary"], "Testy běží, hotovo 1.")
        started = time.monotonic()
        run.cancel()
        self.assertTrue(run.join(2))
        self.assertLess(time.monotonic() - started, 2)
        state = run.state()
        self.assertEqual((state["state"], state["summary"]), ("cancelled", "Testy byly zastaveny."))
        self.assertEqual(self.leftovers(), [])

    def test_comparison_inside_a_helper_has_its_own_sides(self):
        # the line of the test compares with 7; the comparison that failed is the one in the helper
        self.write("tests/conftest.py", "def same(a, b):\n    assert b == a\n    return 7\n")
        self.write("tests/test_calc.py", "from app import calc\nfrom conftest import same\n\n\n"
                                         "def test_helper():\n    assert same(calc.add(1, 1), 3) == 7\n")
        failure = self.run_tests()["failures"][0]
        self.assertEqual((failure["kind"], failure["line"], failure["left"], failure["right"]),
                         ("expectation", 6, "3", "2"))
        self.assertEqual((failure["expected"], failure["actual"]), (None, None))
        self.assertEqual(failure["text"], "Test porovnával 3 a 2; neshodují se.")

    def test_long_values_that_differ_where_they_are_not_printed(self):
        tests = "from app import calc\n\n\n" \
                "def test_text():\n    assert calc.add('x' * 300, 'A') == 'x' * 300 + 'B'\n\n\n" \
                "def test_longer():\n    assert list(range(40)) + [calc.add(1, 1)] == list(range(40))\n\n\n" \
                "def test_shorter():\n    assert [calc.add(n, 0) for n in range(38)] == list(range(40))\n\n\n" \
                "def test_both():\n" \
                "    assert [calc.add(n, 0) for n in range(41)] == [calc.add(n, 0) for n in range(40)]\n\n\n" \
                "def test_dots():\n    assert calc.add('Načítám', '...') == 'Hotovo...'\n\n\n" \
                "def test_whole():\n" \
                "    assert calc.add('Dodatek č. 1 ke smlouvě o dodávce plynu', ' 2026') == 'Dodatek'\n"
        self.write("tests/test_calc.py", tests)
        found = {failure["test"]: failure for failure in self.run_tests()["failures"]}
        text = found["test_text"]
        self.assertEqual(text["text"],
                         "Test čekal „xxxxxxxxxxB“, vyšlo „xxxxxxxxxxA“ (část delšího textu, ve které se liší).")
        self.assertGreater(len(text["expected"]), 20)
        self.assertTrue(text["expected"].endswith("B'") and text["actual"].endswith("A'"))
        # the two lists are printed the same: "expected X, got X" would say nothing
        self.assertEqual(found["test_longer"]["text"],
                         "Vyšel seznam o 1 položku delší, než test čekal (navíc je 2).")
        self.assertEqual(found["test_shorter"]["text"],
                         "Vyšel seznam o 2 položky kratší, než test čekal (chybí 38).")
        self.assertEqual(found["test_both"]["text"],
                         "Test porovnával dva seznamy; první je o 1 položku delší (navíc je 40).")
        self.assertEqual(found["test_dots"]["text"], "Test čekal „Hotovo...“, vyšlo „Načítám...“.")
        # a text that is only printed shortened is shown whole, and is not called a piece
        self.assertEqual(found["test_whole"]["text"],
                         "Test čekal „Dodatek“, vyšlo „Dodatek č. 1 ke smlouvě o dodávce plynu 2026“.")

    def test_colours_in_the_output_do_not_hide_the_result(self):
        self.write("pytest.ini", "[pytest]\naddopts = --color=yes -v\n")
        self.write("tests/conftest.py", "import atexit\nimport time\n\natexit.register(time.sleep, 3)\n")
        self.write("tests/test_calc.py", "import time\n\n\ndef test_quick():\n    pass\n\n\n"
                                         "def test_slow():\n    time.sleep(1.5)\n")
        run = runner.TestRun(self.root, "pytest")
        run.start()
        deadline = time.monotonic() + 30
        while run.state()["state"] == "running" and run.state()["passed"] < 1 and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual((run.state()["state"], run.state()["passed"]), ("running", 1))
        self.assertTrue(run.join(30))
        self.assertEqual(run.state()["summary"], "2 testy prošly.")
        self.assertFalse(run.wait(0))       # the result did not wait for the end of Python
        run.cancel()
        missing = self.run_tests(["tests/test_calc.py::test_nothing"])
        self.assertEqual(missing["message"], "Vybraný test se nenašel: tests/test_calc.py::test_nothing.")

    def test_run_that_stops_after_the_first_failure(self):
        tests = "def test_a():\n    assert 1 == 2\n\n\ndef test_b():\n    assert 1 == 3\n\n\n" \
                "def test_c():\n    pass\n"
        self.write("tests/test_calc.py", tests)
        self.assertEqual(self.run_tests()["stopped"], 0)
        self.write("pytest.ini", "[pytest]\naddopts = -x\n")
        state = self.run_tests()
        self.assertEqual((state["failed"], state["total"], state["stopped"]), (1, 1, 1))
        self.assertEqual(state["summary"], "1 test čekal jiný výsledek: test_a (tests/test_calc.py ř. 2). Po prvním "
                                           "neúspěšném testu se běh zastavil (nastavení projektu); další testy se "
                                           "nespouštěly.")
        self.write("pytest.ini", "[pytest]\naddopts = --maxfail=2\n")
        self.assertTrue(self.run_tests()["summary"].endswith(
            " Po 2 neúspěšných testech se běh zastavil (nastavení projektu); další testy se nespouštěly."))

    def test_test_that_fails_twice_is_one_test(self):
        self.write("tests/test_calc.py",
                   "import pytest\n\n\n@pytest.fixture\ndef thing():\n    yield 1\n"
                   "    raise RuntimeError('clean-up')\n\n\n"
                   "def test_a(thing):\n    assert thing == 2\n\n\ndef test_b():\n    pass\n")
        state = self.run_tests()
        self.assertEqual((state["passed"], state["failed"], state["total"], len(state["failures"])), (1, 1, 2, 1))
        self.assertEqual(state["summary"], "1 test čekal jiný výsledek: test_a (tests/test_calc.py ř. 11).")

    def test_test_marked_as_failing_that_passes(self):
        self.write("tests/test_calc.py", "import pytest\n\n\n@pytest.mark.xfail(strict=True)\n"
                                         "def test_known():\n    assert 1 == 1\n")
        failure = self.run_tests()["failures"][0]
        self.assertEqual((failure["kind"], failure["place"]), ("expectation", None))
        self.assertEqual(failure["text"], "Test je označený jako neprocházející, a prošel.")

    def test_editor_that_ends_during_a_run(self):
        self.write("tests/test_calc.py",
                   "import os\nimport time\n\n\ndef test_quick():\n    pass\n\n\ndef test_slow():\n"
                   "    with open(os.environ['NOTE'], 'w') as handle:\n        handle.write(str(os.getpid()))\n"
                   "    time.sleep(60)\n")
        folder = self.leave_during_a_run("pytest")
        self.assertTrue(gone(os.path.join(self.temp, "pid.txt")))
        self.assertEqual(os.listdir(folder), [])

    def test_cancel_before_start(self):
        self.write("tests/test_calc.py", "def test_quick():\n    pass\n")
        run = runner.TestRun(self.root, "pytest")
        run.cancel()
        run.start()
        self.assertTrue(run.join(10))
        self.assertEqual(run.state()["state"], "cancelled")

    def test_time_limit(self):
        self.write("tests/test_calc.py", "import time\n\n\ndef test_slow():\n    time.sleep(60)\n")
        state = self.run_tests(timeout=1.0)
        self.assertEqual(state["state"], "error")
        self.assertEqual(state["message"], "Testy běžely déle než 1 s a byly zastaveny.")


class RunWithoutPytest(Sandbox):
    def test_python_without_pytest(self):
        run = runner.TestRun(self.root, "pytest")
        state = run._finish(1, "/usr/bin/python3: No module named pytest\n", os.path.join(self.temp, "none.xml"))
        self.assertEqual(state["state"], "error")
        self.assertEqual(state["message"], "Testy projektu potřebují balíček pytest; v tomto Pythonu není.")

    def test_python_that_cannot_start(self):
        run = runner.TestRun(self.root, "unittest", python=os.path.join(self.temp, "no-python-here"))
        run.start()
        self.assertTrue(run.join(10))
        state = run.state()
        self.assertEqual(state["state"], "error")
        self.assertTrue(state["message"].startswith("Python se nepodařilo spustit."))

    def test_selection_with_nothing_to_run(self):
        # everything would run instead and the result would read as the result of the selection
        run = runner.TestRun(self.root, "pytest", ["--collect-only", "", None])
        run.start()
        self.assertTrue(run.join(10))
        self.assertEqual((run.state()["state"], run.state()["message"]), ("error", "Vybrané testy se nenašly."))

    def test_folder_that_is_not_given(self):
        # an empty path must not mean the folder the editor runs in
        self.write("test_here.py", "import unittest\n\n\nclass A(unittest.TestCase):\n"
                                   "    def test_a(self):\n        pass\n")
        for root in ("", os.path.join(self.root, "nowhere")):
            with in_folder(self.root):
                run = runner.TestRun(root, "unittest")
                run.start()
                self.assertTrue(run.join(30))
            self.assertEqual((run.state()["state"], run.state()["message"]), ("error", "Složka projektu neexistuje."))

    def test_colours_are_taken_out_of_the_output(self):
        self.assertEqual(runner._decode(b"\x1b[31m\x1b[1mERROR\x1b[0m: not found\r\n"), "ERROR: not found\n")

    def test_last_result_of_unittest_counts(self):
        output = "Ran 9 tests in 0.1s\n\nFAILED (failures=7)\n.\n" + "-" * 70 + "\nRan 2 tests in 0.5s\n\nOK\n"
        counts = runner._parse_unittest(self.root, output)
        self.assertEqual((counts["passed"], counts["failed"], counts["total"]), (2, 0, 2))
        self.assertIsNone(runner._parse_unittest(self.root, "Ran 9 tests in 0.1s\n\nOK\nRan 2 tests in 0.5s\n"))

    def test_odd_selection_and_time_limit(self):
        run = runner.TestRun(self.root, "unittest", "tests/test_calc.py", timeout="soon")
        self.assertEqual((run.select, run.timeout), (["tests/test_calc.py"], 600.0))
        odd = runner.TestRun(self.root, "unittest", 5, timeout=-1)
        self.assertEqual(odd.timeout, 600.0)
        odd.start()
        self.assertTrue(odd.join(10))
        self.assertEqual(odd.state()["message"], "Vybrané testy se nenašly.")

    def test_unknown_runner(self):
        run = runner.TestRun(self.root, "")
        self.assertEqual(run.state()["state"], "running")
        self.assertFalse(run.join(0))
        run.start()
        self.assertTrue(run.join(10))
        self.assertEqual((run.state()["state"], run.state()["message"]), ("error", "V projektu nejsou testy."))

    def test_result_file_that_is_not_complete(self):
        broken = self.write("result.xml", "<testsuites><testsuite><testcase")
        self.assertIsNone(runner._parse_junit(self.root, broken))
        run = runner.TestRun(self.root, "pytest")
        self.assertEqual(run._finish(-11, "Fatal Python error: Segmentation fault\n", broken)["message"],
                         "Testy skončily předčasně: Python se při nich ukončil.")
        self.assertIsNone(runner._parse_unittest(self.root, "Traceback\nno summary here"))

    def test_many_failures_in_one_long_file_of_tests(self):
        # the file of tests is read and searched once, not once for each failed test
        count = 1500
        self.write("tests/test_many.py", "".join(
            "def test_%d():\n    value = 'ž' * %d\n    assert value == %d\n\n\n" % (n, n, n) for n in range(count)))
        cases = "".join(
            '<testcase classname="tests.test_many" name="test_%d" file="tests/test_many.py" line="%d">'
            '<failure message="assert">tests/test_many.py:%d: in test_%d\n    assert value == %d\n'
            "E   assert 'x' == %d</failure></testcase>" % (n, n * 5, n * 5 + 3, n, n, n) for n in range(count))
        result = self.write("many.xml", "<testsuites><testsuite>" + cases + "</testsuite></testsuites>")
        started = time.monotonic()
        counts = runner._parse_junit(self.root, result)
        self.assertLess(time.monotonic() - started, 6)
        self.assertEqual((counts["failed"], counts["failures"][-1]["line"]), (count, (count - 1) * 5 + 3))
        self.assertEqual(counts["failures"][-1]["text"], "Test čekal %d, vyšlo „x“." % (count - 1))

    def test_condition_with_letters_of_many_bytes_is_quoted_whole(self):
        self.write("tests/test_text.py", "def test_a():\n    names = []\n"
                                         "    assert 'žluť' and '🙂' and names.count(\n        'kůň')  # ž\n")
        lines = "tests/test_text.py:3: in test_a\n    assert 'žluť' and '🙂' and names.count(\nE   AssertionError: " \
                "assert ('žluť' and '🙂' and 0)"
        case = '<testcase classname="tests.test_text" name="test_a" file="tests/test_text.py" line="0">' \
               '<failure message="x">%s</failure></testcase>' % lines
        result = self.write("one.xml", "<testsuites><testsuite>" + case + "</testsuite></testsuites>")
        failure = runner._parse_junit(self.root, result)["failures"][0]
        self.assertEqual(failure["text"], "Podmínka testu neplatí: names.count( 'kůň').")

    def test_complete_result_file_counts_whatever_the_end_of_python(self):
        complete = self.write("done.xml", '<testsuites><testsuite><testcase classname="tests.test_a" name="test_a" '
                                          'file="tests/test_a.py" line="0"/></testsuite></testsuites>')
        state = runner.TestRun(self.root, "pytest")._finish(-11, "Segmentation fault\n", complete)
        self.assertEqual((state["state"], state["summary"]), ("done", "1 test prošel."))


class LiveCounts(unittest.TestCase):
    @staticmethod
    def numbers(counts: dict) -> tuple:
        return counts["passed"], counts["failed"], counts["skipped"], counts["total"]

    def test_marks_of_pytest_arrive_one_by_one(self):
        live = runner._Live("pytest")
        self.assertEqual(self.numbers(live.feed("..")), (2, 0, 0, 0))
        self.assertEqual(self.numbers(live.feed(".F")), (3, 1, 0, 0))
        self.assertEqual(self.numbers(live.feed("s [ 5/12]\n.")), (4, 1, 1, 12))
        self.assertEqual(self.numbers(live.feed("x\n")), (4, 1, 2, 12))
        # the details of failures may contain anything
        self.assertEqual(self.numbers(live.feed("===== FAILURES =====\n....\nE   ...\n")), (4, 1, 2, 12))

    def test_long_forms_of_pytest(self):
        live = runner._Live("pytest")
        text = "===== test session starts =====\ncollected 5 items\n\n" \
               "tests/test_a.py::test_a PASSED   [1/5]\ntests/test_a.py::test_b[x y] FAILED   [2/5]\n" \
               "tests/test_a.py::test_c SKIPPED (later)   [3/5]\ntests/test_b.py .E   [5/5]\n"
        self.assertEqual(self.numbers(live.feed(text)), (2, 2, 1, 5))

    def test_first_line_that_arrives_in_pieces(self):
        live = runner._Live("pytest")
        live.feed("=======")
        live.feed("===== test session starts =====\n")
        self.assertEqual(self.numbers(live.feed("tests/test_a.py ..")), (2, 0, 0, 0))

    def test_lines_of_unittest(self):
        live = runner._Live("unittest")
        text = "test_a (t.A.test_a) ... ok\ntest_b (t.A.test_b) ... FAIL\ntest_c (t.A.test_c) ... skipped 'later'\n" \
               "test_d (t.A.test_d) ... printed by the program\nok\ntest_e (t.A.test_e) ... ERROR\n" \
               "test_f (t.A.test_f) ... "
        self.assertEqual(self.numbers(live.feed(text)), (2, 2, 1, 0))
        report = "ok\n\n" + "=" * 70 + "\nERROR: test_e (t.A.test_e)\n" + "-" * 70 + "\nok\n"
        self.assertEqual(self.numbers(live.feed(report)), (3, 2, 1, 0))


UNITTEST_TESTS = '''import unittest

from app import calc


class Calc(unittest.TestCase):
    def test_add(self):
        self.assertEqual(calc.add(1, 2), 3)

    def test_wrong(self):
        """The first line of this text is printed next to the name."""
        self.assertEqual(calc.add(1, 2), 4, "note")

    def test_crash(self):
        calc.ratio(1, 0)

    @unittest.skip("later")
    def test_later(self):
        pass
'''


class UnittestRun(Sandbox):
    def setUp(self):
        super().setUp()
        self.write("app/__init__.py", "")
        self.write("app/calc.py", CALC)

    def run_tests(self, select=None) -> dict:
        run = runner.TestRun(self.root, "unittest", select)
        run.start()
        self.assertTrue(run.join(60))
        return run.state()

    def check(self, state: dict, folder: str) -> None:
        self.assertEqual(state["state"], "done")
        self.assertEqual((state["passed"], state["failed"], state["skipped"], state["total"]), (1, 2, 1, 4))
        found = {failure["test"]: failure for failure in state["failures"]}
        crash, wrong = found["test_crash"], found["test_wrong"]
        self.assertEqual((crash["kind"], crash["path"], crash["line"]), ("crash", folder + "/test_calc.py", 15))
        self.assertEqual(crash["place"], {"path": "app/calc.py", "line": 6})
        self.assertEqual((crash["type"], crash["text"]), ("ZeroDivisionError", "Dělí se nulou."))
        self.assertEqual((wrong["kind"], wrong["line"], wrong["place"]), ("expectation", 12, None))
        self.assertEqual((wrong["left"], wrong["right"], wrong["expected"]), ("3", "4", None))
        self.assertEqual(crash["id"], folder + "/test_calc.py::Calc::test_crash")
        again = self.run_tests([crash["id"]])
        self.assertEqual((again["state"], again["failed"], again["total"]), ("done", 1, 1))
        self.assertEqual(wrong["text"], "Test porovnával 3 a 4; neshodují se.")
        self.assertEqual(state["summary"], "2 z 4 testů neprošly: 1 končí chybou, 1 čekal jiný výsledek.")
        self.assertEqual(self.leftovers(), [])

    def test_tests_in_a_package(self):
        self.write("checks/__init__.py", "")
        self.write("checks/test_calc.py", UNITTEST_TESTS)
        self.check(self.run_tests(), "checks")
        chosen = self.run_tests(["checks.test_calc.Calc.test_add", "checks.test_calc.Calc.test_crash"])
        self.assertEqual((chosen["passed"], chosen["failed"], chosen["total"]), (1, 1, 2))
        self.assertEqual(chosen["summary"], "1 z 2 testů neprošel: končí chybou na app/calc.py ř. 6.")

    def test_tests_in_a_plain_folder(self):
        self.write("tests/test_calc.py", UNITTEST_TESTS)
        self.check(self.run_tests(), "tests")

    def test_selection_by_file_and_by_the_form_of_pytest(self):
        self.write("tests/test_calc.py", UNITTEST_TESTS)
        self.write("tests/test_other.py", "import unittest\n\n\nclass Other(unittest.TestCase):\n"
                                          "    def test_other(self):\n        pass\n")
        whole = self.run_tests(["tests/test_calc.py"])
        self.assertEqual((whole["passed"], whole["failed"], whole["skipped"], whole["total"]), (1, 2, 1, 4))
        chosen = self.run_tests(["tests/test_calc.py::Calc::test_add", "tests\\test_other.py", "-v"])
        self.assertEqual((chosen["state"], chosen["summary"]), ("done", "2 testy prošly."))
        self.assertEqual(runner._unittest_name("checks.test_calc.Calc.test_add"), "checks.test_calc.Calc.test_add")
        self.assertEqual(runner._unittest_name("my tests/test_calc.py"), "my tests/test_calc.py")

    def test_parts_of_one_test(self):
        self.write("tests/test_calc.py",
                   "import unittest\nfrom app import calc\n\n\nclass Calc(unittest.TestCase):\n"
                   "    def test_sums(self):\n        for n in (1, 2, 3):\n            with self.subTest(n=n):\n"
                   "                self.assertEqual(calc.add(n, n), 2)\n")
        state = self.run_tests()
        self.assertEqual((state["state"], state["failed"], len(state["failures"])), ("done", 2, 2))
        self.assertEqual({(f["test"], f["kind"], f["line"]) for f in state["failures"]},
                         {("test_sums", "expectation", 9)})
        self.assertEqual(state["failures"][0]["text"], "Test porovnával 4 a 2; neshodují se.")

    def test_result_does_not_wait_for_the_end_of_python(self):
        self.write("tests/test_calc.py",
                   "import atexit\nimport time\nimport unittest\n\natexit.register(time.sleep, 3)\n\n\n"
                   "class A(unittest.TestCase):\n    def test_a(self):\n        pass\n")
        run = runner.TestRun(self.root, "unittest")
        run.start()
        self.assertTrue(run.join(30))
        state = run.state()
        self.assertEqual((state["state"], state["summary"]), ("done", "1 test prošel."))
        self.assertFalse(run.wait(0))
        self.assertTrue(run.wait(30))
        self.assertEqual(run.state(), state)

    def test_error_raised_while_handling_another(self):
        self.write("app/calc.py", CALC + "\n\ndef safe(a, b):\n    try:\n        return ratio(a, b)\n"
                                         "    except ZeroDivisionError:\n        return {}['rate']\n")
        self.write("tests/test_calc.py", "import unittest\nfrom app import calc\n\n\nclass A(unittest.TestCase):\n"
                                         "    def test_safe(self):\n        calc.safe(1, 0)\n")
        failure = self.run_tests()["failures"][0]
        self.assertEqual((failure["type"], failure["kind"], failure["line"]), ("KeyError", "crash", 7))
        self.assertEqual(failure["place"], {"path": "app/calc.py", "line": 13})
        self.assertEqual(failure["text"], "Ve slovníku chybí klíč „rate“.")

    def test_tests_that_do_not_load(self):
        self.write("tests/test_calc.py", "import unittest\nfrom app import nothing\n")
        state = self.run_tests()
        self.assertEqual((state["state"], state["failed"]), ("done", 1))
        failure = state["failures"][0]
        self.assertEqual((failure["kind"], failure["path"], failure["line"]), ("load", "tests/test_calc.py", 2))
        self.assertEqual(failure["text"], "V „app“ není nic jménem „nothing“.")
        self.assertEqual(state["summary"], "1 soubor s testy se nenačetl: chyba na tests/test_calc.py ř. 2; "
                                           "žádný test se nespustil.")

    def test_words_of_a_result_printed_by_a_test(self):
        self.write("tests/test_calc.py",
                   "import sys\nimport time\nimport unittest\n\n\nclass A(unittest.TestCase):\n"
                   "    def test_a(self):\n"
                   "        sys.stderr.write('Ran 3 tests in 0.1s\\n\\nFAILED (failures=9)\\n')\n"
                   "        sys.stderr.flush()\n        time.sleep(1)\n\n"
                   "    def test_b(self):\n        self.assertEqual(1, 2)\n")
        state = self.run_tests()
        self.assertEqual((state["state"], state["passed"], state["failed"], state["total"]), ("done", 1, 1, 2))

    def test_failed_preparation_of_a_class_can_be_run_again(self):
        self.write("tests/test_calc.py",
                   "import unittest\n\n\nclass A(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n"
                   "        raise RuntimeError('no data')\n\n    def test_a(self):\n        pass\n\n\n"
                   "def setUpModule():\n    pass\n")
        failure = self.run_tests()["failures"][0]
        self.assertEqual((failure["test"], failure["id"], failure["line"]), ("setUpClass", "tests/test_calc.py::A", 7))
        again = self.run_tests([failure["id"]])
        self.assertEqual((again["state"], again["failed"]), ("done", 1))
        self.write("tests/test_calc.py", "import unittest\n\n\ndef setUpModule():\n    raise RuntimeError('no data')\n"
                                         "\n\nclass A(unittest.TestCase):\n    def test_a(self):\n        pass\n")
        self.assertEqual(self.run_tests()["failures"][0]["id"], "tests/test_calc.py")

    def test_words_that_unittest_adds_to_a_comparison(self):
        self.write("tests/test_calc.py",
                   "import unittest\nfrom app import calc\n\n\nclass A(unittest.TestCase):\n"
                   "    def test_near(self):\n        self.assertAlmostEqual(calc.add(0.5, 0.25), 0.5)\n\n"
                   "    def test_list(self):\n        self.assertEqual([calc.add(1, 1)], [3])\n\n"
                   "    def test_more(self):\n        self.assertGreater(calc.add(1, 1), 5)\n\n"
                   "    def test_error(self):\n        with self.assertRaises(ValueError):\n"
                   "            calc.add(1, 1)\n")
        found = {failure["test"]: failure["text"] for failure in self.run_tests()["failures"]}
        self.assertEqual(found, {"test_near": "Test porovnával 0.75 a 0.5; neshodují se.",
                                 "test_list": "Test porovnával [2] a [3]; neshodují se.",
                                 "test_more": "Podmínka testu neplatí: 2 > 5.",
                                 "test_error": "Test čekal chybu ValueError; žádná nenastala."})

    def test_editor_that_ends_during_a_run(self):
        self.write("tests/test_calc.py",
                   "import os\nimport time\nimport unittest\n\n\nclass A(unittest.TestCase):\n"
                   "    def test_a(self):\n        pass\n\n    def test_b(self):\n"
                   "        with open(os.environ['NOTE'], 'w') as handle:\n            handle.write(str(os.getpid()))\n"
                   "        time.sleep(60)\n")
        self.leave_during_a_run("unittest")
        self.assertTrue(gone(os.path.join(self.temp, "pid.txt")))

    def test_all_passed_and_none(self):
        self.write("tests/test_calc.py", "import unittest\n\n\nclass A(unittest.TestCase):\n"
                                         "    def test_a(self):\n        pass\n\n    def test_b(self):\n        pass\n")
        state = self.run_tests()
        self.assertEqual((state["state"], state["summary"]), ("done", "2 testy prošly."))
        self.write("tests/test_calc.py", "import unittest\n")
        self.assertEqual(self.run_tests()["summary"], "Žádný test se nespustil.")


if __name__ == "__main__":
    unittest.main()
