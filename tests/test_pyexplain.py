"""What one line of Python is: kind of the line, blocks around it, signs, origin of names, calls and defaults."""
import unittest

from codemap import pyexplain

SETTINGS = '''"""Values of the shop."""
LIMIT = 1000          # from which price the discount applies
TOLERANCE = 0.002
RATES = {
    "basic": 21,
    "low": 12,
}
WAYS = ["cash", "card"]
'''

TOOLS = '''"""Small helpers."""
from dataclasses import dataclass, field


def to_float(value) -> float | None:
    """Number written in a text. Empty for anything else."""
    return float(value) if value else None


@dataclass
class Check:
    name: str                       # what is checked
    errors: list = field(default_factory=list)      # the import cannot continue
    decimals: int = 1               # places shown


def ratio(rows: list, coefficient: float, tolerance: float = 0.5) -> list:
    return [row for row in rows if row > coefficient + tolerance]
'''

WORK = '''"""The work."""
from datetime import datetime

from . import settings
from .settings import LIMIT, TOLERANCE
from .tools import Check, ratio, to_float


def limit(rows: list, small: float = TOLERANCE) -> list:
    return ratio(rows, 1.0, tolerance=small)


def check(rows: list[dict], today: datetime) -> Check:
    found = Check("import",
                  decimals=2)
    total = 0
    for row in rows:
        amount = to_float(row.get("amount"))
        if amount is not None and amount >= LIMIT:
            total += amount
        elif amount is None or not row:
            found.errors.append("A line has no amount.")
        else:
            continue
    first = datetime(today.year, today.month, 1)
    names = [row["name"] for row in rows if row]
    label = f"{total} of {settings.LIMIT}"
    try:
        limit(rows)
    except ValueError:
        return found
    return found if any(r > 1 for r in names) else None
'''

SOURCES = {"shop/settings.py": SETTINGS, "shop/tools.py": TOOLS, "shop/work.py": WORK,
           "tests/test_work.py": "from shop.work import limit\n\n\ndef test_limit():\n    assert limit([1]) == []\n"}


def line_of(text: str, start: str) -> int:
    for index, line in enumerate(text.split("\n")):
        if line.strip().startswith(start):
            return index + 1
    raise AssertionError(start)


def explain(start: str, path: str = "shop/work.py") -> dict:
    text = SOURCES[path]
    return pyexplain.explain(text, line_of(text, start), SOURCES, path)


def origin(found: dict, name: str) -> str:
    return next(item["origin"] for item in found["names"] if item["name"] == name)


class ExplainTest(unittest.TestCase):
    def setUp(self):
        pyexplain._STRICT = True
        self.addCleanup(setattr, pyexplain, "_STRICT", False)

    def test_no_code_gives_nothing(self):
        self.assertEqual(pyexplain.explain(WORK, 3, SOURCES, "shop/work.py"), {})          # blank line
        self.assertEqual(pyexplain.explain("# note\nx = 1\n", 1), {})
        self.assertEqual(pyexplain.explain("x = (\n", 1), {})
        self.assertEqual(pyexplain.explain(WORK, 999, SOURCES, "shop/work.py"), {})
        self.assertEqual(pyexplain.explain(None, 1), {})

    def test_assignment_of_a_call(self):
        found = explain("first = datetime")
        self.assertEqual(found["title"], "Uložení hodnoty")
        self.assertEqual(found["text"], "Do first se uloží výsledek datetime(today.year, today.month, 1).")
        self.assertEqual(found["where"], [{"text": "funkce check", "line": line_of(WORK, "def check")}])
        self.assertIn("součást Pythonu (modul datetime)", origin(found, "datetime"))
        self.assertIn("vstup funkce check", origin(found, "today"))

    def test_condition_with_signs_and_names(self):
        found = explain("if amount is not None")
        self.assertEqual(found["title"], "Podmínka")
        self.assertEqual(found["text"], "Odsazené řádky pod ní se provedou, jen když platí: "
                                        "amount is not None and amount >= LIMIT.")
        self.assertEqual(found["signs"][:2], ["and – a zároveň", "is not None – hodnota je vyplněná"])
        self.assertTrue(found["signs"][2].startswith(">= – je větší nebo stejné"))
        self.assertEqual(origin(found, "amount"), "naposledy nastaveno na ř. %d" % line_of(WORK, "amount = to_float"))
        self.assertEqual(origin(found, "LIMIT"), "hodnota načtená z shop.settings, ř. 2: 1000")
        limit = next(item for item in found["names"] if item["name"] == "LIMIT")
        self.assertEqual(limit["target"], {"path": "shop/settings.py", "line": 2})
        self.assertEqual([item["text"] for item in found["where"]], ["funkce check", "pro každou položku: for row in rows"])

    def test_branches(self):
        found = explain("elif amount is None")
        self.assertEqual(found["title"], "Další podmínka")
        self.assertIn("is None – hodnota chybí", found["signs"])
        self.assertIn("or – nebo", found["signs"])
        self.assertIn("not – ne (obrací, zda podmínka platí)", found["signs"])
        self.assertEqual(explain("else:")["title"], "Jinak")
        found = explain("continue")
        self.assertEqual(found["title"], "Další položka")
        self.assertTrue(found["where"][-1]["text"].startswith("jen když neplatí: elif"))

    def test_adding_and_appending(self):
        found = explain("total += amount")
        self.assertEqual(found["title"], "Přičtení k hodnotě")
        self.assertEqual(found["text"], "K total se přičte amount.")
        self.assertTrue(found["signs"][0].startswith("+= – přičte"))
        found = explain("found.errors.append")
        self.assertEqual(found["title"], "Přidání do seznamu")
        self.assertEqual(found["text"], 'Na konec seznamu found.errors se přidá text "A line has no amount.".')
        self.assertEqual(origin(found, "found.errors"), "položka třídy Check (seznam): the import cannot continue")

    def test_function_of_another_file(self):
        found = explain("amount = to_float")
        self.assertEqual(origin(found, "to_float"), "funkce načtená z shop.tools: Number written in a text. "
                                                    "Může vrátit prázdnou hodnotu.")
        self.assertEqual(origin(found, "row"), "položka z rows, ř. %d" % line_of(WORK, "for row in rows"))
        self.assertEqual(found["call"]["callee"], "to_float")
        self.assertEqual(found["call"]["args"], [{"name": "value", "value": 'row.get("amount")', "comment": ""}])
        self.assertEqual([item["name"] for item in found["helpers"]], ["ratio", "to_float"])
        self.assertTrue(found["helpers"][1]["optional"])

    def test_continued_call_names_its_inputs(self):
        found = explain("decimals=2)")
        self.assertEqual(found["title"], "Uložení hodnoty (pokračování z ř. %d)" % line_of(WORK, "found = Check"))
        self.assertTrue(found["text"].startswith("Řádek je pokračování zápisu Check(…) z ř."))
        self.assertEqual(found["call"]["args"], [
            {"name": "name", "value": '"import"', "comment": "what is checked"},
            {"name": "decimals", "value": "2", "comment": "places shown"}])

    def test_loop_comprehension_and_text_with_values(self):
        found = explain("for row in rows")
        self.assertEqual(found["title"], "Opakování pro každou položku")
        self.assertIn("jednou pro každou položku z rows", found["text"])
        found = explain("names = [row")
        self.assertTrue(any(sign.startswith("[… for row in rows]") for sign in found["signs"]))
        self.assertTrue(any(sign.startswith('row["name"] – položka „name“') for sign in found["signs"]))
        self.assertEqual(origin(found, "row"), "položka z rows (platí jen uvnitř tohoto zápisu)")
        found = explain("label = f")
        self.assertTrue(any(sign.startswith('f"…{x}…"') for sign in found["signs"]))
        self.assertEqual(origin(found, "settings.LIMIT"), "hodnota načtená z shop.settings, ř. 2: 1000")
        self.assertTrue(origin(found, "settings").startswith("soubor projektu shop/settings.py"))

    def test_try_except_and_return(self):
        self.assertEqual(explain("try:")["title"], "Pokus")
        found = explain("except ValueError")
        self.assertEqual(found["title"], "Zachycení chyby")
        self.assertIn("ValueError", found["text"])
        found = explain("return found if any")
        self.assertEqual(found["title"], "Výsledek funkce")
        self.assertTrue(any(sign.startswith("any(… for r in names) – platí, když to platí aspoň pro jednu") for sign in found["signs"]))
        self.assertIn("A if podmínka else B – A, když podmínka platí, jinak B", found["signs"])
        found = explain("return found", "shop/work.py")
        self.assertEqual(found["where"][-1]["text"], "jen při chybě: except ValueError")

    def test_collections(self):
        found = explain("RATES = {", "shop/settings.py")
        self.assertEqual(found["title"], "Slovník")
        self.assertIn("dvojice klíč: hodnota", found["text"])
        found = explain('"low": 12', "shop/settings.py")
        self.assertEqual(found["title"], "Slovník (pokračování z ř. 4)")
        self.assertEqual(found["text"], 'Dvojice slovníku: klíč "low", hodnota 12.')
        self.assertEqual(explain("WAYS = [", "shop/settings.py")["title"], "Seznam")

    def test_field_with_a_kind_and_a_default(self):
        found = explain("decimals: int = 1", "shop/tools.py")
        self.assertEqual(found["text"], "Do decimals se uloží 1. „int“ je druh hodnoty (celé číslo), ne název.")
        self.assertEqual(found["defaults"][0]["name"], "decimals")
        self.assertIn("Jediné volání (check, shop/work.py ř. %d) předává vlastní hodnotu: 2" % line_of(WORK, "found = Check"),
                      found["defaults"][0]["text"])

    def test_defaults_of_a_function(self):
        found = explain("def ratio", "shop/tools.py")
        self.assertEqual(found["title"], "Začátek funkce")
        self.assertEqual(len(found["defaults"]), 1)
        self.assertEqual(found["defaults"][0]["value"], "0.5")
        self.assertIn("předává vlastní hodnotu: small; výchozí hodnota se tedy nepoužije.", found["defaults"][0]["text"])
        found = explain("def limit")
        self.assertIn("Jediné volání (check, shop/work.py ř. %d) vlastní hodnotu nepředává; výchozí tam platí."
                      % line_of(WORK, "limit(rows)"), found["defaults"][0]["text"])

    def test_number_that_is_only_an_unused_default(self):
        sources = dict(SOURCES)
        sources["shop/work.py"] = WORK.replace("limit(rows)", "limit(rows, 0.1)")
        text = sources["shop/work.py"]
        found = pyexplain.unused_defaults(sources)
        self.assertEqual([(item["path"], item["name"], item["function"], item["parameter"]) for item in found],
                         [("shop/settings.py", "TOLERANCE", "limit", "small")])
        self.assertTrue(found[0]["text"].endswith("Změna této hodnoty se v programu neprojeví."))
        here = pyexplain.explain(SETTINGS, 3, sources, "shop/settings.py")
        self.assertIn("Změna této hodnoty se v programu neprojeví.", here["text"])
        self.assertEqual(pyexplain.unused_defaults(SOURCES), [])           # one call relies on the default
        for more in ("\n\nSAME = limit\n",                                # the function under another name
                     "\n\ndef other():\n    return TOLERANCE * 2\n",     # the number read elsewhere
                     "\n\nNAMES = ['TOLERANCE']\n"):                      # the number found by its name
            changed = dict(sources)
            changed["shop/work.py"] = text + more
            self.assertEqual(pyexplain.unused_defaults(changed), [], more)
        self.assertNotIn("neprojeví", pyexplain.explain(SETTINGS, 3, SOURCES, "shop/settings.py")["text"])
        self.assertNotIn("neprojeví", pyexplain.explain(SETTINGS, 2, sources, "shop/settings.py")["text"])
        del text

    def test_every_line_of_the_sources_is_explained_without_an_error(self):
        for path, text in SOURCES.items():
            for number in range(0, text.count("\n") + 3):
                self.assertIsInstance(pyexplain.explain(text, number, SOURCES, path), dict)

    def test_a_file_alone_and_odd_texts(self):
        found = pyexplain.explain("import os\nx = os.sep\nprint(len(x), y)\n", 3)
        self.assertEqual(found["title"], "Volání funkce")
        self.assertEqual(origin(found, "len"), "součást Pythonu: počet položek")
        self.assertEqual(origin(found, "y"), "v tomto souboru se nenastavuje; původ aplikace neurčila")
        self.assertEqual(pyexplain.explain("\ufeffx = 1\r\ny = 'ž' + x\r\n", 2)["title"], "Uložení hodnoty")


if __name__ == "__main__":
    unittest.main()
