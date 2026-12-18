"""Facts about Python source: literals with their roles, parameters of callees, the index of texts and
the collections the editor extends by itself."""
import ast
import unittest

from codemap import pyfacts


def by_value(items, value, kind=None):
    found = [item for item in items if item["value"] == value and (kind is None or item["kind"] == kind)]
    if len(found) != 1:
        raise AssertionError("%r found %d times" % (value, len(found)))
    return found[0]


def check_positions(case, text, items):
    """The invariant of the page: the positions cut exactly the literal out of the source."""
    lines = text.split("\n")
    for item in items:
        case.assertEqual(pyfacts.source_slice(text, item["line"], item["col"], item["end_line"], item["end_col"]),
                         item["raw"])
        if item["line"] == item["end_line"] and "\r" not in text:
            case.assertEqual(lines[item["line"] - 1][item["col"]:item["end_col"]], item["raw"])


ROLES = '''"""Module text."""
LIMIT = 0.002
NAMES = {"LV": "Latvia", 7: "seven"}
ORDER = ["first", "second"]


class Pricing:
    """Class text."""
    ci_decimals: int = 1            # weighted CI
    unit = "EUR"

    def price(self, base, step=0.5, *, label="Price"):
        self.rounding = 2
        self.total += 10
        if base == "none" or label != "x" or base in ("a", "b") or "c" not in label or base > 100:
            return "nothing"
        row = {}
        row["Status"] = label.startswith("Pre")
        position = ORDER.index("second")
        found = NAMES.get("LV", "unknown")
        if hasattr(self, "rounding") and label.endswith(("s", "t")):
            pass
        show(found, 3, title="Result", flags=[True])
        return found + "!"
'''


class Literals(unittest.TestCase):
    def test_positions_are_counted_in_characters(self):
        text = 'CODES = {"TR": "Türkiye", "CZ": "Česko", "žluť": -1}  # země\nx = "ž" + "konec"\n'
        items = pyfacts.literals(text)
        check_positions(self, text, items)
        czech = by_value(items, "Česko")
        self.assertEqual((czech["line"], czech["col"], czech["end_col"]), (1, 32, 39))
        self.assertEqual(by_value(items, "konec")["col"], 10)
        self.assertEqual(czech["comment"], "země")
        self.assertEqual([item["value"] for item in items],
                         ["TR", "Türkiye", "CZ", "Česko", "žluť", "-1", "ž", "konec"])

    def test_adjacent_strings_are_one_literal(self):
        text = 'message = ("První část, "   # with "quotes" in a comment\n           \'druhá část\')\n'
        items = pyfacts.literals(text)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["value"], "První část, druhá část")
        self.assertEqual(item["pieces"], 2)
        self.assertEqual((item["line"], item["col"], item["end_line"], item["end_col"]), (1, 11, 2, 23))
        self.assertEqual((item["role"], item["name"]), ("value", "message"))
        check_positions(self, text, items)

    def test_f_string_is_one_template(self):
        text = 'label = f"All ({len(rows)})"\nother = f"{a!r:>{width}} {{x}} {d[\'k\']:.2f}" " %"\nplain = f"abc"\n'
        items = pyfacts.literals(text)
        check_positions(self, text, items)
        first = by_value(items, "All ({len(rows)})")
        self.assertTrue(first["template"])
        self.assertEqual((first["kind"], first["raw"], first["pieces"]), ("text", 'f"All ({len(rows)})"', 1))
        second = items[1]
        self.assertEqual(second["value"], "{a!r:>{width}} {x} {d['k']:.2f} %")
        self.assertEqual(second["pieces"], 2)
        self.assertFalse(by_value(items, "abc")["template"])
        # a text written inside a hole is reported and marked; the format after the colon is not a text
        inside = by_value(items, "k")
        self.assertTrue(inside["nested"])
        self.assertEqual(inside["role"], "key")
        self.assertEqual(len(items), 4)

    def test_template_flag_of_plain_texts(self):
        text = 'a = "{name} of {}"\nb = "%s items"\nc = "100 % sure"\nd = "%(count)d"\ne = "{}"\nf = "plain"\n'
        self.assertEqual([item["template"] for item in pyfacts.literals(text)], [True, True, False, True, True, False])

    def test_numbers_and_flags(self):
        text = ("a = -5\nb = [1_000, 0x1F, 1e-3, -0.5]\nc = not True\nd = x - 1\ne = None\nf = b'bytes'\n"
                "if (g := 7) > x:\n    pass\n")
        items = pyfacts.literals(text)
        check_positions(self, text, items)
        self.assertEqual([(item["kind"], item["value"]) for item in items],
                         [("number", "-5"), ("number", "1_000"), ("number", "0x1F"), ("number", "1e-3"),
                          ("number", "-0.5"), ("flag", "True"), ("number", "1"), ("number", "7")])
        self.assertEqual((items[-1]["role"], items[-1]["name"]), ("value", "g"))
        minus = items[0]
        self.assertEqual((minus["col"], minus["end_col"], minus["raw"], minus["role"], minus["name"]),
                         (4, 6, "-5", "value", "a"))

    def test_every_role(self):
        items = pyfacts.literals(ROLES)
        check_positions(self, ROLES, items)
        expected = {
            "Module text.": ("doc", ""), "0.002": ("value", "LIMIT"),
            "LV": None, "Latvia": ("item", "LV"), "7": ("key", ""), "seven": ("item", "7"),
            "first": ("item", ""), "Class text.": ("doc", ""), "1": ("default", "ci_decimals"),
            "EUR": ("default", "unit"), "0.5": ("default", "step"), "Price": ("default", "label"),
            "2": ("value", "rounding"), "10": ("value", "total"), "none": ("lookup", ""), "x": ("lookup", ""),
            "a": ("lookup", ""), "b": ("lookup", ""), "c": ("lookup", ""), "100": ("", ""),
            "nothing": ("result", ""), "Status": ("key", ""), "Pre": ("lookup", ""), "unknown": ("arg", ""),
            "rounding": ("lookup", ""), "s": ("lookup", ""), "t": ("lookup", ""), "3": ("arg", ""),
            "Result": ("named", "title"), "True": ("item", ""), "!": ("", ""),
        }
        for value, pair in expected.items():
            if pair is not None:
                item = by_value(items, value)
                self.assertEqual((item["role"], item["name"]), pair, value)
        keys = [item for item in items if item["value"] == "LV"]
        self.assertEqual([(item["role"], item["name"]) for item in keys], [("key", ""), ("lookup", "")])
        second = [item for item in items if item["value"] == "second"]
        self.assertEqual([item["role"] for item in second], ["item", "lookup"])
        self.assertEqual({item["role"] for item in items},
                         {"key", "lookup", "default", "value", "named", "item", "arg", "result", "doc", ""})
        self.assertTrue(by_value(items, "Module text.")["doc"])
        self.assertFalse(by_value(items, "EUR")["doc"])
        self.assertEqual(by_value(items, "1")["comment"], "weighted CI")

    def test_groups(self):
        items = pyfacts.literals(ROLES)
        self.assertEqual(by_value(items, "Latvia")["group"], "NAMES")
        self.assertEqual(by_value(items, "7")["group"], "NAMES")
        self.assertEqual(by_value(items, "first")["group"], "ORDER")
        self.assertEqual(by_value(items, "0.002")["group"], "")
        self.assertEqual(by_value(items, "Result")["group"], 'show(found, 3, title="Result", flags=[True])')
        self.assertEqual(by_value(items, "True")["group"], 'show(found, 3, title="Result", flags=[True])')
        self.assertEqual(by_value(items, "unknown")["group"], 'NAMES.get("LV", "unknown")')
        text = ('RULES = [\n    Rule("import_ratio", "Import", "HHV/LHV ratio",\n'
                '         "Long text", value=0.002),\n]\n')
        items = pyfacts.literals(text)
        self.assertEqual({item["group"] for item in items}, {'Rule("import_ratio", "Import", "HHV/LHV ratio",'})
        long_call = "call(" + ", ".join('"%d"' % number for number in range(40)) + ")\n"
        self.assertEqual(len(pyfacts.literals(long_call)[0]["group"]), 90)

    def test_tuple_legend_names_the_items(self):
        text = ('LEVELS = ["danger", "ok"]\n'
                '# header, typed value (sort, filter, export), shown text\n'
                'COLUMNS = [\n'
                '    ("Contract", lambda f: f.number, None),\n'
                '    ("To min", 3, "shown"),\n'
                ']\n'
                '# A sentence about the pairs, nothing more.\n'
                'PAIRS = [("a", "b"), ("c", "d")]\n'
                '# first, second\n'
                'UNEVEN = [("a", "b"), ("c", "d", "e")]\n')
        items = pyfacts.literals(text)
        self.assertEqual((by_value(items, "To min")["name"], by_value(items, "To min")["group"]), ("header", "COLUMNS"))
        self.assertEqual(by_value(items, "3")["name"], "typed value (sort, filter, export)")
        self.assertEqual(by_value(items, "shown")["name"], "shown text")
        self.assertEqual(by_value(items, "Contract")["name"], "header")
        for item in items:
            if item["group"] in ("PAIRS", "UNEVEN", "LEVELS"):
                self.assertEqual(item["name"], "", item["value"])

    def test_names_of_arguments_come_from_signatures(self):
        rules = ('from dataclasses import dataclass\n\n\n@dataclass(frozen=True)\nclass Rule:\n    key: str\n'
                 '    title: str            # shown in Settings\n    value: float = 0.0    # default limit\n\n\n'
                 'def fmt_number(value, decimals=2):\n    return str(value)\n')
        use = ('from .rules import Rule, fmt_number\nfrom . import rules\nimport json\n\n'
               'RULES = [Rule("ratio", "HHV/LHV ratio", 0.002), Rule("month", title="No month", value=1)]\n'
               'text = fmt_number(1.5, 3)\nother = rules.fmt_number(2.5)\nbad = Rule("a", "b", 1, 2)\n'
               'data = json.fmt_number(7)\nlocal = unknown_name("x")\nthing = widget.fmt_number(8.5)\n')
        known = pyfacts.signatures({"rules.py": rules, "use.py": use})
        items = pyfacts.literals(use, known)
        self.assertEqual((by_value(items, "ratio")["role"], by_value(items, "ratio")["name"]), ("arg", "key"))
        self.assertEqual(by_value(items, "HHV/LHV ratio")["name"], "title")
        self.assertEqual(by_value(items, "HHV/LHV ratio")["comment"], "shown in Settings")
        limit = by_value(items, "0.002")
        self.assertEqual((limit["name"], limit["comment"]), ("value", "default limit"))
        self.assertEqual((by_value(items, "No month")["role"], by_value(items, "No month")["name"],
                          by_value(items, "No month")["comment"]), ("named", "title", "shown in Settings"))
        self.assertEqual(by_value(items, "3")["name"], "decimals")
        self.assertEqual(by_value(items, "2.5")["name"], "value")
        # a call that does not fit the parameters, a call into the standard library and a name the file
        # neither defines nor imports get no label
        self.assertEqual(by_value(items, "a")["name"], "")
        self.assertEqual(by_value(items, "7")["name"], "")
        self.assertEqual(by_value(items, "x")["name"], "")
        # a function reached through an object that is not an imported module may be another function
        self.assertEqual(by_value(items, "8.5")["name"], "")
        self.assertEqual([item["name"] for item in pyfacts.literals(use) if item["role"] == "arg"], [""] * 14)

    def test_method_names_are_used_only_where_the_object_is_certain(self):
        models = ('class TableModel(QAbstractTableModel):\n'
                  '    def setData(self, index, value, role=0):\n        return self.setData(1, "own")\n\n'
                  '    def fill(self, rows, checked):\n        pass\n\n\n'
                  'class Rules:\n    def on(self, key):\n        return key\n\n\n'
                  'class Wide(Rules):\n    def level(self, key, kind="soft"):\n        return key\n')
        use = ('from .models import TableModel\n\n\n'
               'class View(TableModel):\n    def refresh(self, item, rules):\n'
               '        item.setData(0, 256, "foreign")\n        self.setData(2, "inherited")\n'
               '        self.model.fill([], True)\n        self.fill([], False)\n'
               '        rules.on("import_ratio")\n        self.rules.level("month", "hard")\n\n\n'
               'class Other(QWidget):\n    def refresh(self):\n        self.setData(3, "elsewhere")\n')
        known = pyfacts.signatures({"models.py": models, "use.py": use})
        self.assertEqual([known[name][0]["origin"] for name in ("setData", "fill", "on", "level")],
                         ["override", "override", "method", "method"])
        self.assertEqual([known[name][0]["owner"] for name in ("setData", "on", "level")],
                         ["TableModel", "Rules", "Wide"])
        inside = pyfacts.literals(models, known)
        self.assertEqual((by_value(inside, "1")["name"], by_value(inside, "own")["name"]), ("index", "value"))
        items = pyfacts.literals(use, known)
        # a library object may have a method of the same name with other parameters (Qt: column, role, value)
        for value in ("0", "256", "foreign", "True", "3", "elsewhere"):
            self.assertEqual(by_value(items, value)["name"], "", value)
        self.assertEqual((by_value(items, "2")["name"], by_value(items, "inherited")["name"]), ("index", "value"))
        self.assertEqual(by_value(items, "False")["name"], "checked")
        self.assertEqual(by_value(items, "import_ratio")["name"], "key")
        self.assertEqual((by_value(items, "month")["name"], by_value(items, "hard")["name"]), ("key", "kind"))

    def test_literals_in_the_holes_of_a_text_over_several_lines(self):
        # parsers before Python 3.12 misplace these; the places must be exact on every version
        text = ('css = (f"a {c[\'window\']} "\n'
                '       f"b {c[\'text\']:>{10}} {pick(\'x\', 2)!r} {n=}"\n'
                '       "ž" f"{d[\'ž\']} {c[\'text\']}")\n'
                'page = f"""\nQLabel {{ color: {c[\'text\']}; width: {w + 1}px; }}\n"""\n')
        items = pyfacts.literals(text)
        check_positions(self, text, items)
        nested = [(item["line"], item["col"], item["raw"], item["role"]) for item in items if item.get("nested")]
        self.assertEqual(nested, [(1, 14, "'window'", "key"), (2, 14, "'text'", "key"), (2, 24, "10", ""),
                                  (2, 35, "'x'", "arg"), (2, 40, "2", "arg"), (3, 16, "'ž'", "key"),
                                  (3, 25, "'text'", "key"), (5, 20, "'text'", "key"), (5, 42, "1", "")])
        self.assertEqual(by_value(items, "x")["group"], "pick('x', 2)")
        self.assertEqual(len([item for item in items if not item.get("nested")]), 2)
        index = pyfacts.TextIndex({"theme.py": items})
        self.assertEqual([(place["line"], place["col"]) for place in index.places("text")], [(2, 14), (3, 25), (5, 20)])

    def test_a_long_table_keeps_its_roles_and_names(self):
        # every literal knows its slot in the parent; nothing is looked up by walking the whole table
        pairs = ", ".join('"k%d": "v%d"' % (number, number) for number in range(3000))
        text = "TABLE = {" + pairs + "}\nROW = [" + ", ".join(str(number) for number in range(3000)) + "]\n"
        items = pyfacts.literals(text)
        self.assertEqual(len(items), 9000)
        last = by_value(items, "v2999")
        self.assertEqual((last["role"], last["name"], last["group"]), ("item", "k2999", "TABLE"))
        self.assertEqual(by_value(items, "k2999")["role"], "key")
        self.assertEqual(items[-1]["group"], "ROW")
        check_positions(self, text, items[-3:])
        added = pyfacts.add_item(text, 1, "new", "k3000")
        self.assertEqual(pyfacts.containers(added)[0]["count"], 3001)
        self.assertEqual(pyfacts.remove_item(added, 1, 3000), text)

    def test_annotations_are_not_texts(self):
        text = 'x: "Forward" = "value"\ndef f(a: "T" = "v") -> "R":\n    return a\n'
        self.assertEqual([item["value"] for item in pyfacts.literals(text)], ["value", "v"])

    def test_line_endings_tabs_and_byte_order_mark(self):
        for text in ('a = "x"\r\nb = ["ž", "y"]  # note\r\n\tc = 1\r\n'.replace("\tc", "c"),
                     'if a:\n\tb = "ž\tx", 2  # tab\n',
                     '\ufeffa = "ž"; b = "y"\nc = 3\n',
                     'a = "x"\rb = "y"\r',
                     'a = """první\r\ndruhý"""\r\nb = 2\r\n'):
            items = pyfacts.literals(text)
            self.assertGreaterEqual(len(items), 2, repr(text))
            check_positions(self, text, items)
        crlf = pyfacts.literals('a = "x"\r\nb = ["ž", "y"]  # note\r\n')
        self.assertEqual((by_value(crlf, "y")["line"], by_value(crlf, "y")["col"], by_value(crlf, "y")["comment"]),
                         (2, 10, "note"))
        self.assertEqual(pyfacts.literals('a = """první\r\ndruhý"""\r\n')[0]["value"], "první\ndruhý")

    def test_odd_input_gives_an_empty_list(self):
        for text in ("x = (1,\n", "def f(:\n", "", "   \n", "\x00", "x = '\ud800'", "\ufeff", "if x:\nprint('a')\n",
                     "x = " + "(" * 500 + "1" + ")" * 500):
            self.assertEqual(pyfacts.literals(text), [], repr(text[:20]))
            self.assertEqual(pyfacts.containers(text), [], repr(text[:20]))
            self.assertEqual(pyfacts.signatures({"a.py": text}), {}, repr(text[:20]))
        # arguments of a wrong kind give an empty answer too
        self.assertEqual((pyfacts.literals(None), pyfacts.containers(None), pyfacts.signatures(None)), ([], [], {}))
        self.assertEqual(pyfacts.signatures({"a.py": None, 1: "def f(a):\n    pass\n"})["f"][0]["name"], "a")
        self.assertEqual(len(pyfacts.literals("from a import f\nf('x')\n", {"f": [None]})), 1)
        self.assertEqual(pyfacts.TextIndex(None).places("x"), [])
        self.assertEqual(pyfacts.TextIndex({"a.py": None, "b.py": [1]}).count("x"), 0)
        self.assertFalse(pyfacts.is_test_path(None))
        for arguments in ((None, 1, "a"), ("A = [1, 2]\n", "x", "3"), ("A = [1, 2]\n", 1, None)):
            self.assertRaises(ValueError, pyfacts.add_item, *arguments)
        for arguments in ((None, 1, 0), ("A = [1, 2]\n", 1, "0"), ("A = [1, 2]\n", None, 0)):
            self.assertRaises(ValueError, pyfacts.remove_item, *arguments)
        # a very long sum: older parsers give up on it, newer ones read it; neither may raise here
        chain = "total = " + " + ".join(["1"] * 5000) + "\n"
        self.assertIn(len(pyfacts.literals(chain)), (0, 5000))


class Signatures(unittest.TestCase):
    def test_parameters_of_functions_and_classes(self):
        text = ('from dataclasses import dataclass, field\nfrom typing import ClassVar, NamedTuple\n\n\n'
                'def plain(a, b=1, *rest, key=None, **more):\n    pass\n\n\n'
                'def spread(\n    first,       # the first one\n    second=2,    # the second one\n):\n    pass\n\n\n'
                '@dataclass\nclass Finding:\n    area: str                    # one of AREAS\n'
                '    detail: str\n    rows: list = field(default_factory=list)\n'
                '    kind: str = "pos"            # pos or tranche\n'
                '    COUNT: ClassVar[int] = 0\n    hidden: int = field(init=False, default=0)\n\n'
                '    def label(self, short=False):\n        return self.area\n\n\n'
                '@dataclass\nclass Wider(Finding):\n    extra: int = 0\n\n\n'
                'class Point(NamedTuple):\n    x: int\n    y: int = 0  # vertical\n\n\n'
                'class Window:\n    def __init__(self, title, parent=None):\n        pass\n\n'
                '    @staticmethod\n    def make(name):\n        pass\n\n\n'
                'class Failure(Exception):\n    pass\n')
        known = pyfacts.signatures({"a.py": text})
        where = {"origin": "function", "owner": ""}
        self.assertEqual(known["plain"], [
            dict(name="a", comment="", has_default=False, kind="pos", **where),
            dict(name="b", comment="", has_default=True, kind="pos", **where),
            dict(name="rest", comment="", has_default=False, kind="star", **where),
            dict(name="key", comment="", has_default=True, kind="kw", **where),
            dict(name="more", comment="", has_default=False, kind="starstar", **where)])
        self.assertEqual([(name, known[name][0]["origin"], known[name][0]["owner"])
                          for name in ("Finding", "Point", "Window", "label", "make")],
                         [("Finding", "class", ""), ("Point", "class", ""), ("Window", "class", ""),
                          ("label", "method", "Finding"), ("make", "method", "Window")])
        self.assertEqual([(item["name"], item["comment"]) for item in known["spread"]],
                         [("first", "the first one"), ("second", "the second one")])
        self.assertEqual([(item["name"], item["comment"], item["has_default"]) for item in known["Finding"]],
                         [("area", "one of AREAS", False), ("detail", "", False), ("rows", "", True),
                          ("kind", "pos or tranche", True)])
        self.assertEqual([item["name"] for item in known["Wider"]], ["area", "detail", "rows", "kind", "extra"])
        self.assertEqual([(item["name"], item["comment"]) for item in known["Point"]], [("x", ""), ("y", "vertical")])
        self.assertEqual([item["name"] for item in known["Window"]], ["title", "parent"])
        self.assertEqual([item["name"] for item in known["label"]], ["short"])
        self.assertEqual([item["name"] for item in known["make"]], ["name"])
        # the parameters of a class without its own constructor come from elsewhere: nothing is said
        self.assertNotIn("Failure", known)
        self.assertNotIn("__init__", known)

    def test_only_unique_names(self):
        first = ("def load(path):\n    pass\n\n\ndef only_here(a):\n    pass\n\n\n"
                 "class Rule:\n    def __init__(self, key):\n        pass\n")
        second = ("def load(name, mode):\n    pass\n\n\nclass Other:\n    def only_here(self, b):\n        pass\n\n"
                  "    def method(self, c):\n        pass\n\n\ndef Rule(x):\n    pass\n")
        known = pyfacts.signatures({"a.py": first, "b.py": second, "broken.py": "def (:\n"})
        self.assertEqual(sorted(known), ["Other", "method"])
        # a method defined under a condition is still a method (listed without self)
        text = "class A:\n    if FAST:\n        def run(self, speed):\n            pass\n"
        found = pyfacts.signatures({"a.py": text})["run"]
        self.assertEqual([(item["name"], item["origin"], item["owner"]) for item in found], [("speed", "method", "A")])
        self.assertEqual(known["method"], [{"name": "c", "comment": "", "has_default": False, "kind": "pos",
                                            "origin": "method", "owner": "Other"}])
        self.assertEqual(known["Other"], [])


class Index(unittest.TestCase):
    def test_places_of_a_text(self):
        program = 'COLUMNS = ["No.", "Status"]\nSTATUS = COLUMNS.index("Status")\n"""Status"""\nx = f"Status"\n'
        test = 'def test_it():\n    assert row["Status"] == "ok"\n'
        index = pyfacts.TextIndex({"pos_tool/ui/tab.py": pyfacts.literals(program),
                                   "tests/test_ui.py": pyfacts.literals(test), "broken.py": pyfacts.literals("(")})
        places = index.places("Status")
        self.assertEqual([(place["path"], place["line"], place["col"], place["role"], place["test"])
                          for place in places],
                         [("pos_tool/ui/tab.py", 1, 18, "item", False), ("pos_tool/ui/tab.py", 2, 23, "lookup", False),
                          ("pos_tool/ui/tab.py", 4, 4, "value", False), ("tests/test_ui.py", 2, 15, "key", True)])
        self.assertEqual(places[0]["group"], "COLUMNS")
        self.assertEqual(places[1]["group"], 'COLUMNS.index("Status")')
        self.assertEqual(sorted(places[0]), ["col", "group", "line", "name", "path", "role", "test"])
        self.assertEqual(index.count("Status"), 4)
        self.assertEqual(index.count("No."), 1)
        self.assertEqual((index.count("status"), index.places("missing")), (0, []))

    def test_test_paths(self):
        for path in ("tests/test_a.py", "pkg/tests/helpers.py", "test_x.py", "pkg/x_test.py", "conftest.py",
                     "pkg\\tests\\a.py"):
            self.assertTrue(pyfacts.is_test_path(path), path)
        for path in ("pos_tool/domain/checks.py", "latest.py", "contest.py", "testing.py"):
            self.assertFalse(pyfacts.is_test_path(path), path)

    def test_looks_internal(self):
        for value in ("import_ratio", "close_preliminary", "ci_decimals", "Min_volume", "a.b_c", "_private"):
            self.assertTrue(pyfacts.looks_internal(value), value)
            self.assertTrue(pyfacts.TextIndex.looks_internal(value), value)
        for value in ("Status", "To min", "HHV/LHV ratio", "status", "MAX_SIZE", "", "9_lives", "a b_c", "Č_x"):
            self.assertFalse(pyfacts.looks_internal(value), value)


CODES = ('import re\n\n'
         'CODES = {"AT": "Austria", "BE": "Belgium", "BG": "Bulgaria", "HR": "Croatia", "CY": "Cyprus",\n'
         '         "TR": "Türkiye", "BY": "Belarus", "US": "United States", "CA": "Canada"}\n'
         '_LIST = re.compile("x")\n')


class Containers(unittest.TestCase):
    def test_shapes_and_items(self):
        text = (CODES + 'AREAS = ["Invoice", "Document", "GHG"]\nSTEPS = (1, 2.5, -3)\nMIXED = {"a": 1, "b": "x"}\n'
                'ROWS = [("a", 1), ("b", 2)]\nONE = ["single"]\nUNPACK = {**CODES, "X": "y"}\n'
                'NAMES = {"p", f"{q}"}\n\n\n'
                'class Model:\n    HEADERS: list = ["No.", "Month"]\n\n    def f(self):\n        LOCAL = [1, 2]\n')
        found = pyfacts.containers(text)
        self.assertEqual([(item["name"], item["scope"], item["shape"], item["count"], item["plain"]) for item in found],
                         [("CODES", "", "dict", 9, True), ("AREAS", "", "list", 3, True),
                          ("STEPS", "", "tuple", 3, True), ("MIXED", "", "dict", 2, True),
                          ("ROWS", "", "list", 2, False), ("UNPACK", "", "dict", 2, False),
                          ("NAMES", "", "set", 2, False), ("HEADERS", "Model", "list", 2, True)])
        codes = found[0]
        self.assertEqual((codes["line"], codes["end_line"], codes["kinds"]), (3, 4, {"key": "text", "value": "text"}))
        turkey = codes["items"][5]
        self.assertEqual(turkey, {"line": 4, "key": "TR", "value": "Türkiye", "col": 9, "end_line": 4, "end_col": 24})
        self.assertEqual(pyfacts.source_slice(text, 4, 9, 4, 24), '"TR": "Türkiye"')
        self.assertEqual(codes["items"][6]["col"], 26)
        self.assertEqual(found[1]["kinds"], {"value": "text"})
        self.assertEqual(found[2]["kinds"], {"value": "number"})
        self.assertEqual([item["value"] for item in found[2]["items"]], ["1", "2.5", "-3"])
        self.assertEqual(found[3]["kinds"], {"key": "text", "value": "mixed"})
        self.assertEqual(found[4]["items"][0],
                         {"line": 9, "key": None, "value": None, "col": 8, "end_line": 9, "end_col": 16})
        self.assertEqual(found[5]["items"][0]["key"], None)
        self.assertEqual(found[6]["kinds"], {"value": "mixed"})
        self.assertEqual([item["editable"] for item in found], [True, True, True, True, False, False, False, True])

    def test_a_tuple_without_brackets_is_not_editable(self):
        text = 'A = "a", "b"\nB = ("a", "b")\nC = ("a"), ("b")\nD = (\n    1,\n    2,\n)\n'
        found = pyfacts.containers(text)
        self.assertEqual([(item["name"], item["plain"], item["editable"]) for item in found],
                         [("A", True, False), ("B", True, True), ("C", True, False), ("D", True, True)])
        for item in found:
            if item["editable"]:
                pyfacts.add_item(text, item["line"], "3")
            else:
                self.assertRaises(ValueError, pyfacts.add_item, text, item["line"], "3")

    def test_add_to_a_wrapped_dict_is_the_minimal_edit(self):
        new = pyfacts.add_item(CODES, 3, "Georgia", "GE")
        self.assertEqual(new, CODES.replace('"CA": "Canada"}', '"CA": "Canada", "GE": "Georgia"}'))
        self.assertEqual(pyfacts.containers(new)[0]["count"], 10)

    def test_add_to_a_single_line(self):
        self.assertEqual(pyfacts.add_item('A = ["x", "y"]\n', 1, "z"), 'A = ["x", "y", "z"]\n')
        self.assertEqual(pyfacts.add_item("A = ['x', 'y']  # note\n", 1, "it's"), "A = ['x', 'y', 'it\\'s']  # note\n")
        self.assertEqual(pyfacts.add_item('A = ("x", "y",)\n', 1, "z"), 'A = ("x", "y", "z",)\n')
        self.assertEqual(pyfacts.add_item('A = ("x",)\n', 1, "z"), 'A = ("x", "z",)\n')
        self.assertEqual(pyfacts.add_item('A = {"x": 1, "y": 2}\n', 1, "3", "z"), 'A = {"x": 1, "y": 2, "z": 3}\n')
        self.assertEqual(pyfacts.add_item('A = {"x", "y"}', 1, 'say "hi"\\now'),
                         'A = {"x", "y", "say \\"hi\\"\\\\now"}')
        # characters that other programs take for line ends are written as escapes
        self.assertEqual(pyfacts.add_item('A = ["x", "y"]\n', 1, "a\u2028b\tc\nd"),
                         'A = ["x", "y", "a\\u2028b\\tc\\nd"]\n')
        self.assertEqual(pyfacts.add_item('class M:\n    A = [("x"), "y"]\n', 2, "z"),
                         'class M:\n    A = [("x"), "y", "z"]\n')

    def test_add_one_item_per_line(self):
        text = 'AREAS = [\n    "Invoice",\n    "Document",  # scans\n]\nx = 1\n'
        self.assertEqual(pyfacts.add_item(text, 1, "GHG"),
                         'AREAS = [\n    "Invoice",\n    "Document",  # scans\n    "GHG",\n]\nx = 1\n')
        text = 'AREAS = [\n\t"Invoice",\n\t"Document"  # scans\n]\n'
        self.assertEqual(pyfacts.add_item(text, 1, "GHG"),
                         'AREAS = [\n\t"Invoice",\n\t"Document",  # scans\n\t"GHG"\n]\n')
        text = 'LIMITS = {"low": 1,\n          "high": 2}\n'
        self.assertEqual(pyfacts.add_item(text, 1, "3", "top"),
                         'LIMITS = {"low": 1,\n          "high": 2,\n          "top": 3}\n')
        text = 'A = [\r\n    1,\r\n    2,\r\n]\r\n'
        self.assertEqual(pyfacts.add_item(text, 1, "3"), 'A = [\r\n    1,\r\n    2,\r\n    3,\r\n]\r\n')
        text = 'A = [\n    "only",\n]\n'
        self.assertEqual(pyfacts.add_item(text, 1, "next"), 'A = [\n    "only",\n    "next",\n]\n')

    def test_add_several_items_per_line(self):
        text = 'A = ["a", "b",\n     "c", "d"]\n'
        self.assertEqual(pyfacts.add_item(text, 1, "e"), 'A = ["a", "b",\n     "c", "d", "e"]\n')
        text = 'A = ["a", "b",\n     "c", "d",\n     ]\n'
        self.assertEqual(pyfacts.add_item(text, 1, "e"), 'A = ["a", "b",\n     "c", "d", "e",\n     ]\n')
        # the last line is full: a new line with the indentation of the previous element line
        full = '     "' + "c" * 84 + '", "d"]\n'
        text = 'A = ["a", "b",\n' + full
        self.assertEqual(pyfacts.add_item(text, 1, "Transport"),
                         'A = ["a", "b",\n' + full[:-2] + ',\n     "Transport"]\n')
        # a single line that is full is continued under its first element
        text = 'NAMES = ["' + "n" * 85 + '", "b"]\n'
        self.assertEqual(pyfacts.add_item(text, 1, "Transport"), text[:-2] + ',\n         "Transport"]\n')
        # lines longer than 100 characters are allowed when the collection already has one
        wide = 'A = ["' + "w" * 110 + '",\n     "' + "c" * 84 + '", "d"]\n'
        self.assertEqual(pyfacts.add_item(wide, 1, "Transport"), wide[:-2] + ', "Transport"]\n')

    def test_add_follows_the_notation_of_the_collection(self):
        self.assertEqual(pyfacts.add_item("A = {'x': 'y', 'z': \"w\"}\n", 1, "v", "k"),
                         "A = {'x': 'y', 'z': \"w\", 'k': \"v\"}\n")
        self.assertEqual(pyfacts.add_item("A = ['x', 'y', \"z\"]\n", 1, "5"), "A = ['x', 'y', \"z\", '5']\n")
        self.assertEqual(pyfacts.add_item("A = [1.5, 2]\n", 1, " 3,25 "), "A = [1.5, 2, 3.25]\n")
        self.assertEqual(pyfacts.add_item("A = [1.5, 2]\n", 1, "−7"), "A = [1.5, 2, -7]\n")
        self.assertEqual(pyfacts.add_item("A = [1.5, 2]\n", 1, "1 250,5"), "A = [1.5, 2, 1250.5]\n")
        self.assertEqual(pyfacts.add_item("A = [1.5, 2]\n", 1, "007"), "A = [1.5, 2, 7]\n")
        self.assertEqual(pyfacts.add_item('A = {1: "a", 2: "b"}\n', 1, " Text ", "3"),
                         'A = {1: "a", 2: "b", 3: "Text"}\n')
        self.assertEqual(pyfacts.add_item('A = ["a", 2]\n', 1, "3,5"), 'A = ["a", 2, 3.5]\n')
        self.assertEqual(pyfacts.add_item('A = ["a", 2]\n', 1, "b"), 'A = ["a", 2, "b"]\n')

    def test_add_refuses_with_a_sentence(self):
        cases = [
            (CODES, 3, "Georgia", "BE", "Klíč „BE“ ve slovníku už je."),
            (CODES, 3, "", "GE", "Hodnota je prázdná."),
            (CODES, 3, "   ", "GE", "Hodnota je prázdná."),
            (CODES, 3, "Georgia", None, "Klíč je prázdný."),
            (CODES, 1, "x", None, "Na řádku 1 nezačíná seznam ani slovník."),
            ("A = [1.5, 2]\n", 1, "abc", None, "Hodnoty v „A“ jsou čísla; „abc“ není číslo."),
            ("A = [1.5, 2]\n", 1, "1,2,3", None, "Hodnoty v „A“ jsou čísla; „1,2,3“ není číslo."),
            ('A = {1: "a", 2: "b"}\n', 1, "c", "x", "Klíče v „A“ jsou čísla; „x“ není číslo."),
            ('A = {1: "a", 2: "b"}\n', 1, "c", "2,0", "Klíč „2,0“ ve slovníku už je."),
            ('A = ["a", "b"]\n', 1, "c", "k", "Klíč se zapisuje jen do slovníku."),
            ('A = {"a", "b"}\n', 1, "b", None, "Hodnota „b“ v množině už je."),
            ('A = [("a", 1), ("b", 2)]\n', 1, "c", None,
             "V „A“ jsou i jiné zápisy než texty a čísla; položky v něm aplikace nemění."),
            ('A = "a", "b"\n', 1, "c", None,
             "„A“ není zapsané v závorkách; položky v něm aplikace nemění."),
            ('A = ("a"), ("b")\n', 1, "c", None,
             "„A“ není zapsané v závorkách; položky v něm aplikace nemění."),
            ("A = [1,\n", 1, "2", None, "Soubor má chybu v zápisu; položky v něm aplikace nemění."),
        ]
        for text, line, value, key, message in cases:
            with self.assertRaises(ValueError) as caught:
                pyfacts.add_item(text, line, value, key)
            self.assertEqual(str(caught.exception), message)

    def test_remove(self):
        self.assertEqual(pyfacts.remove_item(CODES, 3, 8), CODES.replace(', "CA": "Canada"', ""))
        self.assertEqual(pyfacts.remove_item(CODES, 3, 0), CODES.replace('"AT": "Austria", ', ""))
        self.assertEqual(pyfacts.remove_item(CODES, 3, 4), CODES.replace(' "CY": "Cyprus",', ""))
        self.assertEqual(pyfacts.remove_item(CODES, 3, 5), CODES.replace('"TR": "Türkiye", ', ""))
        lines = 'AREAS = [\n    "Invoice",  # paid\n    "Document",\n    "GHG"\n]\n'
        self.assertEqual(pyfacts.remove_item(lines, 1, 0), 'AREAS = [\n    "Document",\n    "GHG"\n]\n')
        self.assertEqual(pyfacts.remove_item(lines, 1, 2), 'AREAS = [\n    "Invoice",  # paid\n    "Document"\n]\n')
        self.assertEqual(pyfacts.remove_item('A = [\n    1,\n    2,\n]\n', 1, 1), 'A = [\n    1,\n]\n')
        self.assertEqual(pyfacts.remove_item('A = ["a",\n     "b"]\n', 1, 1), 'A = ["a"]\n')
        self.assertEqual(pyfacts.remove_item('A = ["a",\n     "b"]\n', 1, 0), 'A = ["b"]\n')
        self.assertEqual(pyfacts.remove_item('A = ["a", "b",]\n', 1, 1), 'A = ["a",]\n')
        # a tuple of one element keeps its comma, otherwise it would stop being a tuple
        self.assertEqual(pyfacts.remove_item('A = ("a", "b")\n', 1, 1), 'A = ("a",)\n')
        self.assertEqual(pyfacts.remove_item('A = ("a", "b")\n', 1, 0), 'A = ("b",)\n')
        self.assertEqual(pyfacts.remove_item('A = (\n    "a",\n    "b"\n)\n', 1, 1), 'A = (\n    "a",\n)\n')
        self.assertEqual(pyfacts.remove_item('A = (\n    "a",\n    "b"\n)\n', 1, 0), 'A = (\n    "b",\n)\n')
        self.assertEqual(pyfacts.remove_item('A = {"a": 1, "b": 2, "c": 3}\n', 1, 1), 'A = {"a": 1, "c": 3}\n')

    def test_remove_refuses_with_a_sentence(self):
        cases = [
            ('A = ["a", "b"]\n', 1, 2, "Položka, která se má odebrat, v „A“ není (počet položek: 2)."),
            ('A = ["a"]\n', 1, 0, "V „A“ je jediná položka; tu aplikace neodebírá."),
            ('A = ["a",  # first\n     "b"]\n', 1, 1,
             "U položky stojí poznámka (text za znakem #); takovou položku aplikace neodebírá."),
            ('A = [f(1), 2]\n', 1, 0,
             "V „A“ jsou i jiné zápisy než texty a čísla; položky v něm aplikace nemění."),
        ]
        for text, line, index, message in cases:
            with self.assertRaises(ValueError) as caught:
                pyfacts.remove_item(text, line, index)
            self.assertEqual(str(caught.exception), message)

    def test_every_result_parses_and_changes_only_the_item(self):
        texts = [CODES, 'A = [\n    "x",\n    "y"\n]\n', 'A = ("x", "y")\nB = 2\n', "A = {'x',\n     'y',\n     }\n",
                 'class M:\n    A = {1: 2,\n         3: 4}\n\n    def f(self):\n        return "A"\n']
        for text in texts:
            record = pyfacts.containers(text)[0]
            key = None if record["shape"] != "dict" else ("9" if record["kinds"]["key"] == "number" else "new")
            value = "8" if record["kinds"]["value"] == "number" else "nová"
            added = pyfacts.add_item(text, record["line"], value, key)
            ast.parse(added)
            after = pyfacts.containers(added)[0]
            self.assertEqual(after["count"], record["count"] + 1)
            self.assertEqual(after["items"][:-1], record["items"])
            self.assertEqual((after["items"][-1]["key"], after["items"][-1]["value"]), (key, value))
            self.assertEqual(pyfacts.remove_item(added, record["line"], record["count"]), text)
            for index in range(record["count"]):
                removed = pyfacts.remove_item(text, record["line"], index)
                left = pyfacts.containers(removed) or [{"count": 1}]
                self.assertEqual(left[0]["count"], record["count"] - 1)


if __name__ == "__main__":
    unittest.main()
