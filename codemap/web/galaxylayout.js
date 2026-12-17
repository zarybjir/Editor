// Positions on the map. `place` arranges what is inside every part (its points of code on orbits),
// `scene` arranges one view: the chosen part on the left, what it breaks down into and what it is
// linked with on the right. Pure computation (no DOM), tested with `node --test`.

const FULL = Math.PI * 2;
const GOLDEN = 2.399963;

// Size of a part without children: longer code is a slightly bigger body.
export function leafRadius(node) {
  if (node.kind === "file" || node.kind === "folder") return 1.7;
  const lines = Math.max(1, (node.end || 1) - (node.start || 1) + 1);
  return Math.min(2.6, 0.8 + 0.3 * Math.log2(1 + lines / 3));
}

// Room of a system on its orbit: a bigger whole is bigger (it looks closer), but not in proportion,
// so that small parts of the same level stay visible. Its own parts are drawn scaled down into this room.
export function systemRadius(count) {
  return Math.min(13, 1.5 + 0.95 * Math.log2(1 + count));
}

function finish(node, inner) {
  node.inner = inner;
  node.count = node.children.reduce((sum, kid) => sum + 1 + (kid.count || 0), 0);
  node.r = systemRadius(node.count);
}

// Sets r (radius), ox/oy (offset from the parent's centre) and rings (orbit radii) on every node below `node`.
function arrange(node) {
  const kids = node.children || [];
  node.rings = [];
  if (!kids.length) {
    node.r = leafRadius(node);
    return;
  }
  kids.forEach(arrange);
  const sorted = kids.slice().sort((a, b) => b.r - a.r);
  if (sorted.length === 1) {
    sorted[0].ox = 0;
    sorted[0].oy = 0;
    finish(node, sorted[0].r * 1.45 + 0.6);
    return;
  }
  const core = sorted[0].r * 0.5 + 0.7;
  let radius = core + sorted[0].r;
  let index = 0;
  let ringNo = 0;
  let edge = radius;
  while (index < sorted.length) {
    const first = sorted[index];
    const gap = 0.45 + 0.14 * first.r;
    const ring = [];
    let used = 0;
    while (index < sorted.length) {
      const kid = sorted[index];
      const width = 2 * Math.asin(Math.min(1, (kid.r + gap / 2) / radius));
      if (ring.length && used + width > FULL) break;
      ring.push({ kid, width });
      used += width;
      index += 1;
    }
    const spare = Math.max(0, FULL - used) / ring.length;
    let angle = ringNo * GOLDEN - Math.PI / 2;
    for (const { kid, width } of ring) {
      const at = angle + (width + spare) / 2;
      kid.ox = Math.cos(at) * radius;
      kid.oy = Math.sin(at) * radius;
      angle += width + spare;
    }
    node.rings.push(radius);
    edge = radius + first.r;
    if (index < sorted.length) radius = edge + gap + sorted[index].r;
    ringNo += 1;
  }
  finish(node, edge + 0.5 + 0.1 * sorted[0].r);
}

// Absolute positions: gx, gy (centre), gr (radius) and grings (orbits) on every node of the tree under `root`.
export function place(root) {
  arrange(root);
  root.ox = 0;
  root.oy = 0;
  if (root.inner) root.r = root.inner;      // the project itself is not scaled down
  const stack = [[root, 0, 0, 1]];
  while (stack.length) {
    const [node, px, py, scale] = stack.pop();
    node.gx = px + node.ox * scale;
    node.gy = py + node.oy * scale;
    node.gr = node.r * scale;
    const within = node.inner ? scale * (node.r / node.inner) : scale;
    node.grings = node.rings.map((ring) => ring * within);
    node.maxKid = Math.max(0, ...(node.children || []).map((kid) => kid.r)) * within;
    for (const kid of node.children || []) stack.push([kid, node.gx, node.gy, within]);
  }
  return root;
}

// Columns of discs filled from the top, biggest first. `unit` is pixels per unit of node.r.
function columns(parts, unit, cap, height, labelled) {
  const cols = [];
  let col = null;
  for (const node of parts) {
    const r = Math.max(3, Math.min(cap, node.r * unit));
    const h = 2 * r + (labelled ? 22 : 5);
    const w = Math.max(2 * r, labelled ? 112 : 0) + (labelled ? 12 : 5);
    if (!col || col.height + h > height) {
      col = { cells: [], height: 0, width: 0 };
      cols.push(col);
    }
    col.cells.push({ node, r, h });
    col.height += h;
    col.width = Math.max(col.width, w);
  }
  return { cols, width: cols.reduce((sum, item) => sum + item.width, 0) };
}

function pack(parts, x, y, width, height, cap) {
  if (!parts.length) return [];
  const sorted = parts.slice().sort((a, b) => b.r - a.r);
  const biggest = sorted[0].r;
  const search = (labelled) => {
    let low = 0;
    let high = cap / biggest;
    for (let step = 0; step < 22; step += 1) {
      const middle = (low + high) / 2;
      if (columns(sorted, middle, cap, height, labelled).width <= width) low = middle;
      else high = middle;
    }
    return low;
  };
  let labelled = true;
  let unit = search(true);
  if (unit * biggest < 8) {
    labelled = false;
    unit = Math.max(search(false), 3 / biggest);
  }
  const { cols } = columns(sorted, unit, cap, height, labelled);
  const items = [];
  let left = x;
  for (const col of cols) {
    let top = y + Math.max(0, (height - col.height) / 2);
    for (const cell of col.cells) {
      items.push({ key: cell.node.id, node: cell.node, role: "part", x: left + col.width / 2, y: top + cell.r, r: cell.r, label: labelled });
      top += cell.h;
    }
    left += col.width;
  }
  return items;
}

// One view of the map, in pixels of a canvas `width` × `height`. From the left: the parts the chosen one
// lies in (big, cut by the edge), the chosen part, and on the right its parts (middle), the parts that
// use it (top) and the parts it uses (bottom). Nodes need `r` from `place`.
// view: { focus, trail: [parent, grandparent, ...], parts: [node], usedBy: [node], uses: [node] }
export function scene(view, width, height) {
  const items = [];
  const captions = [];
  const R = Math.max(36, Math.min(170, height * 0.2, width * 0.14));
  const strip = view.trail.length ? Math.max(44, width * 0.06) : 0;
  const gap = Math.max(22, width * 0.03);
  const fx = strip + gap + R;
  const fy = height / 2 + 10;
  items.push({ key: view.focus.id, node: view.focus, role: "focus", x: fx, y: fy, r: R });
  view.trail.slice(0, 2).forEach((node, depth) => {
    const r = R * (depth ? 4.2 : 2.5);
    const edge = depth ? strip * 0.38 : strip;
    items.push({ key: node.id, node, role: "trail", depth, x: edge - r, y: fy, r });
  });
  const x0 = fx + R + Math.max(40, width * 0.05);
  const x1 = width - 14;
  const top = 12;
  const bottom = height - 10;
  const band = Math.max(84, Math.min(124, height * 0.19));
  const row = (nodes, role, y, spare) => {
    const room = Math.max(1, Math.floor((x1 - x0 - spare) / 108));
    nodes.slice(0, room).forEach((node, index) => {
      items.push({ key: `${role}:${node.id}`, node, role, x: x0 + 54 + index * 108, y: y + 44, r: node.children && node.children.length ? 17 : 11, label: true });
    });
    captions.push({ role, x: x0, y, total: nodes.length, shown: Math.min(room, nodes.length) });
  };
  let partsTop = top;
  let partsBottom = bottom;
  if (view.usedBy.length) {
    row(view.usedBy, "usedBy", top, 190);      // the buttons of the map are in the top right corner
    partsTop += band;
  }
  if (view.uses.length) {
    row(view.uses, "uses", bottom - band + 8, 0);
    partsBottom -= band;
  }
  if (view.parts.length) {
    captions.push({ role: "parts", x: x0, y: partsTop, total: view.parts.length, shown: view.parts.length });
    items.push(...pack(view.parts, x0, partsTop + 24, x1 - x0, partsBottom - partsTop - 28, R * 0.55));
  }
  return { items, captions, focus: { x: fx, y: fy, r: R } };
}

// Straight link between two discs: from the edge of one to the edge of the other (null when they overlap).
export function segment(ax, ay, ar, bx, by, br) {
  const dx = bx - ax;
  const dy = by - ay;
  const length = Math.hypot(dx, dy);
  if (length <= ar + br || length === 0) return null;
  const ux = dx / length;
  const uy = dy / length;
  return { x1: ax + ux * ar, y1: ay + uy * ar, x2: bx - ux * br, y2: by - uy * br, ux, uy, length: length - ar - br };
}

export function distanceToSegment(px, py, line) {
  const dx = line.x2 - line.x1;
  const dy = line.y2 - line.y1;
  const size = dx * dx + dy * dy;
  const t = size ? Math.max(0, Math.min(1, ((px - line.x1) * dx + (py - line.y1) * dy) / size)) : 0;
  return Math.hypot(px - (line.x1 + t * dx), py - (line.y1 + t * dy));
}
