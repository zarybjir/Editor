"""Reading of source files: parts of a file (symbols) and links between them."""
import unittest

from codemap import braces, checks, pyanalysis
from codemap.model import CLASS, CODE, FUNCTION, VALUE

PY_SHOP = '''"""Prices."""
from . import settings
from .goods import Goods, find

RATE = 21


class Basket:
    """Items of one purchase."""

    def __init__(self):
        self.items = []
        self.first = Goods("x")

    def total(self):
        return sum(price(item) for item in self.items) + self.first.weight()

    def pay(self):
        return self.total() * settings.RATE


def price(item):
    return find(item).cost * RATE


if __name__ == "__main__":
    print(Basket().pay())
'''

PY_GOODS = '''class Goods:
    def __init__(self, name):
        self.name = name
        self.cost = 1

    def weight(self):
        return 2


def find(name):
    return Goods(name)
'''

PY_SETTINGS = "RATE = 21\n"


def links_of(files: dict) -> set:
    infos = {path: pyanalysis.analyze(path, text) for path, text in files.items()}
    return {(link.source, link.target, link.kind) for link in pyanalysis.PyResolver(infos).links()}


class PythonTest(unittest.TestCase):
    def test_symbols(self):
        info = pyanalysis.analyze("shop/prices.py", PY_SHOP)
        found = {symbol.qual: symbol for symbol in info.symbols}
        self.assertEqual(found["Basket"].kind, CLASS)
        self.assertEqual(found["Basket.total"].kind, FUNCTION)
        self.assertEqual(found["RATE"].kind, VALUE)
        self.assertEqual(found["price"].signature, "price(item)")
        self.assertEqual(found["Basket"].doc, "Items of one purchase.")
        self.assertEqual((found["Basket"].start, found["Basket"].end), (8, 19))
        self.assertEqual(info.doc, "Prices.")
        free = [symbol for symbol in info.symbols if symbol.kind == CODE]
        self.assertEqual([(symbol.start, symbol.end) for symbol in free], [(26, 27)])

    def test_links_between_files(self):
        links = links_of({"shop/__init__.py": "", "shop/prices.py": PY_SHOP, "shop/goods.py": PY_GOODS,
                          "shop/settings.py": PY_SETTINGS})
        own = "shop/prices.py::"
        self.assertIn((own + "price", "shop/goods.py::find", "call"), links)
        self.assertIn((own + "price", own + "RATE", "use"), links)
        self.assertIn((own + "Basket.total", own + "price", "call"), links)
        self.assertIn((own + "Basket.pay", own + "Basket.total", "call"), links)          # self.method()
        self.assertIn((own + "Basket.pay", "shop/settings.py::RATE", "use"), links)       # module.NAME
        self.assertIn((own + "Basket.total", "shop/goods.py::Goods.weight", "call"), links)  # self.attr.method()
        self.assertIn((own + "Basket.__init__", "shop/goods.py::Goods", "call"), links)

    def test_broken_file_is_reported_not_raised(self):
        info = pyanalysis.analyze("bad.py", "def f(:\n    pass\n")
        self.assertTrue(info.problem)
        self.assertEqual(info.symbols, [])


KOTLIN = '''package app

import app.data.Repo

// ---- screen ----
class Screen(private val repo: Repo) {
    val title = "Orders"

    fun show() {
        val orders = repo.loadOrders()
        render(orders)
    }

    private fun render(orders: List<String>) {
        println(title + orders.size)
    }
}

fun start() {
    Screen(Repo()).show()
}
'''

KOTLIN_REPO = '''package app.data

class Repo {
    fun loadOrders(): List<String> {
        return listOf("a")   // { not a block }
    }
}
'''

JS = '''const SPEED = 4;
const double = (value) => value * 2;

function move(player) {
  player.x += double(SPEED);
  return "} still a string";
}

class Player {
  constructor() { this.x = 0; }
  step() { move(this); }
}

move(new Player());
'''

HTML = '''<!DOCTYPE html>
<html>
<head><title>Game</title></head>
<body>
<button onclick="start()">Start</button>
<script>
const LIVES = 3;
function start() {
  reset(LIVES);
}
function reset(count) {
  return count;
}
</script>
</body>
</html>
'''


def brace_links(files: dict) -> set:
    infos = {path: braces.analyze(path, text, lang) for path, (lang, text) in files.items()}
    return {(link.source, link.target) for link in braces.BraceResolver(infos).links()}


class BraceLanguagesTest(unittest.TestCase):
    def test_kotlin(self):
        info = braces.analyze("app/Screen.kt", KOTLIN, "kotlin")
        found = {symbol.qual: symbol for symbol in info.symbols}
        self.assertEqual(found["Screen"].kind, CLASS)
        self.assertEqual(found["Screen.show"].kind, FUNCTION)
        self.assertEqual(found["Screen.title"].kind, VALUE)
        self.assertEqual((found["Screen.show"].start, found["Screen.show"].end), (9, 12))
        links = brace_links({"app/Screen.kt": ("kotlin", KOTLIN), "app/data/Repo.kt": ("kotlin", KOTLIN_REPO)})
        self.assertIn(("app/Screen.kt::Screen.show", "app/Screen.kt::Screen.render"), links)
        self.assertIn(("app/Screen.kt::Screen.show", "app/data/Repo.kt::Repo.loadOrders"), links)
        self.assertIn(("app/Screen.kt::Screen.render", "app/Screen.kt::Screen.title"), links)
        self.assertIn(("app/Screen.kt::start", "app/Screen.kt::Screen"), links)

    def test_braces_in_strings_and_comments_do_not_count(self):
        info = braces.analyze("app/data/Repo.kt", KOTLIN_REPO, "kotlin")
        found = {symbol.qual: symbol for symbol in info.symbols}
        self.assertEqual((found["Repo"].start, found["Repo"].end), (3, 7))
        self.assertEqual((found["Repo.loadOrders"].start, found["Repo.loadOrders"].end), (4, 6))

    def test_javascript(self):
        info = braces.analyze("game.js", JS, "javascript")
        found = {symbol.qual: symbol for symbol in info.symbols}
        self.assertEqual(found["SPEED"].kind, VALUE)
        self.assertEqual(found["double"].kind, FUNCTION)        # arrow function in a constant
        self.assertEqual((found["move"].start, found["move"].end), (4, 7))
        self.assertEqual(found["Player.step"].kind, FUNCTION)
        self.assertTrue(any(symbol.kind == CODE and symbol.start == 14 for symbol in info.symbols))
        links = brace_links({"game.js": ("javascript", JS)})
        self.assertIn(("game.js::move", "game.js::double"), links)
        self.assertIn(("game.js::move", "game.js::SPEED"), links)
        self.assertIn(("game.js::Player.step", "game.js::move"), links)

    def test_html_scripts(self):
        info = braces.analyze("index.html", HTML, "html")
        found = {symbol.qual: symbol for symbol in info.symbols}
        self.assertEqual((found["start"].start, found["start"].end), (8, 10))
        self.assertEqual(found["LIVES"].kind, VALUE)
        links = brace_links({"index.html": ("html", HTML)})
        self.assertIn(("index.html::start", "index.html::reset"), links)
        self.assertIn(("index.html::start", "index.html::LIVES"), links)


class ChecksTest(unittest.TestCase):
    def test_python(self):
        self.assertEqual(checks.check("a.py", "x = 1\n"), [])
        problems = checks.check("a.py", "def f():\nreturn 1\n")
        self.assertEqual(problems[0]["line"], 2)
        self.assertEqual(problems[0]["severity"], "error")
        self.assertTrue(problems[0]["message"])

    def test_brackets(self):
        self.assertEqual(checks.check("a.kt", KOTLIN), [])
        self.assertEqual(checks.check("a.js", JS), [])
        self.assertEqual(checks.check("a.html", HTML), [])
        problems = checks.check("a.js", "function f() {\n  return (1 + 2;\n}\n")
        self.assertTrue(problems)
        problems = checks.check("a.kt", KOTLIN.rstrip()[:-1])      # the last } is missing
        self.assertTrue(problems)

    def test_json_and_xml(self):
        self.assertEqual(checks.check("a.json", '{"a": [1, 2]}'), [])
        self.assertEqual(checks.check("a.json", '{"a": [1, 2,]}')[0]["line"], 1)
        self.assertEqual(checks.check("a.xml", "<a><b/></a>"), [])
        self.assertTrue(checks.check("a.xml", "<a><b></a>"))

    def test_plain_text_is_never_refused(self):
        self.assertEqual(checks.check("notes.txt", "((("), [])
        self.assertEqual(checks.check("README.md", "a ( b"), [])


if __name__ == "__main__":
    unittest.main()
