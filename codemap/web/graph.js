// The map as data: nodes in a tree (project > folder > file > class > function) and links between them.
// No DOM here – the functions only answer questions like "what is on this level" and "who uses this".

export const ROOT = "/";

export const KIND = {
  project: { one: "Projekt", many: "projekty", container: true, plain: "Projekt je celý program: všechny jeho složky a soubory." },
  folder: { one: "Složka", many: "složky", container: true, plain: "Složka drží pohromadě soubory, které k sobě patří." },
  file: { one: "Soubor", many: "soubory", container: true, plain: "Soubor je jeden list s kódem. Uvnitř bývají funkce a hodnoty." },
  section: { one: "Oddíl", many: "oddíly", container: true, plain: "Oddíl je pojmenovaný úsek dlouhého souboru." },
  class: { one: "Třída", many: "třídy", container: true, plain: "Třída je skupina funkcí, které patří k jedné věci." },
  function: { one: "Funkce", many: "funkce", container: false, plain: "Funkce je pojmenovaný návod: říká počítači krok za krokem, co má udělat." },
  value: { one: "Hodnota", many: "hodnoty", container: false, plain: "Hodnota je pojmenované číslo, text nebo seznam. Její změnou se změní chování programu." },
  code: { one: "Volný kód", many: "úseky volného kódu", container: false, plain: "Volný kód jsou příkazy, které se provedou hned po spuštění souboru." },
};

export const LINK = {
  call: "volá",
  use: "používá",
  import: "načítá",
  inherit: "rozšiřuje",
  file: "odkazuje na soubor",
};

// Czech plural: 1 funkce, 2 funkce, 5 funkcí
const PLURALS = {
  folder: ["složka", "složky", "složek"],
  file: ["soubor", "soubory", "souborů"],
  section: ["oddíl", "oddíly", "oddílů"],
  class: ["třída", "třídy", "tříd"],
  function: ["funkce", "funkce", "funkcí"],
  value: ["hodnota", "hodnoty", "hodnot"],
  code: ["úsek volného kódu", "úseky volného kódu", "úseků volného kódu"],
  line: ["řádek", "řádky", "řádků"],
  link: ["vazba", "vazby", "vazeb"],
  place: ["místo", "místa", "míst"],
  item: ["položka", "položky", "položek"],
  test: ["test", "testy", "testů"],
  change: ["změna", "změny", "změn"],
};

export function plural(count, word) {
  const forms = PLURALS[word] || [word, word, word];
  const form = count === 1 ? forms[0] : count >= 2 && count <= 4 ? forms[1] : forms[2];
  return `${count} ${form}`;
}

// "na 1 místě", "na 3 místech"
export function atPlaces(count) {
  return `${count} ${count === 1 ? "místě" : "místech"}`;
}

export class Graph {
  constructor(data) {
    this.version = data.version;
    this.root = data.root;
    this.name = data.name;
    this.nodes = data.nodes;
    this.byId = new Map();
    this.nodes.forEach((node, index) => {
      node.index = index;
      node.children = [];
      node.out = [];
      node.in = [];
      this.byId.set(node.id, node);
    });
    for (const node of this.nodes) {
      node.parentNode = node.parent === null ? null : this.byId.get(node.parent) || null;
      if (node.parentNode) node.parentNode.children.push(node);
    }
    for (const node of this.nodes) {
      node.depth = 0;
      for (let up = node.parentNode; up; up = up.parentNode) node.depth += 1;
    }
    this.edges = data.edges.map(([from, to, kind, guess, lines]) => {
      const edge = { from: this.nodes[from], to: this.nodes[to], kind, guess: !!guess, lines };
      edge.from.out.push(edge);
      edge.to.in.push(edge);
      return edge;
    });
  }

  node(id) {
    return this.byId.get(id) || null;
  }

  isContainer(node) {
    return KIND[node.kind].container && (node.children.length > 0 || node.kind !== "file");
  }

  // Path from the project down to the node.
  trail(node) {
    const trail = [];
    for (let at = node; at; at = at.parentNode) trail.unshift(at);
    return trail;
  }

  contains(ancestor, node) {
    for (let at = node; at; at = at.parentNode) if (at === ancestor) return true;
    return false;
  }

  // The child of `container` that holds `node` (null when the node is the container or lies outside).
  childToward(container, node) {
    let at = node;
    while (at && at.parentNode !== container) at = at.parentNode;
    return at || null;
  }

  // For a node outside `container`: the nearest "neighbour" – the branch next to the container's own branch.
  outsideRepresentative(container, node) {
    const mine = new Set(this.trail(container));
    let at = node;
    while (at.parentNode && !mine.has(at.parentNode)) at = at.parentNode;
    return at;
  }

  // All nodes in the subtree including the node itself.
  subtree(node) {
    const all = [];
    const stack = [node];
    while (stack.length) {
      const at = stack.pop();
      all.push(at);
      for (const child of at.children) stack.push(child);
    }
    return all;
  }

  countInside(node) {
    const counts = {};
    for (const inner of this.subtree(node)) {
      if (inner !== node) counts[inner.kind] = (counts[inner.kind] || 0) + 1;
    }
    return counts;
  }

  // What the map shows inside `container`: its children, links between them and the nearest surroundings.
  level(container) {
    const children = container.children.slice();
    const inside = new Map();
    const pair = new Map();
    const outside = new Map();
    const add = (map, key, from, to, edge) => {
      let item = map.get(key);
      if (!item) {
        item = { from, to, edges: [], guess: true };
        map.set(key, item);
      }
      item.edges.push(edge);
      item.guess = item.guess && edge.guess;
    };
    for (const child of children) {
      for (const inner of this.subtree(child)) inside.set(inner, child);
    }
    for (const [inner, child] of inside) {
      for (const edge of inner.out) {
        const target = inside.get(edge.to);
        if (target === child) continue;
        if (target) {
          add(pair, `${child.index}>${target.index}`, child, target, edge);
        } else if (edge.to !== container && !this.contains(edge.to, container)) {
          const other = this.outsideRepresentative(container, edge.to);
          add(outside, `${child.index}>${other.index}`, child, other, edge);
        }
      }
      for (const edge of inner.in) {
        if (inside.has(edge.from) || edge.from === container || this.contains(edge.from, container)) continue;
        const other = this.outsideRepresentative(container, edge.from);
        add(outside, `${other.index}>${child.index}`, other, child, edge);
      }
    }
    return { children, links: [...pair.values()], outside: [...outside.values()] };
  }

  // Everything one node (with all it contains) uses and is used by, as exact nodes.
  relations(node) {
    const inside = new Set(this.subtree(node));
    const uses = new Map();
    const usedBy = new Map();
    const add = (map, other, edge) => {
      let item = map.get(other);
      if (!item) {
        item = { node: other, edges: [], guess: true };
        map.set(other, item);
      }
      item.edges.push(edge);
      item.guess = item.guess && edge.guess;
    };
    for (const inner of inside) {
      for (const edge of inner.out) if (!inside.has(edge.to)) add(uses, edge.to, edge);
      for (const edge of inner.in) if (!inside.has(edge.from)) add(usedBy, edge.from, edge);
    }
    const order = (a, b) => b.edges.length - a.edges.length || a.node.name.localeCompare(b.node.name);
    return { uses: [...uses.values()].sort(order), usedBy: [...usedBy.values()].sort(order) };
  }

  // Short text "where it is": file and the class around.
  place(node) {
    if (node.kind === "project") return "";
    if (node.kind === "folder" || node.kind === "file") return node.path;
    const names = [];
    for (let at = node.parentNode; at && at.kind !== "file"; at = at.parentNode) {
      if (at.kind !== "section") names.unshift(at.name);
    }
    const file = node.path.split("/").pop();
    return names.length ? `${file} › ${names.join(" › ")}` : file;
  }

  // Nodes whose name or description contains the text; best matches first.
  findByName(query, limit = 40) {
    const needle = query.trim().toLowerCase();
    if (!needle) return [];
    const found = [];
    for (const node of this.nodes) {
      if (node.kind === "project" || node.kind === "code") continue;
      const name = node.name.toLowerCase();
      const at = name.indexOf(needle);
      let score = -1;
      if (at === 0 && name.length === needle.length) score = 0;
      else if (at === 0) score = 1;
      else if (at > 0) score = 2;
      else if ((node.note || "").toLowerCase().includes(needle)) score = 3;
      else if ((node.desc || "").toLowerCase().includes(needle)) score = 4;
      if (score >= 0) found.push({ node, score });
    }
    found.sort((a, b) => a.score - b.score || a.node.depth - b.node.depth || a.node.name.localeCompare(b.node.name));
    return found.slice(0, limit).map((item) => item.node);
  }

  // Deepest node of a file that contains the line.
  nodeAtLine(path, line) {
    let best = this.node(path);
    if (!best) return null;
    let moved = true;
    while (moved) {
      moved = false;
      for (const child of best.children) {
        if (child.start <= line && line <= child.end) {
          best = child;
          moved = true;
          break;
        }
      }
    }
    return best;
  }
}

// One line that says what a container holds: "12 funkcí, 3 hodnoty".
export function contentSummary(graph, node) {
  const counts = graph.countInside(node);
  const order = ["folder", "file", "class", "function", "value"];
  const parts = order.filter((kind) => counts[kind]).map((kind) => plural(counts[kind], kind));
  return parts.slice(0, 3).join(", ");
}
