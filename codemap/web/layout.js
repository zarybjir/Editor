// Layout of one level of the map: boxes in rows, a box that uses another one is above it.
// Pure computation (no DOM) so that it can be tested with `node --test`.

export const BOX = { width: 208, height: 62, gapX: 26, gapY: 58, railGap: 84, margin: 40 };

// nodes: [{id, rail?: "top" | "bottom"}], links: [{from, to}] (ids)
// -> {boxes: Map(id -> {x, y, w, h, row}), width, height, rows, looseFrom}
export function layout(nodes, links, options = {}) {
  const box = { ...BOX, ...options };
  const ids = nodes.map((node) => node.id);
  const order = new Map(ids.map((id, index) => [id, index]));
  const rail = new Map(nodes.map((node) => [node.id, node.rail || ""]));
  const out = new Map(ids.map((id) => [id, new Set()]));
  const inn = new Map(ids.map((id) => [id, new Set()]));
  for (const link of links) {
    if (link.from === link.to || !out.has(link.from) || !out.has(link.to)) continue;
    out.get(link.from).add(link.to);
    inn.get(link.to).add(link.from);
  }

  const inner = ids.filter((id) => !rail.get(id));
  // a box linked only with the surroundings still belongs between the two rails
  const linked = inner.filter((id) => out.get(id).size || inn.get(id).size);
  const loose = inner.filter((id) => !linked.includes(id));

  // 1) direction of links without cycles: a link that closes a cycle is turned around for the layout
  const down = new Map(linked.map((id) => [id, new Set()]));
  const up = new Map(linked.map((id) => [id, new Set()]));
  const state = new Map();
  const starts = linked.slice().sort((a, b) => innerSize(inn.get(a), rail) - innerSize(inn.get(b), rail)
    || order.get(a) - order.get(b));
  for (const start of starts) {
    if (state.has(start)) continue;
    const stack = [[start, [...out.get(start)].filter((id) => !rail.get(id))]];
    state.set(start, 1);
    while (stack.length) {
      const [at, rest] = stack[stack.length - 1];
      if (!rest.length) {
        state.set(at, 2);
        stack.pop();
        continue;
      }
      const next = rest.pop();
      if (state.get(next) === 1) {
        down.get(next).add(at);
        up.get(at).add(next);
      } else {
        down.get(at).add(next);
        up.get(next).add(at);
        if (!state.has(next)) {
          state.set(next, 1);
          stack.push([next, [...out.get(next)].filter((id) => !rail.get(id))]);
        }
      }
    }
  }

  // 2) rows: the longest path from the top; a box that only uses others moves down next to them
  const layer = new Map();
  const waiting = new Map(linked.map((id) => [id, up.get(id).size]));
  const queue = linked.filter((id) => waiting.get(id) === 0);
  const sorted = [];
  while (queue.length) {
    const at = queue.shift();
    sorted.push(at);
    let level = 0;
    for (const above of up.get(at)) level = Math.max(level, layer.get(above) + 1);
    layer.set(at, level);
    for (const below of down.get(at)) {
      waiting.set(below, waiting.get(below) - 1);
      if (waiting.get(below) === 0) queue.push(below);
    }
  }
  for (const id of linked) if (!layer.has(id)) layer.set(id, 0);
  for (const id of sorted.slice().reverse()) {
    if (up.get(id).size === 0 && down.get(id).size > 0) {
      let nearest = Infinity;
      for (const below of down.get(id)) nearest = Math.min(nearest, layer.get(below));
      layer.set(id, nearest - 1);
    }
  }

  // 3) wide rows are split so that the map keeps a readable shape
  const byLayer = new Map();
  for (const id of linked) {
    const level = layer.get(id);
    if (!byLayer.has(level)) byLayer.set(level, []);
    byLayer.get(level).push(id);
  }
  const limit = options.perRow || Math.max(4, Math.min(9, Math.ceil(Math.sqrt(Math.max(1, inner.length)) * 1.35)));
  let rows = [];
  for (const level of [...byLayer.keys()].sort((a, b) => a - b)) {
    const row = byLayer.get(level).sort((a, b) => order.get(a) - order.get(b));
    const parts = Math.ceil(row.length / limit);
    const size = Math.ceil(row.length / parts);
    for (let part = 0; part < parts; part += 1) rows.push(row.slice(part * size, (part + 1) * size));
  }
  const top = ids.filter((id) => rail.get(id) === "top");
  const bottom = ids.filter((id) => rail.get(id) === "bottom");

  // 4) order in rows: boxes move towards the boxes they are linked with
  const rowOf = new Map();
  const place = () => rows.forEach((row, index) => row.forEach((id) => rowOf.set(id, index)));
  place();
  const x = new Map();
  const spread = (row) => {
    const width = row.length * box.width + (row.length - 1) * box.gapX;
    row.forEach((id, index) => x.set(id, -width / 2 + index * (box.width + box.gapX) + box.width / 2));
  };
  rows.forEach(spread);
  const neighbours = (id, wantAbove) => {
    const found = [];
    for (const other of [...out.get(id), ...inn.get(id)]) {
      if (!rowOf.has(other)) continue;
      if (wantAbove === null || (wantAbove ? rowOf.get(other) < rowOf.get(id) : rowOf.get(other) > rowOf.get(id))) {
        found.push(other);
      }
    }
    return found;
  };
  const mean = (list) => list.reduce((sum, id) => sum + x.get(id), 0) / list.length;
  for (let round = 0; round < 6; round += 1) {
    const downward = round % 2 === 0;
    const sequence = downward ? rows : rows.slice().reverse();
    for (const row of sequence) {
      const wish = new Map();
      for (const id of row) {
        const near = neighbours(id, downward);
        wish.set(id, near.length ? mean(near) : x.get(id));
      }
      row.sort((a, b) => wish.get(a) - wish.get(b) || order.get(a) - order.get(b));
      spread(row);
    }
  }

  // 5) final positions: each box as close to its neighbours as the row allows
  const settle = (row, wantAbove) => {
    const wish = row.map((id) => {
      const near = neighbours(id, wantAbove);
      return near.length ? mean(near) : x.get(id);
    });
    const placed = separate(wish, box.width + box.gapX);
    row.forEach((id, index) => x.set(id, placed[index]));
  };
  for (let round = 0; round < 2; round += 1) {
    rows.forEach((row) => settle(row, true));
    rows.slice().reverse().forEach((row) => settle(row, false));
  }
  rows.forEach((row) => settle(row, null));

  // rails with the surroundings: above (what uses this level) and below (what this level uses);
  // a long rail is split into several rows
  const widestRow = Math.max(...rows.map((row) => row.length), 0);
  const railLimit = options.railPerRow || Math.max(4, widestRow);
  const railRows = (members) => {
    members.forEach((id) => rowOf.set(id, -1));
    const wish = new Map(members.map((id) => {
      const near = [...out.get(id), ...inn.get(id)].filter((other) => x.has(other));
      return [id, near.length ? near.reduce((sum, other) => sum + x.get(other), 0) / near.length : 0];
    }));
    const sortedRail = members.slice().sort((a, b) => wish.get(a) - wish.get(b) || order.get(a) - order.get(b));
    const parts = Math.ceil(sortedRail.length / railLimit);
    const size = Math.ceil(sortedRail.length / parts);
    const result = [];
    for (let part = 0; part < parts; part += 1) {
      // the parts take every n-th box, so that each row spans the whole width of the level
      const row = sortedRail.filter((id, index) => index % parts === part).slice(0, size);
      const placed = separate(row.map((id) => wish.get(id)), box.width + box.gapX);
      row.forEach((id, index) => x.set(id, placed[index]));
      result.push(row);
    }
    return result;
  };

  const boxes = new Map();
  let y = box.margin;
  let rowIndex = 0;
  const emit = (row, gapAfter) => {
    row.forEach((id) => boxes.set(id, { x: x.get(id) - box.width / 2, y, w: box.width, h: box.height, row: rowIndex }));
    y += box.height + gapAfter;
    rowIndex += 1;
  };
  if (top.length) {
    const parts = railRows(top);
    parts.forEach((row, index) => emit(row, index === parts.length - 1 ? box.railGap : 22));
  }
  rows.forEach((row, index) => emit(row, index === rows.length - 1 ? 0 : box.gapY));
  if (!rows.length && (top.length || bottom.length)) y -= box.railGap - box.gapY;
  if (bottom.length) {
    y += box.railGap;
    const parts = railRows(bottom);
    parts.forEach((row, index) => emit(row, index === parts.length - 1 ? 0 : 22));
  }
  // boxes without links come last, so that no arrow has to cross them
  let looseFrom = null;
  if (loose.length) {
    if (rows.length || top.length || bottom.length) {
      y += box.gapY + 14;
      looseFrom = y - 30;
    }
    const perRow = Math.max(widestRow, Math.min(8, Math.ceil(Math.sqrt(loose.length * 2.2))));
    for (let start = 0; start < loose.length; start += perRow) {
      const row = loose.slice(start, start + perRow);
      const width = perRow * box.width + (perRow - 1) * box.gapX;
      row.forEach((id, index) => x.set(id, -width / 2 + index * (box.width + box.gapX) + box.width / 2));
      emit(row, start + perRow >= loose.length ? 0 : 22);
    }
  }

  // shift so that the leftmost box starts at the margin
  let minX = Infinity;
  let maxX = -Infinity;
  for (const item of boxes.values()) {
    minX = Math.min(minX, item.x);
    maxX = Math.max(maxX, item.x + item.w);
  }
  if (!boxes.size) {
    minX = 0;
    maxX = 0;
  }
  for (const item of boxes.values()) item.x += box.margin - minX;
  return {
    boxes,
    width: maxX - minX + 2 * box.margin,
    height: y + box.margin,
    looseFrom,
    rows: rowIndex,
  };
}

function innerSize(set, rail) {
  let count = 0;
  for (const id of set) if (!rail.get(id)) count += 1;
  return count;
}

// Positions as close as possible to `wish` (least squares) that keep the order and the distance `gap`.
export function separate(wish, gap) {
  const blocks = [];
  wish.forEach((value, index) => {
    blocks.push({ sum: value - index * gap, count: 1 });
    while (blocks.length > 1) {
      const last = blocks[blocks.length - 1];
      const before = blocks[blocks.length - 2];
      if (before.sum / before.count <= last.sum / last.count) break;
      before.sum += last.sum;
      before.count += last.count;
      blocks.pop();
    }
  });
  const result = [];
  let index = 0;
  for (const block of blocks) {
    const value = block.sum / block.count;
    for (let step = 0; step < block.count; step += 1) {
      result.push(value + index * gap);
      index += 1;
    }
  }
  return result;
}

// Curve of a link between two boxes; the arrow points at `to`.
// `others` are all boxes of the map: the curve passes the rows in between through free gaps.
export function linkPath(from, to, others = []) {
  const fromX = from.x + from.w / 2;
  const toX = to.x + to.w / 2;
  const downward = to.y >= from.y + from.h;
  const upward = to.y + to.h <= from.y;
  if (!downward && !upward) {
    // same row: an arc above the boxes
    const startX = fromX < toX ? from.x + from.w : from.x;
    const endX = fromX < toX ? to.x - 3 : to.x + to.w + 3;
    const midY = from.y + from.h / 2;
    const lift = Math.min(60, 18 + Math.abs(endX - startX) * 0.2);
    return `M${startX},${midY} C${round(startX + (endX - startX) * 0.25)},${round(midY - lift)} `
      + `${round(startX + (endX - startX) * 0.75)},${round(midY - lift)} ${endX},${midY}`;
  }
  // a link back up runs a little to the right, next to a possible link down between the same boxes
  const side = upward ? from.w * 0.18 : 0;
  const shift = clamp((toX - fromX) * 0.12, -from.w * 0.32, from.w * 0.32);
  const start = { x: fromX + shift + side, y: downward ? from.y + from.h : from.y };
  const end = { x: toX - shift + side, y: downward ? to.y - 3 : to.y + to.h + 3 };
  const points = [start, ...detour(start, end, others), end];
  let d = `M${round(start.x)},${round(start.y)}`;
  for (let index = 1; index < points.length; index += 1) {
    const a = points[index - 1];
    const b = points[index];
    if (a.x === b.x) {
      d += ` L${round(b.x)},${round(b.y)}`;
    } else {
      const bend = (b.y - a.y) * 0.5;
      d += ` C${round(a.x)},${round(a.y + bend)} ${round(b.x)},${round(b.y - bend)} ${round(b.x)},${round(b.y)}`;
    }
  }
  return d;
}

// Keys of links that only shorten a path leading through other boxes (A uses C, and also A uses B
// which uses C). A dense map can hide them and stay truthful about what depends on what.
// links: [{key, from, to}], boxes: Map(id -> {y}) from `layout`.
export function shortcuts(links, boxes) {
  const below = new Map();
  const downward = [];
  for (const link of links) {
    const from = boxes.get(link.from);
    const to = boxes.get(link.to);
    if (!from || !to || from.y >= to.y) continue;
    downward.push(link);
    if (!below.has(link.from)) below.set(link.from, new Set());
    below.get(link.from).add(link.to);
  }
  const found = new Set();
  for (const link of downward) {
    const seen = new Set();
    const stack = [...below.get(link.from)].filter((id) => id !== link.to);
    while (stack.length) {
      const at = stack.pop();
      if (at === link.to) {
        found.add(link.key);
        break;
      }
      if (seen.has(at) || boxes.get(at).y >= boxes.get(link.to).y) continue;
      seen.add(at);
      for (const next of below.get(at) || []) stack.push(next);
    }
  }
  return found;
}

// Points through which a link passes the rows between its two ends without crossing a box.
function detour(start, end, others) {
  const low = Math.min(start.y, end.y);
  const high = Math.max(start.y, end.y);
  const bands = new Map();
  for (const item of others) {
    if (item.y <= low || item.y + item.h >= high) continue;
    if (!bands.has(item.y)) bands.set(item.y, []);
    bands.get(item.y).push(item);
  }
  const direction = end.y > start.y ? 1 : -1;
  const pad = 10;
  const points = [];
  let last = start;
  for (const top of [...bands.keys()].sort((a, b) => (a - b) * direction)) {
    const band = bands.get(top);
    const bottom = top + band[0].h;
    const middle = (top + bottom) / 2;
    let x = last.x + (end.x - last.x) * ((middle - last.y) / (end.y - last.y));
    const blocking = band.find((item) => x > item.x - pad && x < item.x + item.w + pad);
    if (blocking) {
      const left = blocking.x - 13;
      const right = blocking.x + blocking.w + 13;
      x = Math.abs(x - left) <= Math.abs(x - right) ? left : right;
    }
    const entry = { x, y: direction > 0 ? top - 8 : bottom + 8 };
    const exit = { x, y: direction > 0 ? bottom + 8 : top - 8 };
    points.push(entry, exit);
    last = exit;
  }
  return points;
}

function clamp(value, low, high) {
  return Math.max(low, Math.min(high, value));
}

function round(value) {
  return Math.round(value * 10) / 10;
}
