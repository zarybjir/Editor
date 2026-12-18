"""The sentence about an edit, the known traps on changed lines and the marking of changed characters."""
import unittest

from codemap import changes

BASE = '''"""Settings."""
# limit of the list
LIMIT = 20
NAME = "Shop"
DEBUG = False
CODES = {"CZ": "Czechia", "SK": "Slovakia"}
WAYS = ["cash", "card"]


def price(amount: float, rate: float = 0.21) -> float:
    """Price with tax."""
    if amount > LIMIT:
        return amount * (1 + rate)
    return amount
'''


def describe(new: str, old: str = BASE, path: str = "shop/settings.py") -> dict:
    return changes.describe(path, old, new)


class DescribeTest(unittest.TestCase):
    def test_nothing_changed(self):
        found = describe(BASE)
        self.assertEqual(found["kind"], "none")
        self.assertEqual(found["sentence"], "Beze změny.")

    def test_one_number_is_named_with_its_line(self):
        found = describe(BASE.replace("LIMIT = 20", "LIMIT = 30"))
        self.assertEqual(found["kind"], "number")
        self.assertEqual(found["sentence"], "Změněno číslo LIMIT na ř. 3: 20 → 30. Ostatní kód je stejný.")
        self.assertEqual(found["values"][0]["old"], "20")
        self.assertEqual(found["values"][0]["new"], "30")
        self.assertEqual(found["lines"], [3])
        self.assertEqual(found["code_lines"], [])

    def test_one_text(self):
        found = describe(BASE.replace('"Shop"', '"Obchod U Mapy"'))
        self.assertEqual(found["kind"], "text")
        self.assertIn("„Shop“ → „Obchod U Mapy“", found["sentence"])
        self.assertTrue(found["sentence"].endswith("Ostatní kód je stejný."))

    def test_one_flag(self):
        found = describe(BASE.replace("DEBUG = False", "DEBUG = True"))
        self.assertEqual(found["kind"], "flag")
        self.assertIn("False → True", found["sentence"])

    def test_several_values(self):
        found = describe(BASE.replace("LIMIT = 20", "LIMIT = 30").replace('"Shop"', '"Store"'))
        self.assertEqual(found["kind"], "values")
        self.assertEqual(found["sentence"], "Změněny 2 hodnoty (ř. 3–4). Ostatní kód je stejný.")
        self.assertEqual(len(found["values"]), 2)

    def test_comment_and_description_do_not_change_the_program(self):
        for new in (BASE.replace("# limit of the list", "# the largest list"),
                    BASE.replace('"""Price with tax."""', '"""Price with the tax added."""')):
            found = describe(new)
            self.assertEqual(found["kind"], "comment")
            self.assertEqual(found["sentence"], "Změněn jen komentář nebo popis. Program se nezmění.")

    def test_added_pair_of_a_dictionary(self):
        found = describe(BASE.replace('"SK": "Slovakia"}', '"SK": "Slovakia", "GE": "Georgia"}'))
        self.assertEqual(found["kind"], "item")
        self.assertEqual(found["sentence"], "CODES: 2 → 3 položky, nová: „GE“ → „Georgia“.")
        self.assertEqual(found["items"]["before"], 2)
        self.assertEqual(found["items"]["after"], 3)

    def test_removed_item_of_a_list(self):
        found = describe(BASE.replace('["cash", "card"]', '["cash"]'))
        self.assertEqual(found["kind"], "item")
        self.assertIn("WAYS: 2 → 1", found["sentence"])
        self.assertIn("„card“", found["sentence"])

    def test_changed_code_says_what_the_check_does_not_cover(self):
        found = describe(BASE.replace("if amount > LIMIT:", "if amount >= LIMIT:"))
        self.assertEqual(found["kind"], "structure")
        self.assertEqual(found["sentence"], "Změněn kód na ř. 12 (ne jen text nebo číslo). "
                                            "Kontrola ověřuje zápis, ne to, jestli kód dělá, co má.")
        self.assertEqual(found["code_lines"], [12])

    def test_text_that_does_not_parse_is_only_counted(self):
        found = describe(BASE.replace("LIMIT = 20", "LIMIT = 20 000"))
        self.assertEqual(found["kind"], "other")
        self.assertEqual(found["sentence"], "Změněn 1 řádek.")

    def test_windows_line_ends_are_not_a_change(self):
        self.assertEqual(describe(BASE.replace("\n", "\r\n"))["kind"], "none")

    def test_text_for_people(self):
        found = changes.describe("README.md", "One\n", "Two\n")
        self.assertEqual(found["kind"], "comment")
        self.assertEqual(found["sentence"], "Soubor je popis pro lidi. Program se nezmění.")

    def test_other_files_are_counted_in_lines(self):
        found = changes.describe("data.json", '{"a": 1,\n "b": 2}\n', '{"a": 5,\n "b": 7}\n')
        self.assertEqual(found["kind"], "other")
        self.assertEqual(found["sentence"], "Změněny 2 řádky.")

    def test_odd_input_does_not_raise(self):
        self.assertIsInstance(changes.describe("a.py", "", ""), dict)
        self.assertIsInstance(changes.describe("a.py", "x = 'ž'\n", "x = 'š'\n"), dict)
        self.assertIsInstance(changes.describe("", "\x00", "("), dict)


SOURCES = {
    "shop/numbers.py": 'def to_float(value) -> float | None:\n    """Number or nothing."""\n'
                       '    return float(value) if value else None\n\n\ndef whole(value) -> int:\n    return int(value)\n',
    "shop/work.py": 'from datetime import datetime\n\nfrom .numbers import to_float, whole\n\n\n'
                    'def check(rows, today):\n    notes = []\n    first = datetime(today.year, today.month, 1)\n'
                    '    label = "Paid {amount} of {total}"\n    return notes, first, label\n',
}


def traps(old_line: str, new_lines: str) -> list:
    old = SOURCES["shop/work.py"]
    new = old.replace(old_line, new_lines)
    assert new != old
    return changes.traps("shop/work.py", old, new, None, SOURCES)


class TrapsTest(unittest.TestCase):
    def test_comparison_of_a_result_that_may_be_empty(self):
        found = traps("    notes = []\n", "    notes = []\n    if any(to_float(r) > 20000 for r in rows):\n        notes.append(1)\n")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["line"], 8)
        self.assertEqual(found[0]["severity"], "warning")
        self.assertIn("to_float může vrátit prázdnou hodnotu", found[0]["message"])

    def test_no_trap_when_the_empty_result_is_replaced_or_cannot_be_empty(self):
        self.assertEqual(traps("    notes = []\n", "    notes = []\n    if any((to_float(r) or 0.0) > 20000 for r in rows):\n        notes.append(1)\n"), [])
        self.assertEqual(traps("    notes = []\n", "    notes = []\n    if any(whole(r) > 20000 for r in rows):\n        notes.append(1)\n"), [])

    def test_no_trap_when_the_value_was_found_not_empty_first(self):
        for condition in ("any(to_float(r) is not None and to_float(r) > 20000 for r in rows)",
                          "any(to_float(r) and to_float(r) > 20000 for r in rows)",
                          "[r for r in rows if to_float(r) is not None if to_float(r) > 2]",
                          "[to_float(r) > 2 for r in rows if to_float(r) is not None]",
                          "(to_float(today) > 2 if to_float(today) is not None else False)"):
            self.assertEqual(traps("    notes = []\n", "    notes = []\n    if %s:\n        notes.append(1)\n" % condition),
                             [], condition)
        nested = "    notes = []\n    if to_float(today) is not None:\n        if to_float(today) > 2:\n            notes.append(1)\n"
        self.assertEqual(traps("    notes = []\n", nested), [])
        for condition in ("any(to_float(r) > 20000 and to_float(r) is not None for r in rows)",     # checked too late
                          "any(to_float(today) is not None and to_float(r) > 20000 for r in rows)",  # another value
                          "any(to_float(r) is not None or to_float(r) > 20000 for r in rows)"):
            found = traps("    notes = []\n", "    notes = []\n    if %s:\n        notes.append(1)\n" % condition)
            self.assertEqual(len(found), 1, condition)
        self.assertIn("(to_float(…) or 0)", found[0]["message"])

    def test_month_minus_one_inside_a_date(self):
        found = traps("datetime(today.year, today.month, 1)", "datetime(today.year, today.month - 1, 1)")
        self.assertEqual(len(found), 1)
        self.assertIn("v lednu 0", found[0]["message"])

    def test_lost_and_added_placeholders(self):
        found = traps('"Paid {amount} of {total}"', '"Paid {amount}"')
        self.assertEqual(len(found), 1)
        self.assertIn("{total}", found[0]["message"])
        found = traps('"Paid {amount} of {total}"', '"Paid {amount} of {total} in {year}"')
        self.assertEqual(len(found), 1)
        self.assertIn("{year}", found[0]["message"])
        self.assertEqual(traps('"Paid {amount} of {total}"', '"Total {total}, paid {amount}"'), [])

    def test_untouched_lines_are_not_examined(self):
        old = SOURCES["shop/work.py"].replace("today.month, 1)", "today.month - 1, 1)")
        new = old.replace("notes = []", "notes = [0]")
        self.assertEqual(changes.traps("shop/work.py", old, new, None, SOURCES), [])

    def test_other_languages_and_broken_text_give_nothing(self):
        self.assertEqual(changes.traps("a.json", "{}", '{"a": 1}'), [])
        self.assertEqual(changes.traps("a.py", "x = 1\n", "x = (\n"), [])


class InlineTest(unittest.TestCase):
    def test_changed_middle(self):
        found = changes.inline('    ("To min", 1),', '    ("Remaining to min", 1),')
        self.assertEqual('    ("To min", 1),'[found["prefix"]:found["old_end"]], "T")
        self.assertEqual('    ("Remaining to min", 1),'[found["prefix"]:found["new_end"]], "Remaining t")

    def test_added_at_the_end_never_overlaps_the_prefix(self):
        found = changes.inline("A = 1", "A = 11")
        self.assertEqual((found["prefix"], found["old_end"], found["new_end"]), (5, 5, 6))

    def test_pairs_of_removed_and_added_rows_get_marks(self):
        rows = [{"kind": "same", "text": "x"}, {"kind": "del", "text": "A = 1"}, {"kind": "add", "text": "A = 2"},
                {"kind": "del", "text": "gone"}, {"kind": "same", "text": "y"}]
        found = changes.pair_rows(rows)
        self.assertEqual(found[1]["mark"], [4, 5])
        self.assertEqual(found[2]["mark"], [4, 5])
        self.assertNotIn("mark", found[3])
        self.assertNotIn("mark", rows[1])           # the input is left as it was
        self.assertEqual(changes.pair_rows(None), [])


if __name__ == "__main__":
    unittest.main()
