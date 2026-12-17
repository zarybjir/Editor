// Tests of the parts of the page that work without a browser. Run: node --test tests/
import assert from "node:assert/strict";
import { test } from "node:test";

import { Graph, plural } from "../codemap/web/graph.js";
import { indentUnit, lineHelp } from "../codemap/web/guide.js";
import { literalSource, literals, render, tokenize } from "../codemap/web/highlight.js";
import { distanceToSegment, place, scene, segment } from "../codemap/web/galaxylayout.js";
import { BOX, layout, linkPath, separate } from "../codemap/web/layout.js";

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

test("linkPath is a straight line from edge to edge", () => {
  const from = { x: 0, y: 0, w: 200, h: 60 };
  const to = { x: 300, y: 200, w: 200, h: 60 };
  const path = linkPath(from, to);
  assert.match(path, /^M[\d.,-]+ L[\d.,-]+$/);
  const [x1, y1, x2, y2] = path.match(/-?\d+(\.\d+)?/g).map(Number);
  assert.ok(y1 === 60 && x1 > 100 && x1 < 200, "starts on the bottom edge of the first box");
  assert.ok(y2 < 200 && y2 > 190 && x2 > 300, "ends just above the second box");
  assert.equal(linkPath(from, from), "");
});

function tree(counts, depth = 0, name = "n") {
  const node = { id: name, start: 1, end: 5 + depth, children: [] };
  if (depth < counts.length) {
    for (let index = 0; index < counts[depth]; index += 1) node.children.push(tree(counts, depth + 1, `${name}.${index}`));
  }
  return node;
}

test("galaxy: parts lie inside their system and do not overlap", () => {
  for (const counts of [[1], [2], [5, 3], [23, 9, 4], [60], [3, 1, 40]]) {
    const root = place(tree(counts));
    const stack = [root];
    while (stack.length) {
      const node = stack.pop();
      const kids = node.children;
      for (let a = 0; a < kids.length; a += 1) {
        const one = kids[a];
        assert.ok(Math.hypot(one.gx - node.gx, one.gy - node.gy) + one.gr <= node.gr + 1e-9, `${one.id} inside ${node.id}`);
        for (let b = a + 1; b < kids.length; b += 1) {
          const two = kids[b];
          assert.ok(Math.hypot(one.gx - two.gx, one.gy - two.gy) >= one.gr + two.gr - 1e-9, `${one.id} overlaps ${two.id}`);
        }
        stack.push(one);
      }
    }
  }
});

test("scene: the chosen part is on the left, smaller parts on the right, nothing overlaps", () => {
  for (const counts of [[3], [23, 9], [60], [140, 2]]) {
    const root = place(tree(counts));
    const focus = root.children[0];
    const others = root.children.slice(1, 9);
    for (const [width, height] of [[1050, 750], [700, 480]]) {
      const view = scene({ focus: root, trail: [], parts: root.children, usedBy: [], uses: [] }, width, height);
      const chosen = view.items.find((item) => item.role === "focus");
      const parts = view.items.filter((item) => item.role === "part");
      assert.equal(parts.length, root.children.length);
      for (const part of parts) {
        assert.ok(part.x - part.r >= chosen.x + chosen.r, "a part lies to the right of the chosen one");
        assert.ok(part.r < chosen.r, "a part is smaller than the chosen one");
        assert.ok(part.y - part.r >= 0 && part.y + part.r <= height, "a part fits the height");
      }
      for (let a = 0; a < parts.length; a += 1) {
        for (let b = a + 1; b < parts.length; b += 1) {
          assert.ok(Math.hypot(parts[a].x - parts[b].x, parts[a].y - parts[b].y) >= parts[a].r + parts[b].r - 1e-6, "parts overlap");
        }
      }
      const deep = scene({ focus, trail: [root], parts: focus.children, usedBy: others, uses: others }, width, height);
      const back = deep.items.find((item) => item.role === "trail");
      const inner = deep.items.find((item) => item.role === "focus");
      assert.ok(back.r > inner.r && back.x < inner.x, "the part around is bigger and on the left");
      assert.ok(back.x + back.r < inner.x - inner.r, "the way back does not cover the chosen part");
      const linked = deep.items.filter((item) => item.role === "usedBy" || item.role === "uses");
      assert.ok(linked.length > 0 && linked.every((item) => item.x - item.r > inner.x + inner.r));
      const below = deep.items.filter((item) => item.role === "part");
      for (const item of linked) {
        for (const part of below) {
          assert.ok(Math.hypot(item.x - part.x, item.y - part.y) >= item.r + part.r, "a linked part covers a part");
        }
      }
    }
  }
});

test("galaxy: a link is a straight segment between the edges of two discs", () => {
  const line = segment(0, 0, 10, 100, 0, 20);
  assert.deepEqual([line.x1, line.y1, line.x2, line.y2, line.length], [10, 0, 80, 0, 70]);
  assert.equal(segment(0, 0, 10, 15, 0, 10), null);
  assert.equal(distanceToSegment(45, 5, line), 5);
  assert.equal(distanceToSegment(0, 0, line), 10);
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
