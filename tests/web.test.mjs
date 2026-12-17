// Tests of the parts of the page that work without a browser. Run: node --test tests/
import assert from "node:assert/strict";
import { test } from "node:test";

import { Graph, plural } from "../codemap/web/graph.js";
import { indentUnit, lineHelp } from "../codemap/web/guide.js";
import { literalSource, literals, render, tokenize } from "../codemap/web/highlight.js";
import { BOX, layout, linkPath, separate, shortcuts } from "../codemap/web/layout.js";

const ids = (count) => Array.from({ length: count }, (_, index) => ({ id: `n${index}` }));

function overlaps(boxes) {
  const list = [...boxes.values()];
  for (let a = 0; a < list.length; a += 1) {
    for (let b = a + 1; b < list.length; b += 1) {
      const one = list[a];
      const two = list[b];
      if (one.x < two.x + two.w && two.x < one.x + one.w && one.y < two.y + two.h && two.y < one.y + one.h) return true;
    }
  }
  return false;
}

test("layout: a box that uses another one is above it", () => {
  const placed = layout(ids(4), [{ from: "n0", to: "n1" }, { from: "n1", to: "n2" }, { from: "n0", to: "n3" }]);
  const y = (id) => placed.boxes.get(id).y;
  assert.ok(y("n0") < y("n1") && y("n1") < y("n2") && y("n0") < y("n3"));
  assert.ok(!overlaps(placed.boxes));
});

test("layout: cycles and many boxes never overlap or get lost", () => {
  const nodes = ids(60);
  const links = [];
  for (let index = 0; index < 60; index += 1) {
    links.push({ from: `n${index}`, to: `n${(index * 7 + 3) % 60}` }, { from: `n${(index * 5) % 60}`, to: `n${index}` });
  }
  const placed = layout(nodes, links);
  assert.equal(placed.boxes.size, 60);
  assert.ok(!overlaps(placed.boxes));
  for (const box of placed.boxes.values()) {
    assert.ok(box.x >= 0 && box.y >= 0 && box.x + box.w <= placed.width && box.y + box.h <= placed.height);
  }
});

test("layout: surroundings above and below, boxes without links last", () => {
  const nodes = [{ id: "user", rail: "top" }, { id: "a" }, { id: "b" }, { id: "alone" }, { id: "used", rail: "bottom" },
    { id: "only-outside" }];
  const placed = layout(nodes, [{ from: "user", to: "a" }, { from: "a", to: "b" }, { from: "b", to: "used" },
    { from: "only-outside", to: "used" }]);
  const y = (id) => placed.boxes.get(id).y;
  assert.ok(y("user") < y("a") && y("b") < y("used"));
  assert.ok(y("only-outside") < y("used"), "a box linked only with the surroundings stays between the rails");
  assert.ok(y("alone") > y("used"));
  assert.equal(placed.looseFrom !== null, true);
});

test("layout: a long rail is split into rows", () => {
  const nodes = [{ id: "focus" }, ...Array.from({ length: 10 }, (_, index) => ({ id: `u${index}`, rail: "top" }))];
  const links = nodes.slice(1).map((node) => ({ from: node.id, to: "focus" }));
  const placed = layout(nodes, links, { railPerRow: 3 });
  const rows = new Set(nodes.slice(1).map((node) => placed.boxes.get(node.id).y));
  assert.equal(rows.size, 4);
  assert.ok(placed.width <= 3 * (BOX.width + BOX.gapX) + 2 * BOX.margin);
  assert.ok(!overlaps(placed.boxes));
});

test("separate keeps order and distance", () => {
  assert.deepEqual(separate([0, 100, 200], 50), [0, 100, 200]);
  const placed = separate([0, 0, 0], 10);
  assert.deepEqual(placed, [-10, 0, 10]);
});

test("linkPath goes around boxes in the rows between its ends", () => {
  const from = { x: 0, y: 0, w: 200, h: 60 };
  const middle = { x: 0, y: 120, w: 200, h: 60 };
  const to = { x: 0, y: 240, w: 200, h: 60 };
  const numbers = linkPath(from, to, [from, middle, to]).match(/-?\d+(\.\d+)?/g).map(Number);
  let crosses = false;
  for (let index = 0; index + 1 < numbers.length; index += 2) {
    const [x, y] = [numbers[index], numbers[index + 1]];
    if (x > middle.x && x < middle.x + middle.w && y > middle.y && y < middle.y + middle.h) crosses = true;
  }
  assert.equal(crosses, false);
  assert.match(linkPath(from, to, [from, to]), /^M/);
});

test("shortcuts: only links that have another way down", () => {
  const boxes = new Map([["a", { y: 0 }], ["b", { y: 100 }], ["c", { y: 200 }]]);
  const links = [{ key: "ab", from: "a", to: "b" }, { key: "bc", from: "b", to: "c" }, { key: "ac", from: "a", to: "c" },
    { key: "ca", from: "c", to: "a" }];
  assert.deepEqual([...shortcuts(links, boxes)], ["ac"]);
});

test("highlight: tokens and safe HTML", () => {
  const text = 'x = "a < b"  # note';
  const tokens = tokenize(text, "python");
  assert.deepEqual(tokens.map((token) => token.type), ["str", "com"]);
  const html = render(text, tokens);
  assert.ok(html.includes("&lt;") && !html.includes("< b"));
  assert.deepEqual(tokenize("const a = `x ${y}`; // c", "javascript").map((token) => token.type), ["kw", "str", "com"]);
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
