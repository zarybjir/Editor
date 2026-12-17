// Positions of the whole project as one galaxy: every part is a disc, a part that contains others
// carries them on orbits around its centre. Pure computation (no DOM), tested with `node --test`.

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
