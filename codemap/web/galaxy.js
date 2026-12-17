// The map on a canvas, read from the left: the parts the chosen one lies in, the chosen part, and on the
// right what it breaks down into and what it is linked with. Choosing a part flies to it. Every point
// of light is a real part of the code; links are straight beams with a moving signal.

import { distanceToSegment, place, scene, segment } from "./galaxylayout.js";
import { KIND } from "./graph.js";

const COLOR = {
  project: "#9cc2ff", folder: "#6aa8ff", file: "#42dcd4", section: "#a9b6d6",
  class: "#b99bff", function: "#ffb454", value: "#5fe39a", code: "#ff8fb8",
};
const SKY = "#03050d";
const PACE = 150;           // milliseconds in which a flying body covers most of its way
const CAPTION = { parts: "Části", usedBy: "Je používáno z", uses: "Používá" };
const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';

function rgba(hex, alpha) {
  const value = parseInt(hex.slice(1), 16);
  return `rgba(${value >> 16}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
}

function mix(hex, other, share) {
  const a = parseInt(hex.slice(1), 16);
  const b = parseInt(other.slice(1), 16);
  const part = (shift) => Math.round(((a >> shift) & 255) * (1 - share) + ((b >> shift) & 255) * share);
  return `rgb(${part(16)}, ${part(8)}, ${part(0)})`;
}

export class GalaxyView {
  // callbacks: onOpen(id), onLink(link), sub(node) -> text
  constructor(host, callbacks) {
    this.host = host;
    this.callbacks = callbacks;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "galaxy";
    this.canvas.setAttribute("aria-label", "Mapa projektu");
    host.prepend(this.canvas);
    this.ctx = this.canvas.getContext("2d");
    this.cam = { x: 0, y: 0, k: 1 };
    this.home = true;            // the camera returns to the whole view
    this.width = 0;
    this.height = 0;
    this.graph = null;
    this.focus = null;
    this.view = null;
    this.items = new Map();      // key -> body on the map, flying towards its place
    this.captions = [];
    this.links = [];
    this.selected = null;
    this.selectedLink = null;
    this.hovered = null;
    this.hoveredLink = null;
    this.hits = [];
    this.flight = false;
    this.last = 0;
    this.sprites = new Map();
    this.bind();
    new ResizeObserver(() => this.resize()).observe(host);
    const loop = (time) => {
      if (this.graph && this.focus && this.canvas.offsetParent !== null) this.frame(time);
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }

  // --- data

  setGraph(graph) {
    this.graph = graph;
    this.root = graph.node("/");
    place(this.root);
    this.focus = null;
    this.items.clear();
  }

  // usedBy, uses: [{node, key, from, to, count, guess, ...}] – parts outside the chosen one, most linked first.
  // links: the same records between two parts of the chosen one (shown for the part under the pointer).
  show(focus, { usedBy = [], uses = [], links = [], select = null } = {}) {
    this.focus = focus;
    this.view = { focus, trail: this.graph.trail(focus).slice(0, -1).reverse(), parts: focus.children, usedBy, uses };
    this.partLinks = links;
    this.selected = select;
    this.selectedLink = null;
    this.hovered = null;
    this.hoveredLink = null;
    this.home = true;
    this.arrange();
  }

  // Gives every body its place in the view; bodies fly there from where they are now.
  arrange() {
    if (!this.view || !this.width) return;
    const { view } = this;
    const result = scene({ ...view, usedBy: view.usedBy.map((item) => item.node), uses: view.uses.map((item) => item.node) },
      this.width, this.height);
    this.captions = result.captions;
    const origin = this.items.get(view.focus.id);
    const seen = new Set();
    const sizes = result.items.filter((item) => item.role === "part").map((item) => item.r);
    const biggest = Math.max(1, ...sizes);
    for (const target of result.items) {
      seen.add(target.key);
      let item = this.items.get(target.key);
      if (!item) {
        const from = origin && target.role !== "trail" ? origin : target;
        item = { key: target.key, x: from.x, y: from.y, r: Math.min(from.r, target.r), alpha: 0 };
        this.items.set(target.key, item);
      }
      Object.assign(item, { node: target.node, role: target.role, depth: target.depth || 0, label: !!target.label,
        tx: target.x, ty: target.y, tr: target.r, gone: false,
        shine: target.role === "part" ? 0.55 + 0.45 * (target.r / biggest) : 1 });      // a bigger whole is closer: brighter
    }
    for (const item of this.items.values()) if (!seen.has(item.key)) item.gone = true;
    const record = (link, a, b) => ({ ...link, a, b, line: null });
    this.links = [
      ...view.usedBy.map((link) => record(link, `usedBy:${link.node.id}`, view.focus.id)),
      ...view.uses.map((link) => record(link, view.focus.id, `uses:${link.node.id}`)),
    ].filter((link) => seen.has(link.a) && seen.has(link.b)).map((link) => ({ ...link, steady: true }))
      .concat(this.partLinks.map((link) => record(link, link.from, link.to)).filter((link) => seen.has(link.a) && seen.has(link.b)));
  }

  has(id) {
    const item = this.items.get(id);
    return !!item && !item.gone;
  }

  // Screen position of a part (for tests): the part of the chosen one first, then a linked one.
  spot(id) {
    const item = [id, `usedBy:${id}`, `uses:${id}`].map((key) => this.items.get(key)).find((found) => found && !found.gone);
    if (!item) return null;
    return { x: this.sx(item.role === "trail" ? item.tx + item.tr - 14 : item.tx), y: this.sy(item.ty) };
  }

  // --- camera

  resize() {
    const width = this.host.clientWidth;
    const height = this.host.clientHeight;
    if (!width || !height) return;
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    const first = !this.width;
    this.width = width;
    this.height = height;
    this.ratio = ratio;
    this.canvas.width = Math.round(width * ratio);
    this.canvas.height = Math.round(height * ratio);
    if (this.home) this.cam = { x: width / 2, y: height / 2, k: 1 };
    this.arrange();
    if (first) this.settle();
  }

  // Puts everything to its place at once (the first view, no flight).
  settle() {
    for (const item of this.items.values()) Object.assign(item, { x: item.tx, y: item.ty, r: item.tr });
  }

  fit() {
    this.home = true;
  }

  zoomAt(sx, sy, factor) {
    const k = Math.max(0.3, Math.min(12, this.cam.k * factor));
    const wx = this.cam.x + (sx - this.width / 2) / this.cam.k;
    const wy = this.cam.y + (sy - this.height / 2) / this.cam.k;
    this.cam = { k, x: wx - (sx - this.width / 2) / k, y: wy - (sy - this.height / 2) / k };
    this.home = false;
  }

  zoomBy(factor) {
    this.zoomAt(this.width / 2, this.height / 2, factor);
  }

  sx(x) { return (x - this.cam.x) * this.cam.k + this.width / 2; }

  sy(y) { return (y - this.cam.y) * this.cam.k + this.height / 2; }

  // --- pointer

  mark(id) {
    this.selected = id;
    this.selectedLink = null;
  }

  bodyAt(x, y) {
    let best = null;
    for (const hit of this.hits) {
      if (Math.hypot(x - hit.x, y - hit.y) <= hit.r && (!best || hit.r < best.r)) best = hit;
    }
    return best ? best.item : null;
  }

  linkAt(x, y) {
    let best = null;
    let nearest = 7;
    for (const link of this.links) {
      if (!link.line) continue;
      const distance = distanceToSegment(x, y, link.line);
      if (distance < nearest) {
        nearest = distance;
        best = link;
      }
    }
    return best;
  }

  bind() {
    const canvas = this.canvas;
    const point = (event) => {
      const rect = canvas.getBoundingClientRect();
      return [event.clientX - rect.left, event.clientY - rect.top];
    };
    let drag = null;
    canvas.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      drag = { x: event.clientX, y: event.clientY, cam: { ...this.cam }, moved: false };
      canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", (event) => {
      const [x, y] = point(event);
      if (drag) {
        const dx = event.clientX - drag.x;
        const dy = event.clientY - drag.y;
        if (!drag.moved && Math.hypot(dx, dy) < 4) return;
        drag.moved = true;
        this.home = false;
        this.cam = { k: drag.cam.k, x: drag.cam.x - dx / drag.cam.k, y: drag.cam.y - dy / drag.cam.k };
        canvas.style.cursor = "grabbing";
        return;
      }
      const item = this.bodyAt(x, y);
      const node = item && item.node;
      this.hovered = item ? item.key : null;
      this.hoveredLink = item ? null : this.linkAt(x, y);
      const target = item && item.role !== "focus";
      canvas.style.cursor = target || this.hoveredLink ? "pointer" : "grab";
      canvas.title = node ? `${KIND[node.kind].one}: ${node.name}${node.desc ? `\n${node.desc}` : ""}`
        : this.hoveredLink ? this.hoveredLink.title || "" : "";
    });
    const end = (event) => {
      if (!drag) return;
      const wasClick = !drag.moved && event.type === "pointerup";
      drag = null;
      canvas.style.cursor = "grab";
      if (!wasClick) return;
      const [x, y] = point(event);
      const item = this.bodyAt(x, y);
      if (item) {
        if (item.role !== "focus") this.callbacks.onOpen(item.node.id);
        return;
      }
      const link = this.linkAt(x, y);
      if (link) {
        this.selectedLink = link.key;
        this.callbacks.onLink(link);
      }
    };
    canvas.addEventListener("pointerup", end);
    canvas.addEventListener("pointercancel", end);
    canvas.addEventListener("pointerleave", () => {
      this.hovered = null;
      this.hoveredLink = null;
    });
    canvas.addEventListener("wheel", (event) => {
      event.preventDefault();
      const [x, y] = point(event);
      this.zoomAt(x, y, Math.exp(-event.deltaY * (event.ctrlKey ? 0.01 : 0.0018)));
    }, { passive: false });
  }

  // --- sky

  sprite(color) {
    let image = this.sprites.get(color);
    if (!image) {
      image = document.createElement("canvas");
      image.width = 96;
      image.height = 96;
      const ctx = image.getContext("2d");
      const glow = ctx.createRadialGradient(48, 48, 0, 48, 48, 48);
      glow.addColorStop(0, rgba(color, 1));
      glow.addColorStop(0.18, rgba(color, 0.62));
      glow.addColorStop(0.5, rgba(color, 0.16));
      glow.addColorStop(1, rgba(color, 0));
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, 96, 96);
      this.sprites.set(color, image);
    }
    return image;
  }

  glow(color, x, y, radius, alpha) {
    if (alpha <= 0.01 || radius < 0.4) return;
    this.ctx.globalAlpha = Math.min(1, alpha);
    this.ctx.drawImage(this.sprite(color), x - radius, y - radius, radius * 2, radius * 2);
  }

  // The sky is empty: every point of light on the map is a real part of the code.
  drawSky() {
    const { ctx } = this;
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
    ctx.fillStyle = SKY;
    ctx.fillRect(0, 0, this.width, this.height);
  }

  // --- frame

  frame(time) {
    if (!this.width) this.resize();
    if (!this.width) return;
    const share = 1 - Math.exp(-Math.min(80, time - this.last || 16) / PACE);
    this.last = time;
    if (this.home) {
      const cam = this.cam;
      cam.x += (this.width / 2 - cam.x) * share;
      cam.y += (this.height / 2 - cam.y) * share;
      cam.k = Math.exp(Math.log(cam.k) * (1 - share));
    }
    let moving = false;
    for (const item of this.items.values()) {
      if (item.gone) {
        item.alpha -= item.alpha * share * 2.2;
        if (item.alpha < 0.03) this.items.delete(item.key);
        continue;
      }
      item.x += (item.tx - item.x) * share;
      item.y += (item.ty - item.y) * share;
      item.r += (item.tr - item.r) * share;
      item.alpha += (1 - item.alpha) * share;
      if (Math.abs(item.tx - item.x) + Math.abs(item.ty - item.y) + Math.abs(item.tr - item.r) > 0.6) moving = true;
    }
    this.flight = moving;
    const ctx = this.ctx;
    ctx.setTransform(this.ratio, 0, 0, this.ratio, 0, 0);
    this.drawSky();
    this.labels = [];
    this.hits = [];
    this.near = new Set();
    if (this.hovered) this.near.add(this.hovered);
    for (const link of this.links) {
      link.on = link.key === this.selectedLink || link === this.hoveredLink
        || (!!this.hovered && (link.a === this.hovered || link.b === this.hovered));
      if (link.on) {
        this.near.add(link.a);
        this.near.add(link.b);
      }
    }
    const order = [...this.items.values()].sort((a, b) => b.r - a.r);
    for (const item of order) if (item.role === "trail" || (item.gone && item.r > this.width)) this.drawBehind(item);
    this.drawLinks(time);
    for (const item of order) if (!(item.role === "trail" || (item.gone && item.r > this.width))) this.drawBody(item, time);
    this.drawCaptions();
    this.drawLabels();
    ctx.globalAlpha = 1;
  }

  // A part the chosen one lies in: a big disc cut by the left edge, the way back.
  drawBehind(item) {
    const { ctx } = this;
    const color = COLOR[item.node.kind];
    const x = this.sx(item.x);
    const y = this.sy(item.y);
    const r = item.r * this.cam.k;
    const lit = this.hovered === item.key;
    ctx.globalCompositeOperation = "source-over";
    ctx.globalAlpha = item.alpha;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = mixHex(color);
    ctx.fill();
    ctx.strokeStyle = rgba(color, lit ? 1 : item.depth ? 0.3 : 0.6);
    ctx.lineWidth = lit ? 2 : 1.2;
    ctx.stroke();
    if (item.gone) return;
    this.hits.push({ item, x, y, r });
    if (!item.depth) {
      const text = `‹ ${item.node.name}`;
      this.labels.push({ text, x: Math.max(x + r - 8, 12 + text.length * 7.4), y: y - 8, width: 200, strong: true, alpha: item.alpha,
        color, title: true, align: "right", priority: 2e6 });
    }
  }

  ring(x, y, radius, color, time, chosen) {
    const ctx = this.ctx;
    ctx.save();
    ctx.globalAlpha = 1;
    ctx.strokeStyle = chosen ? "#ffffff" : rgba(color, 0.9);
    ctx.lineWidth = chosen ? 1.8 : 1.2;
    if (chosen) {
      ctx.setLineDash([7, 6]);
      ctx.lineDashOffset = -time / 60;
    }
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }

  drawBody(item, time) {
    const { ctx } = this;
    const { node } = item;
    const color = COLOR[node.kind];
    const x = this.sx(item.x);
    const y = this.sy(item.y);
    const radius = item.r * this.cam.k;
    const focus = item.role === "focus";
    const lit = this.near.has(item.key);
    const chosen = this.selected === node.id && item.role === "part";
    let alpha = item.alpha * (lit || focus ? 1 : item.shine);
    if (this.hovered && !lit && !focus) alpha *= 0.45;
    ctx.globalCompositeOperation = "lighter";
    this.glow(color, x, y, Math.max(2.2, radius * (node.children.length ? 1.35 : 2.1)), alpha * (radius < 3 ? 0.9 : 0.5));
    ctx.globalCompositeOperation = "source-over";
    if (node.children.length) {
      // a whole: every part of code inside it as a point of light
      ctx.globalAlpha = alpha;
      ctx.strokeStyle = rgba(color, focus ? 0.75 : 0.45);
      ctx.lineWidth = focus ? 1.5 : 1;
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fillStyle = mixHex(color);
      ctx.fill();
      ctx.stroke();
      this.points(node, x, y, (radius / node.gr) * 0.94, alpha);
    } else {
      const core = node.kind === "value" ? radius * 0.78 : radius;
      const shade = ctx.createRadialGradient(x - core * 0.38, y - core * 0.4, core * 0.08, x, y, core);
      shade.addColorStop(0, mix(color, "#ffffff", 0.75));
      shade.addColorStop(0.45, color);
      shade.addColorStop(1, mix(color, SKY, 0.78));
      ctx.globalAlpha = alpha;
      ctx.fillStyle = shade;
      ctx.beginPath();
      ctx.arc(x, y, core, 0, Math.PI * 2);
      ctx.fill();
      if ((node.kind === "class" || node.kind === "code") && core > 5) {
        ctx.strokeStyle = rgba(color, 0.75);
        ctx.lineWidth = Math.max(1, core * 0.09);
        ctx.beginPath();
        ctx.ellipse(x, y, core * 1.55, core * 0.42, -0.4, 0, Math.PI * 2);
        ctx.stroke();
      }
    }
    if (item.gone) return;
    const reach = Math.max(radius, 8);
    this.hits.push({ item, x, y, r: reach });
    if (focus) {
      this.labels.push({ text: node.kind === "project" ? this.graph.name : node.name, sub: this.callbacks.sub(node), x, y: y - radius - 44,
        width: Math.max(180, radius * 2.6), strong: true, big: true, alpha: item.alpha, color, title: true, priority: 3e6 });
      return;
    }
    if (chosen || this.hovered === item.key) this.ring(x, y, reach + 4, color, time, chosen);
    if (item.label || lit || chosen || radius > 16) {
      const strong = item.label || lit || chosen;
      this.labels.push({ text: node.name, x, y: y + reach + 4, width: lit ? 420 : Math.max(110, radius * 2.2), strong,
        alpha: Math.max(alpha, 0.6), color, mono: !KIND[node.kind].container, priority: (lit ? 1e6 : 0) + radius });
    }
  }

  // Everything inside a closed system: each piece of code is one point, inner systems are faint circles.
  points(node, x, y, scale, alpha) {
    const { ctx } = this;
    for (const kid of node.children) {
      const px = x + (kid.gx - node.gx) * scale;
      const py = y + (kid.gy - node.gy) * scale;
      const size = kid.gr * scale;
      if (kid.children.length) {
        if (size > 5) {
          ctx.globalAlpha = alpha * 0.35;
          ctx.strokeStyle = COLOR[kid.kind];
          ctx.lineWidth = 0.8;
          ctx.beginPath();
          ctx.arc(px, py, size, 0, Math.PI * 2);
          ctx.stroke();
        }
        this.points(kid, px, py, scale, alpha);
      } else {
        ctx.globalAlpha = alpha * 0.95;
        ctx.fillStyle = COLOR[kid.kind];
        ctx.beginPath();
        ctx.arc(px, py, Math.max(0.7, size * 0.55), 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  drawLinks(time) {
    const { ctx } = this;
    const edge = (item) => (item.node.kind === "value" && !item.node.children.length ? 0.78 : 1) * item.r * this.cam.k;
    for (const pass of [false, true]) {
      for (const link of this.links) {
        if (link.on !== pass) continue;
        link.line = null;
        if (!link.steady && !link.on) continue;       // links between parts show for the part under the pointer
        const a = this.items.get(link.a);
        const b = this.items.get(link.b);
        if (!a || !b) continue;
        const line = segment(this.sx(a.x), this.sy(a.y), edge(a) + 4, this.sx(b.x), this.sy(b.y), edge(b) + 6);
        link.line = line;
        if (!line) continue;
        const weight = 1 + Math.min(2.4, Math.log2(link.count || 1) * 0.5);
        const alpha = Math.min(a.alpha, b.alpha) * (link.on ? 1 : this.hovered ? 0.2 : 0.5);
        const color = link.on ? "#cfe6ff" : "#7f9be0";
        ctx.globalCompositeOperation = "source-over";
        ctx.globalAlpha = alpha;
        ctx.strokeStyle = color;
        ctx.fillStyle = color;
        ctx.lineWidth = link.on ? weight + 0.5 : weight;
        ctx.setLineDash(link.guess ? [5, 6] : []);
        const head = 6 + weight * 1.6;
        ctx.beginPath();
        ctx.moveTo(line.x1, line.y1);
        ctx.lineTo(line.x2 - line.ux * head * 0.8, line.y2 - line.uy * head * 0.8);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.moveTo(line.x2, line.y2);
        ctx.lineTo(line.x2 - line.ux * head - line.uy * head * 0.45, line.y2 - line.uy * head + line.ux * head * 0.45);
        ctx.lineTo(line.x2 - line.ux * head + line.uy * head * 0.45, line.y2 - line.uy * head - line.ux * head * 0.45);
        ctx.closePath();
        ctx.fill();
        if (!link.on) continue;
        // the signal runs from the part that uses to the part that is used
        const count = Math.max(1, Math.min(4, Math.round(line.length / 130)));
        ctx.globalCompositeOperation = "lighter";
        for (let index = 0; index < count; index += 1) {
          const t = (time / 1500 + index / count) % 1;
          this.glow("#ffffff", line.x1 + (line.x2 - line.x1) * t, line.y1 + (line.y2 - line.y1) * t, 7 + weight, 1);
        }
      }
    }
    ctx.globalCompositeOperation = "source-over";
  }

  // Headings of the three groups on the right.
  drawCaptions() {
    const { ctx } = this;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.font = `600 11.5px ${FONT}`;
    ctx.globalAlpha = 1;
    for (const caption of this.captions) {
      const rest = caption.shown < caption.total ? ` · zobrazeno ${caption.shown} nejčastějších` : "";
      const text = `${CAPTION[caption.role].toUpperCase()} (${caption.total})${rest}`;
      ctx.fillStyle = "#8b9ac4";
      ctx.fillText(text, this.sx(caption.x), this.sy(caption.y));
    }
  }

  drawLabels() {
    const { ctx } = this;
    const taken = [];
    ctx.textBaseline = "top";
    ctx.lineJoin = "round";
    this.labels.sort((a, b) => b.priority - a.priority);
    for (const label of this.labels) {
      const size = label.big ? 17 : label.strong ? 13 : 11.5;
      const right = label.align === "right";
      ctx.textAlign = right ? "right" : "center";
      const family = label.mono ? 'ui-monospace, "Cascadia Mono", Consolas, monospace' : FONT;
      ctx.font = `${label.strong ? 600 : 500} ${label.mono ? size - 0.5 : size}px ${family}`;
      let text = label.text;
      const room = Math.max(4, Math.floor(label.width / (size * (label.mono ? 0.6 : 0.54))));
      if (text.length > room) text = `${text.slice(0, room - 1)}…`;
      const width = ctx.measureText(text).width;
      const box = { x1: label.x - (right ? width : width / 2) - 3, x2: label.x + (right ? 0 : width / 2) + 3, y1: label.y, y2: label.y + size + (label.sub ? 16 : 3) };
      if (taken.some((other) => box.x1 < other.x2 && other.x1 < box.x2 && box.y1 < other.y2 && other.y1 < box.y2)) {
        if (!label.strong) continue;
      }
      taken.push(box);
      ctx.globalAlpha = label.alpha;
      ctx.strokeStyle = "rgba(3, 5, 13, 0.9)";
      ctx.lineWidth = 3.5;
      ctx.strokeText(text, label.x, label.y);
      ctx.fillStyle = label.title ? mix(label.color, "#ffffff", 0.45) : "#f1f4fc";
      ctx.fillText(text, label.x, label.y);
      if (label.sub) {
        ctx.font = `400 11px ${FONT}`;
        let sub = label.sub;
        const subRoom = Math.max(6, Math.floor(label.width / 5.6));
        if (sub.length > subRoom) sub = `${sub.slice(0, subRoom - 1)}…`;
        ctx.strokeText(sub, label.x, label.y + size + 3);
        ctx.fillStyle = "#9aa8cc";
        ctx.fillText(sub, label.x, label.y + size + 3);
      }
    }
  }
}

// Dark inside of a closed system in the colour of its kind.
function mixHex(color) {
  const value = parseInt(color.slice(1), 16);
  const part = (shift) => Math.round(((value >> shift) & 255) * 0.16 + 6).toString(16).padStart(2, "0");
  return `#${part(16)}${part(8)}${part(0)}`;
}
