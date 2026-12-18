"""What the editor says about an edit and checks before writing it: values with roles, the same text
elsewhere, the load check, the tests of the project, the search by what a hit is, the request for an assistant."""
import os
import shutil
import tempfile
import time
import unittest

from codemap import assist, history
from codemap.project import Project, ProjectError

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples", "obchod")


class Workspace(unittest.TestCase):
    """A throwaway copy of the example project; saved versions go to a throwaway home folder."""

    def setUp(self):
        self.temp = tempfile.mkdtemp(prefix="codemap_assist_")
        self.root = os.path.join(self.temp, "obchod")
        shutil.copytree(EXAMPLE, self.root, ignore=shutil.ignore_patterns("__pycache__"))
        self.old_home = os.environ.get("MAPA_KODU_HOME")
        os.environ["MAPA_KODU_HOME"] = os.path.join(self.temp, "home")
        self.project = Project(self.root)
        self.project.graph()
        self.assist = self.project.assist

    def tearDown(self):
        self.assist.tests_cancel()
        if self.old_home is None:
            os.environ.pop("MAPA_KODU_HOME", None)
        else:
            os.environ["MAPA_KODU_HOME"] = self.old_home
        shutil.rmtree(self.temp, ignore_errors=True)

    def read(self, path: str) -> str:
        with open(os.path.join(self.root, path), encoding="utf-8", newline="") as handle:
            return handle.read()

    def write(self, path: str, text: str) -> None:
        with open(os.path.join(self.root, path), "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def line_of(self, path: str, part: str) -> int:
        lines = self.project.source(path)["text"].split("\n")
        return next(index for index, line in enumerate(lines, 1) if part in line)

    def replace(self, path: str, old: str, new: str, force: bool = False, also=()) -> dict:
        source = self.project.source(path)
        number = self.line_of(path, old)
        line = source["text"].split("\n")[number - 1]
        result = self.project.save(path, number, number, line.replace(old, new), source["digest"], force, "", also)
        if result.get("ok"):
            self.project.graph()
        return result


class ValuesTest(Workspace):
    def test_roles_names_and_other_places_of_a_text(self):
        lines = len(self.project.source("obchod/nastaveni.py")["text"].split("\n"))
        found = self.assist.values("obchod/nastaveni.py", 1, lines)
        self.assertTrue(found["ok"])
        by_line = {}
        for item in found["literals"]:
            by_line.setdefault(item["line"], []).append(item)
        name = by_line[self.line_of("obchod/nastaveni.py", "NAZEV_OBCHODU =")][0]
        self.assertEqual((name["kind"], name["name"], name["role"], name["same"], name["sought"]),
                         ("text", "NAZEV_OBCHODU", "value", 0, 0))
        key = by_line[self.line_of("obchod/nastaveni.py", '"poštou"')][0]
        self.assertEqual((key["role"], key["group"]), ("key", "DOPRAVA"))
        self.assertEqual(key["sought"], 1, "the key is written once more, where the program asks for it")
        free = by_line[self.line_of("obchod/nastaveni.py", '"kurýrem"')][0]
        self.assertEqual((free["same"], free["sought"]), (0, 0))
        self.assertEqual({item["name"] for item in found["containers"]}, {"ZPUSOBY_PLATBY", "DOPRAVA"})

    def test_the_place_that_asks_for_a_key_knows_about_the_key(self):
        line = self.line_of("obchod/aplikace.py", 'cena_dopravy("poštou")')
        found = self.assist.values("obchod/aplikace.py", line, line)
        asked = next(item for item in found["literals"] if item["kind"] == "text" and item["role"] == "arg"
                     and item["name"] == "zpusob")
        self.assertEqual(asked["sought"], 1)

    def test_values_of_an_unsaved_text_and_of_broken_code(self):
        line = self.line_of("obchod/nastaveni.py", "MENA =")
        found = self.assist.values("obchod/nastaveni.py", line, line, 'MENA = "poštou"')
        self.assertEqual(found["literals"][0]["sought"], 1)
        broken = self.assist.values("obchod/nastaveni.py", line, line, 'MENA = ("Kč"')
        self.assertFalse(broken["ok"])

    def test_other_languages_have_no_facts(self):
        self.assertEqual(self.assist.values("README.md", 1, 3), {"ok": True, "literals": [], "containers": []})

    def test_adding_an_item_keeps_the_notation(self):
        source = self.project.source("obchod/nastaveni.py")["text"]
        count = len(source.split("\n"))
        line = self.line_of("obchod/nastaveni.py", "ZPUSOBY_PLATBY =")
        added = self.assist.add_item("obchod/nastaveni.py", line, line, source.split("\n")[line - 1], line, "převodem")
        self.assertEqual(added["text"], 'ZPUSOBY_PLATBY = ["hotově", "kartou", "převodem"]')
        start = self.line_of("obchod/nastaveni.py", "DOPRAVA =")
        added = self.assist.add_item("obchod/nastaveni.py", 1, count, source, start, "45", "výdejnou")
        self.assertIn('    "výdejnou": 45,', added["text"].split("\n"))
        self.assertEqual(len(added["text"].split("\n")), count + 1)
        with self.assertRaises(ProjectError):
            self.assist.add_item("obchod/nastaveni.py", 1, count, source, start, "45")
        with self.assertRaises(ProjectError):
            self.assist.add_item("obchod/nastaveni.py", 1, count, source, 1, "x")


class SaveTest(Workspace):
    def test_a_changed_text_gets_a_receipt(self):
        result = self.replace("obchod/nastaveni.py", "Obchod U Mapy", "Obchod Na Rohu")
        self.assertTrue(result["ok"])
        self.assertEqual(result["change"]["kind"], "text")
        self.assertIn("Obchod Na Rohu", result["change"]["sentence"])
        self.assertEqual(result["load"]["status"], "ok")
        self.assertEqual(result["twins"][0]["places"], [])
        entry = history.find(self.root, result["history"])
        self.assertEqual(entry["path"], "obchod/nastaveni.py")
        self.assertIn("Obchod Na Rohu", entry["label"])
        self.assertTrue(result["runs"])

    def test_a_key_changed_in_one_place_needs_a_confirmation(self):
        before = self.read("obchod/nastaveni.py")
        result = self.replace("obchod/nastaveni.py", '"poštou"', '"balíkem"')
        self.assertFalse(result["ok"])
        self.assertTrue(all(item["severity"] == "warning" for item in result["problems"]))
        self.assertTrue(any("aplikace.py" in item["message"] for item in result["problems"]))
        self.assertEqual(self.read("obchod/nastaveni.py"), before)
        places = result["twins"][0]["places"]
        program = [place for place in places if not place["test"]]
        self.assertEqual([(place["path"], place["replaceable"]) for place in program], [("obchod/aplikace.py", True)])
        self.assertTrue(any(place["test"] for place in places), "the test that uses the text is listed apart")

    def test_the_same_text_is_changed_in_all_picked_places_at_once(self):
        first = self.replace("obchod/nastaveni.py", '"poštou"', '"balíkem"')
        place = next(place for place in first["twins"][0]["places"] if not place["test"])
        also = [{"path": place["path"], "line": place["line"], "col": place["col"]}]
        result = self.replace("obchod/nastaveni.py", '"poštou"', '"balíkem"', True, also)
        self.assertTrue(result["ok"])
        self.assertIn('"balíkem": 89', self.read("obchod/nastaveni.py"))
        self.assertIn('cena_dopravy("balíkem")', self.read("obchod/aplikace.py"))
        self.assertIn("obchod/aplikace.py", result["also"])
        self.assertEqual(result["load"]["status"], "ok")
        paths = [entry["path"] for entry in history.listing(self.root)]
        self.assertEqual(sorted(paths), ["obchod/aplikace.py", "obchod/nastaveni.py"])
        self.assertIn('"poštou"', self.read("tests/test_ceny.py"), "tests are not rewritten unless picked")

    def test_a_place_that_no_longer_holds_the_text_stops_the_whole_save(self):
        before = self.read("obchod/nastaveni.py")
        with self.assertRaises(ProjectError):
            self.replace("obchod/nastaveni.py", '"poštou"', '"balíkem"', True,
                         [{"path": "obchod/aplikace.py", "line": 1, "col": 0}])
        self.assertEqual(self.read("obchod/nastaveni.py"), before)
        self.assertEqual(history.listing(self.root), [])

    def test_a_change_that_stops_the_program_from_loading_needs_a_confirmation(self):
        before = self.read("obchod/kosik.py")
        result = self.replace("obchod/kosik.py", "from .zbozi import Zbozi, najdi_zbozi",
                              "from .zbozi import Zbozi, najdi_zbozi, neni_tam")
        self.assertFalse(result["ok"])
        self.assertTrue(any("nenačetl" in item["message"] for item in result["problems"]))
        self.assertTrue(all(item["severity"] == "warning" for item in result["problems"]))
        self.assertEqual(self.read("obchod/kosik.py"), before)
        forced = self.replace("obchod/kosik.py", "from .zbozi import Zbozi, najdi_zbozi",
                              "from .zbozi import Zbozi, najdi_zbozi, neni_tam", True)
        self.assertTrue(forced["ok"])
        self.assertEqual(forced["load"]["status"], "failed")
        self.assertTrue(forced["load"]["failures"])

    def test_the_load_check_can_be_switched_off_for_a_project(self):
        self.write(".mapa-kodu.json", '{"overeni": {"nacteni": false}}')
        result = self.replace("obchod/kosik.py", "from .zbozi import Zbozi, najdi_zbozi",
                              "from .zbozi import Zbozi, najdi_zbozi, neni_tam")
        self.assertTrue(result["ok"])
        self.assertIsNone(result["load"])

    def test_an_error_of_the_notation_is_never_saved(self):
        before = self.read("obchod/ceny.py")
        for force in (False, True):
            result = self.replace("obchod/ceny.py", "return 0.0", "return (0.0", force)
            self.assertFalse(result["ok"])
            self.assertEqual(self.read("obchod/ceny.py"), before)

    def test_assess_describes_an_edit_without_saving(self):
        line = self.line_of("obchod/nastaveni.py", "SLEVA_PROCENT =")
        before = self.read("obchod/nastaveni.py")
        found = self.assist.assess("obchod/nastaveni.py", line, line, "SLEVA_PROCENT = 7")
        self.assertEqual(found["problems"], [])
        self.assertEqual(found["change"]["kind"], "number")
        self.assertIn("7", found["change"]["sentence"])
        broken = self.assist.assess("obchod/nastaveni.py", line, line, "SLEVA_PROCENT = (7")
        self.assertTrue(broken["problems"])
        self.assertIsNone(broken["change"])
        self.assertEqual(self.read("obchod/nastaveni.py"), before)

    def test_new_lines_written_under_a_condition_are_named(self):
        path = "obchod/ceny.py"
        first = self.line_of(path, "if soucet >= nastaveni.SLEVA_OD")
        inside = "    if soucet >= nastaveni.SLEVA_OD:\n        return zaokrouhli(soucet * nastaveni.SLEVA_PROCENT / 100)\n" \
                 "        if soucet > 5000:\n            return 1.0"
        found = self.assist.assess(path, first, first + 1, inside)
        self.assertEqual(found["change"]["kind"], "structure")
        self.assertTrue(found["change"]["inside"].startswith(
            "Řádky %d–%d jsou odsazené pod ř. %d (jen když platí: if soucet >= nastaveni.SLEVA_OD)" % (
                first + 2, first + 3, first)), found["change"]["inside"])
        beside = inside.replace("        if soucet > 5000:\n            return 1.0", "    if soucet > 5000:\n        return 1.0")
        self.assertEqual(self.assist.assess(path, first, first + 1, beside)["change"]["inside"], "")
        value = self.line_of("obchod/nastaveni.py", "SLEVA_PROCENT =")
        self.assertEqual(self.assist.assess("obchod/nastaveni.py", value, value, "SLEVA_PROCENT = 7")["change"]["inside"], "")

    def test_places_of_the_same_text_say_why_they_belong_together(self):
        self.write("obchod/stavy.py", 'STAVY = ["nový", "hotový"]\nBARVY = {"hotový": "zelená"}\n\n\n'
                                      'def nalez(\n    stav,       # jeden ze STAVY\n    cena,\n):\n    return stav, cena\n\n\n'
                                      'def projdi():\n    return nalez("hotový", 1), nalez("hotový", 2), "hotový"\n')
        self.write("tests/test_stavy.py", 'from obchod.stavy import projdi\n\n\ndef test_projdi():\n'
                                          '    assert projdi()[2] == "hotový"\n')
        self.project.graph()
        path = "obchod/stavy.py"
        line = self.line_of(path, "return nalez")
        text = self.project.source(path)["text"].split("\n")[line - 1].replace('nalez("hotový", 1)', 'nalez("vyřízený", 1)')
        found = self.assist.assess(path, line, line, text)
        places = {(place["line"], place["col"]): place for place in found["twins"][0]["places"]}
        reasons = sorted(place["linked"] for place in places.values())
        self.assertEqual(reasons, ["", "", "STAVY je jmenovaný v poznámce u upravovaného vstupu",
                                   "kód tento text hledá", "stejný vstup „stav“"])
        test_place = next(place for place in places.values() if place["test"])
        self.assertFalse(test_place["replaceable"], "a text in a test is not rewritten")
        self.assertEqual(test_place["linked"], "")
        linked = next(place for place in places.values() if place["linked"].startswith("stejný vstup"))
        self.assertEqual([row["line"] for row in linked["context"]], list(range(line - 2, line + 1)))
        refused = self.project.save(path, line, line, text, self.project.source(path)["digest"])
        self.assertFalse(refused["ok"])
        self.assertIn("je s tímto místem svázaný ještě na 3 místech", refused["problems"][0]["message"])
        self.assertIn("stejný vstup „stav“", refused["problems"][0]["message"])

    def test_a_twin_below_an_edit_that_adds_lines_is_still_found(self):
        self.write("obchod/stavy.py", 'STAVY = ["nový", "hotový"]\n\n\ndef je_novy(stav):\n    return stav == "nový"\n')
        self.project.graph()
        source = self.project.source("obchod/stavy.py")
        first = self.project.save("obchod/stavy.py", 1, 1, '# stavy objednávky\nSTAVY = ["čerstvý", "hotový"]',
                                  source["digest"])
        self.assertFalse(first["ok"])
        place = first["twins"][0]["places"][0]
        self.assertEqual((place["line"], place["role"]), (5, "lookup"))
        result = self.project.save("obchod/stavy.py", 1, 1, '# stavy objednávky\nSTAVY = ["čerstvý", "hotový"]',
                                   source["digest"], True, "", [{"path": place["path"], "line": 5, "col": place["col"]}])
        self.assertTrue(result["ok"])
        self.assertEqual(self.read("obchod/stavy.py").split("\n")[5], '    return stav == "čerstvý"')

    def test_only_plain_texts_are_rewritten(self):
        self.assertEqual(assist.literal_source('"a"', 'b "c"'), '"b \\"c\\""')
        self.assertEqual(assist.literal_source("'a'", "it's"), "'it\\'s'")
        self.assertIsNone(assist.literal_source('f"a {b}"', "c"))
        self.assertIsNone(assist.literal_source('"""a"""', "c"))
        self.assertIsNone(assist.literal_source('b"a"', "c"))


class SearchTest(Workspace):
    def groups(self, query: str) -> dict:
        return {group["key"]: group for group in self.assist.search(query)["groups"]}

    def test_hits_are_grouped_by_what_they_are(self):
        found = self.groups("poštou")
        values = found["values"]
        self.assertEqual(values["total"], 3)
        self.assertEqual([hit["value"] for hit in values["hits"]][:2], ["poštou", "poštou"], "exact texts first")
        self.assertEqual({hit["role"] for hit in values["hits"][:2]}, {"key", "arg"})
        self.assertEqual([hit["path"] for hit in found["tests"]["hits"]], ["tests/test_ceny.py"])
        self.assertEqual([hit["path"] for hit in found["docs"]["hits"]], ["README.md"])
        self.assertNotIn("code", found, "a line already listed as a value is not listed again")

    def test_the_text_as_typed_comes_before_other_cases_and_longer_texts(self):
        self.write("obchod/a_stavy.py", 'MALE = "hotovo"\nDELSI = "Hotovo dnes"\nPRESNE = "Hotovo"\n')
        self.project.graph()
        hits = self.groups("Hotovo")["values"]["hits"]
        self.assertEqual([hit["value"] for hit in hits], ["Hotovo", "hotovo", "Hotovo dnes"])

    def test_a_number_is_found_with_a_comma_or_a_point(self):
        for query in ("59,9", "59.9"):
            hits = self.groups(query)["values"]["hits"]
            self.assertEqual([(hit["path"], hit["kind"]) for hit in hits], [("obchod/zbozi.py", "number")])
        self.assertEqual(self.groups("21")["values"]["hits"][0]["name"], "DPH_PROCENT")

    def test_names_and_comments_are_other_lines_of_code(self):
        found = self.groups("zaokrouhli")
        self.assertNotIn("values", found)
        self.assertTrue(any(hit["path"] == "obchod/ceny.py" for hit in found["code"]["hits"]))
        self.assertEqual(self.assist.search("x"), {"groups": []})

    def test_nothing_is_cut_without_saying_so(self):
        self.write("obchod/mnoho.py", "\n".join('T%d = "stejný text %d"' % (index, index) for index in range(400)) + "\n")
        self.project.graph()
        values = self.groups("stejný text")["values"]
        self.assertEqual(values["total"], 400)
        self.assertEqual(len(values["hits"]), assist.HIT_LIMITS["values"])


class TestsOfProjectTest(Workspace):
    def wait(self) -> dict:
        deadline = time.time() + 120
        while time.time() < deadline:
            state = self.assist.tests_state()
            if state["state"] != "running":
                return state
            time.sleep(0.1)
        self.fail("the tests did not finish")

    def test_tests_that_reach_a_part(self):
        self.assertEqual(self.assist.related_tests("obchod/ceny.py::sleva_pro"), ["tests/test_ceny.py"])
        self.assertEqual(self.assist.related_tests("obchod/nastaveni.py::SLEVA_PROCENT"), ["tests/test_ceny.py"])
        self.assertEqual(self.assist.related_tests("dir:obchod"), [])
        self.assertEqual(self.assist.tests_related("obchod/ceny.py::sleva_pro"), {"count": 1})

    def test_run_and_result_in_words(self):
        self.assertEqual(self.assist.tests_state()["state"], "idle")
        self.assertTrue(self.assist.tests_info()["runner"])
        self.assist.tests_start("all")
        state = self.wait()
        self.assertEqual((state["state"], state["failed"], state["stale"]), ("done", 0, False))
        self.assertIn("5", state["summary"])
        self.assertTrue(self.replace("obchod/nastaveni.py", "SLEVA_PROCENT = 5", "SLEVA_PROCENT = 7")["ok"])
        self.assertTrue(self.assist.tests_state()["stale"], "a run from before a save is marked as old")
        self.assist.tests_start("part", "obchod/nastaveni.py::SLEVA_PROCENT")
        state = self.wait()
        self.assertEqual((state["state"], state["scope"], state["failed"]), ("done", "part", 2))
        self.assertTrue(all(group["kind"] == "expectation" for group in state["groups"]))
        self.assertTrue(all(group["tests"] for group in state["groups"]))

    def test_a_part_without_tests(self):
        self.write("obchod/sam.py", "def nikdo():\n    return 1\n")
        self.project.graph()
        with self.assertRaises(ProjectError):
            self.assist.tests_start("part", "obchod/sam.py::nikdo")


class BriefTest(Workspace):
    def test_the_request_holds_the_wish_the_code_and_the_surroundings(self):
        line = self.line_of("obchod/ceny.py", "if soucet >= nastaveni.SLEVA_OD")
        text = self.assist.brief("obchod/ceny.py::sleva_pro", line, "Sleva až od 2000 Kč ve středu.")["text"]
        self.assertIn("Sleva až od 2000 Kč ve středu.", text)
        self.assertIn("def sleva_pro(soucet: float) -> float:", text)
        self.assertIn("`obchod/kosik.py::Kosik.sleva`", text)
        self.assertIn("`tests/test_ceny.py`", text)
        self.assertIn("řádek %d" % line, text)

    def test_an_unsaved_edit_is_part_of_the_request(self):
        line = self.line_of("obchod/ceny.py", "return 0.0")
        text = self.assist.brief("obchod/ceny.py::sleva_pro", line, "", "Změněn kód.",
                                 {"start": line, "end": line, "text": "    return 1.5"})["text"]
        self.assertIn("return 1.5", text)
        self.assertIn("neuloženou úpravou", text)
        self.assertNotIn("Editor k rozpracované úpravě hlásí", text)
        value = self.line_of("obchod/nastaveni.py", '"poštou": 89')
        text = self.assist.brief("obchod/nastaveni.py::DOPRAVA", value, "", "",
                                 {"start": value, "end": value, "text": '    "balíkem": 89,'})["text"]
        self.assertIn("Editor k rozpracované úpravě hlásí:", text)
        self.assertIn("Text „poštou“ je tady klíč nebo hledaný text", text)
        with self.assertRaises(ProjectError):
            self.assist.brief("obchod/neni.py::x")


if __name__ == "__main__":
    unittest.main()
