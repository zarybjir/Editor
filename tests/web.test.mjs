// Tests of the parts of the page that work without a browser. Run: node --test tests/
import assert from "node:assert/strict";
import { test } from "node:test";

import { backspaceStep, scrollForCursor } from "../codemap/web/editor.js";
import { Graph, atPlaces, plural } from "../codemap/web/graph.js";
import { indentUnit, lineHelp } from "../codemap/web/guide.js";
import { literalSource, literals, render, tokenize } from "../codemap/web/highlight.js";

test("highlight: tokens and safe HTML", () => {
  const text = 'x = "a < b"  # note';
  const tokens = tokenize(text, "python");
  assert.deepEqual(tokens.map((token) => token.type), ["str", "com"]);
  const html = render(text, tokens);
  assert.ok(html.includes("&lt;") && !html.includes("< b"));
  assert.deepEqual(tokenize("const a = `x ${y}`; // c", "javascript").map((token) => token.type), ["kw", "str", "com"]);
});

test("values: a negative number keeps its sign, a subtraction does not", () => {
  const text = "A = -1\nB = f(x, -2.5)\nC = a - 3\nD = [4, -5]\nreturn -6\n";
  const found = literals(text, tokenize(text, "python"), 1);
  assert.deepEqual(found.map((item) => [item.label, item.value, text.slice(item.start, item.end)]),
    [["A", "-1", "-1"], ["f(…)", "-2.5", "-2.5"], ["", "3", "3"], ["D", "4", "4"], ["", "-5", "-5"], ["", "-6", "-6"]]);
  assert.equal(literalSource(found[0], "-7"), "-7");
  assert.equal(literalSource(found[0], "\u22127,5"), "-7.5");
  assert.equal(literalSource(found[0], "7"), "7");
  assert.equal(literalSource(found[0], "- -7"), null);
});

test("editor: the cursor is not left under the line numbers", () => {
  assert.equal(scrollForCursor(500, 300), 300);
  assert.equal(scrollForCursor(14, 300), 0);
  assert.equal(scrollForCursor(250, 300), 130);
  assert.equal(scrollForCursor(14, 0), 0);
});

test("values: texts, numbers and switches from the code", () => {
  const text = 'NAZEV = "Obchod"\nSLEVA = 5\nZAP = True\nVETA = f"{a} Kč"\n';
  const found = literals(text, tokenize(text, "python"), 10);
  assert.deepEqual(found.map((item) => [item.kind, item.label, item.line, item.value]),
    [["text", "NAZEV", 10, "Obchod"], ["number", "SLEVA", 11, "5"], ["bool", "ZAP", 12, "True"], ["text", "VETA", 13, "{a} Kč"]]);
  assert.equal(found[3].template, true);
  assert.equal(literalSource(found[0], 'Obchod "U Mapy"'), '"Obchod \\"U Mapy\\""');
  assert.equal(literalSource(found[1], "7.5"), "7.5");
  assert.equal(literalSource(found[1], "sedm"), null);
  assert.equal(literalSource(found[2], "False"), "False");
});

test("guide: explanation of a line", () => {
  assert.equal(lineHelp("    return x", "python").title, "Výsledek funkce");
  assert.ok(lineHelp("if (a > 1) {", "javascript").title);
  assert.equal(indentUnit("def f():\n    return 1\n"), "    ");
});

test("guide: a value with a stated kind and a changed value are not a continued expression", () => {
  assert.equal(lineHelp("    ci_decimals: int = 1", "python").title, "Uložení hodnoty");
  assert.equal(lineHelp("        f.overdue += amount", "python").title, "Změna hodnoty");
});

test("editor: Backspace in the leading spaces removes one level", () => {
  assert.equal(backspaceStep("        ", "    "), 4);
  assert.equal(backspaceStep("      ", "    "), 2);
  assert.equal(backspaceStep("    x = ", "    "), 1);
  assert.equal(backspaceStep("", "    "), 1);
  assert.equal(backspaceStep("\t\t", "\t"), 1);
});

test("graph: Czech forms of a count", () => {
  assert.equal(atPlaces(1), "1 místě");
  assert.equal(atPlaces(4), "4 místech");
  assert.equal(plural(2, "item"), "2 položky");
  assert.equal(plural(5, "test"), "5 testů");
});

test("graph: levels, links raised to the shown level, plural", () => {
  const data = {
    version: 1, root: "/p", name: "p",
    nodes: [
      { id: "/", parent: null, kind: "project", name: "p", path: "" },
      { id: "a.py", parent: "/", kind: "file", name: "a.py", path: "a.py" },
      { id: "b.py", parent: "/", kind: "file", name: "b.py", path: "b.py" },
      { id: "a.py::f", parent: "a.py", kind: "function", name: "f", path: "a.py", start: 1, end: 2 },
      { id: "a.py::g", parent: "a.py", kind: "function", name: "g", path: "a.py", start: 4, end: 5 },
      { id: "b.py::h", parent: "b.py", kind: "function", name: "h", path: "b.py", start: 1, end: 2 },
    ],
    edges: [[3, 4, "call", 0, [2]], [3, 5, "call", 0, [2]], [4, 5, "call", 1, [5]]],
  };
  const graph = new Graph(data);
  const root = graph.level(graph.node("/"));
  assert.deepEqual(root.children.map((node) => node.id), ["a.py", "b.py"]);
  assert.equal(root.links.length, 1);
  assert.equal(root.links[0].from.id, "a.py");
  assert.equal(root.links[0].edges.length, 2);
  const file = graph.level(graph.node("a.py"));
  assert.deepEqual(file.links.map((link) => `${link.from.id}>${link.to.id}`), ["a.py::f>a.py::g"]);
  assert.equal(file.outside.length, 2);
  const relations = graph.relations(graph.node("b.py::h"));
  assert.deepEqual(relations.usedBy.map((item) => item.node.id).sort(), ["a.py::f", "a.py::g"]);
  assert.equal(graph.nodeAtLine("a.py", 4).id, "a.py::g");
  assert.equal(plural(1, "function"), "1 funkce");
  assert.equal(plural(5, "function"), "5 funkcí");
  assert.equal(plural(3, "file"), "3 soubory");
});
