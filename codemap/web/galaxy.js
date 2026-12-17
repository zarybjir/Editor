// The whole project drawn as one galaxy on a canvas. A part that contains others is a system with
// its parts on orbits; the camera flies between levels, links are straight beams with a moving signal.

import { distanceToSegment, place, segment } from "./galaxylayout.js";
import { KIND } from "./graph.js";

const COLOR = {
  project: "#9cc2ff", folder: "#6aa8ff", file: "#42dcd4", section: "#a9b6d6",
  class: "#b99bff", function: "#ffb454", value: "#5fe39a", code: "#ff8fb8",
};
const SKY = "#03050d";
const EXPAND = 190;          // a system bigger than this on screen shows its parts as bodies
const FLIGHT = 750;         // milliseconds of a flight between levels
const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';

function random(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let value = Math.imul(state ^ (state >>> 15), 1 | state);
    value = (value + Math.imul(value ^ (value >>> 7), 61 | value)) ^ value;
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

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

const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - ((-2 * t + 2) ** 3) / 2);

export class GalaxyView {
  // callbacks: onSelect(id | null), onOpen(id), onLink(link), onLevel(id), onJump(id), sub(node) -> text
  constructor(host, callbacks) {
    this.host = host;
    this.callbacks = callbacks;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "galaxy";
    this.canvas.setAttribute("aria-label", "Mapa projektu");
    host.prepend(this.canvas);
    this.ctx = this.canvas.getContext("2d");
    this.cam = { x: 0, y: 0, k: 10 };
    this.width = 0;
    this.height = 0;
    this.graph = null;
    this.focus = null;
    this.trail = new Set();
    this.links = [];
    this.selected = null;
    this.selectedLink = null;
    this.hovered = null;
    this.hits = [];
    this.areas = [];
    this.flight = null;
    this.touched = false;
    this.sprites = new Map();
    this.buildSky();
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
  }

  // links: [{key, from, to, count, guess, outside, ...}] with node ids
  show(container, { links = [], select = null, fly = true } = {}) {
    const first = !this.focus;
    this.focus = container;
    this.trail = new Set(this.graph.trail(container));
    this.links = links.map((link) => ({ ...link, a: this.graph.node(link.from), b: this.graph.node(link.to), line: null }))
      .filter((link) => link.a && link.b);
    this.selected = select;
    this.selectedLink = null;
    this.hovered = null;
    if (fly) {
      this.touched = false;
      this.flyTo(this.fitOf(container), first);
    }
  }

  has(id) {
    const node = this.graph && this.graph.node(id);
    return !!node && node.parentNode === this.focus;
  }

  // --- camera

  resize() {
    const width = this.host.clientWidth;
    const height = this.host.clientHeight;
    if (!width || !height) return;
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    this.width = width;
    this.height = height;
    this.ratio = ratio;
    this.canvas.width = Math.round(width * ratio);
    this.canvas.height = Math.round(height * ratio);
    this.backdrop = null;
    if (this.focus && !this.touched) this.flyTo(this.fitOf(this.focus), true);
  }

  fitOf(node) {
    const size = Math.min(this.width || 800, this.height || 600);
    return { x: node.gx, y: node.gy, k: (size * 0.46) / node.gr };
  }

  flyTo(target, instant = false) {
    if (instant || !this.width) {
      this.cam = { ...target };
      this.flight = null;
      return;
    }
    this.flight = { from: { ...this.cam }, to: target, start: performance.now() };
  }

  fit() {
    if (!this.focus) return;
    this.touched = false;
    this.flyTo(this.fitOf(this.focus));
  }

  zoomAt(sx, sy, factor) {
    const k = Math.max(0.02, Math.min(1e9, this.cam.k * factor));
    const wx = this.cam.x + (sx - this.width / 2) / this.cam.k;
    const wy = this.cam.y + (sy - this.height / 2) / this.cam.k;
    this.cam = { k, x: wx - (sx - this.width / 2) / k, y: wy - (sy - this.height / 2) / k };
    this.flight = null;
    this.touched = true;
    this.checkLevel();
  }

  zoomBy(factor) {
    this.zoomAt(this.width / 2, this.height / 2, factor);
  }

  // Zooming far out leaves the level, zooming deep into a system enters it.
  checkLevel() {
    const size = Math.min(this.width, this.height);
    const focus = this.focus;
    if (focus.gr * this.cam.k < size * 0.17 && focus.parentNode) {
      this.callbacks.onLevel(focus.parentNode.id);
      return;
    }
    for (const kid of focus.children) {
      if (!kid.children.length || kid.gr * this.cam.k < size * 0.44) continue;
      if (Math.hypot(kid.gx - this.cam.x, kid.gy - this.cam.y) < kid.gr) {
        this.callbacks.onLevel(kid.id);
        return;
      }
    }
  }

  // Moves the view to a part of the current level that is off screen or too small.
  reveal(id) {
    const node = this.graph.node(id);
    if (!node) return;
    const x = this.sx(node.gx);
    const y = this.sy(node.gy);
    const size = node.gr * this.cam.k;
    if (x > 40 && y > 40 && x < this.width - 40 && y < this.height - 40 && size > 10) return;
    this.touched = true;
    this.flyTo({ x: node.gx, y: node.gy, k: Math.max(this.cam.k, 26 / node.gr) });
  }

  sx(x) { return (x - this.cam.x) * this.cam.k + this.width / 2; }

  sy(y) { return (y - this.cam.y) * this.cam.k + this.height / 2; }

  // --- selection

  mark(id) {
    this.selected = id;
    this.selectedLink = null;
  }

  pick(id) {
    this.mark(id);
    this.callbacks.onSelect(id);
  }

  pickLink(link) {
    this.selected = null;
    this.selectedLink = link.key;
    this.callbacks.onLink(link);
  }

  bodyAt(x, y) {
    let best = null;
    for (const hit of this.hits) {
      if (Math.hypot(x - hit.x, y - hit.y) <= hit.r && (!best || hit.r < best.r)) best = hit;
    }
    if (best) return best.node;
    for (const area of this.areas) {
      if (Math.hypot(x - area.x, y - area.y) <= area.r && (!best || area.r < best.r)) best = area;
    }
    return best ? best.node : null;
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

  clickBody(node, open) {
    if (node.parentNode !== this.focus) {
      this.callbacks.onJump(node.id);
    } else if (open || this.selected === node.id) {
      this.callbacks.onOpen(node.id);
    } else {
      this.pick(node.id);
    }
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
        this.flight = null;
        this.touched = true;
        this.cam = { k: drag.cam.k, x: drag.cam.x - dx / drag.cam.k, y: drag.cam.y - dy / drag.cam.k };
        canvas.style.cursor = "grabbing";
        return;
      }
      const node = this.bodyAt(x, y);
      this.hovered = node ? node.id : null;
      this.hoveredLink = node ? null : this.linkAt(x, y);
      canvas.style.cursor = node || this.hoveredLink ? "pointer" : "grab";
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
      const node = this.bodyAt(x, y);
      if (node) {
        this.clickBody(node, false);
        return;
      }
      const link = this.linkAt(x, y);
      if (link) this.pickLink(link);
      else this.pick(null);
    };
    canvas.addEventListener("pointerup", end);
    canvas.addEventListener("pointercancel", end);
    canvas.addEventListener("pointerleave", () => {
      this.hovered = null;
      this.hoveredLink = null;
    });
    canvas.addEventListener("dblclick", (event) => {
      const node = this.bodyAt(...point(event));
      if (node && node.parentNode === this.focus) this.callbacks.onOpen(node.id);
    });
    canvas.addEventListener("wheel", (event) => {
      event.preventDefault();
      const [x, y] = point(event);
      this.zoomAt(x, y, Math.exp(-event.deltaY * (event.ctrlKey ? 0.01 : 0.0018)));
    }, { passive: false });
  }

  // --- sky

  buildSky() {
    const next = random(7);
    this.stars = Array.from({ length: 320 }, () => ({
      x: next(), y: next(), size: 0.5 + next() * next() * 1.9, phase: next() * 6.28, layer: Math.floor(next() * 3),
      tint: next() < 0.15 ? "#ffd9b0" : next() < 0.3 ? "#a9c4ff" : "#ffffff",
    }));
    // dust of the galaxy: two spiral arms and a bright core, in polar coordinates of the project's disc
    this.dust = [];
    for (let index = 0; index < 2400; index += 1) {
      const core = index % 6 === 0;
      const distance = core ? Math.abs(next() + next() - 1) * 0.3 : 0.1 + next() ** 0.8 * 0.98;
      const spread = (next() + next() + next() - 1.5) * (core ? 6.28 : 0.42 * (1.15 - distance * 0.5));
      const angle = (index % 2) * Math.PI + distance * 5.2 + spread;
      const pick = next();
      this.dust.push({
        distance, angle, size: 0.6 + next() * next() * 2.2, alpha: 0.25 + next() * 0.6,
        tint: core ? "#ffe9c4" : pick < 0.55 ? "#9db8ff" : pick < 0.8 ? "#d5c2ff" : "#ff9fd0",
      });
    }
  }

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

  drawSky(time) {
    const { ctx, width, height } = this;
    if (!this.backdrop) {
      this.backdrop = document.createElement("canvas");
      this.backdrop.width = width;
      this.backdrop.height = height;
      const back = this.backdrop.getContext("2d");
      back.fillStyle = SKY;
      back.fillRect(0, 0, width, height);
      const cloud = (x, y, radius, color, alpha) => {
        const gradient = back.createRadialGradient(x, y, 0, x, y, radius);
        gradient.addColorStop(0, rgba(color, alpha));
        gradient.addColorStop(1, rgba(color, 0));
        back.fillStyle = gradient;
        back.fillRect(0, 0, width, height);
      };
      const size = Math.max(width, height);
      cloud(width * 0.12, height * 0.1, size * 0.6, "#3a2a8c", 0.32);
      cloud(width * 0.92, height * 0.88, size * 0.55, "#0c5a78", 0.28);
      cloud(width * 0.75, height * 0.15, size * 0.35, "#7a2460", 0.14);
    }
    ctx.globalAlpha = 1;
    ctx.globalCompositeOperation = "source-over";
    ctx.drawImage(this.backdrop, 0, 0);
    const shift = [0.015, 0.04, 0.09];
    for (const star of this.stars) {
      const move = shift[star.layer] * this.cam.k;
      const x = (((star.x * width - this.cam.x * move) % width) + width) % width;
      const y = (((star.y * height - this.cam.y * move) % height) + height) % height;
      ctx.globalAlpha = (0.3 + 0.2 * star.layer) * (0.55 + 0.45 * Math.sin(time / 1300 + star.phase));
      ctx.fillStyle = star.tint;
      ctx.fillRect(x, y, star.size, star.size);
    }
  }

  drawDust(time) {
    const { ctx, root } = this;
    const radius = root.gr * this.cam.k * 1.12;
    const fade = Math.max(0, Math.min(1, 1.7 - radius / (Math.max(this.width, this.height) * 0.8)));
    if (fade <= 0) return;
    const cx = this.sx(root.gx);
    const cy = this.sy(root.gy);
    const turn = time * 0.000018;
    ctx.globalCompositeOperation = "lighter";
    this.glow("#ffe2b8", cx, cy, radius * 0.42, 0.3 * fade);
    this.glow("#7f9dff", cx, cy, radius * 1.15, 0.2 * fade);
    const scale = Math.max(0.6, Math.min(1.8, radius / 420));
    for (const grain of this.dust) {
      const x = cx + Math.cos(grain.angle + turn) * grain.distance * radius;
      const y = cy + Math.sin(grain.angle + turn) * grain.distance * radius * 0.94;
      if (x < 0 || y < 0 || x > this.width || y > this.height) continue;
      ctx.globalAlpha = grain.alpha * fade * 0.7;
      ctx.fillStyle = grain.tint;
      const size = grain.size * scale;
      ctx.fillRect(x - size / 2, y - size / 2, size, size);
    }
    ctx.globalCompositeOperation = "source-over";
  }

  // --- frame

  frame(time) {
    if (!this.width) this.resize();
    if (!this.width) return;
    if (this.flight) {
      const t = Math.min(1, (performance.now() - this.flight.start) / FLIGHT);
      const e = ease(t);
      const { from, to } = this.flight;
      const k = Math.exp(Math.log(from.k) + (Math.log(to.k) - Math.log(from.k)) * e);
      // the point between both views moves evenly on screen, not in the world: no swing at the start
      const share = from.k === to.k ? e : (1 / from.k - 1 / k) / (1 / from.k - 1 / to.k);
      this.cam = { k, x: from.x + (to.x - from.x) * share, y: from.y + (to.y - from.y) * share };
      if (t >= 1) this.flight = null;
    }
    const ctx = this.ctx;
    ctx.setTransform(this.ratio, 0, 0, this.ratio, 0, 0);
    this.drawSky(time);
    this.drawDust(time);
    this.bodies = [];
    this.labels = [];
    this.hits = [];
    this.areas = [];
    this.walk(this.root, false, time);
    this.active = this.hovered || this.selected;
    this.near = new Set();
    if (this.active) this.near.add(this.active);
    for (const link of this.links) {
      link.on = link.key === this.selectedLink || link === this.hoveredLink
        || (!!this.active && (link.from === this.active || link.to === this.active));
      if (link.on) {
        this.near.add(link.from);
        this.near.add(link.to);
      }
    }
    this.drawLinks(time);
    for (const body of this.bodies) this.drawBody(body, time);
    this.drawLabels();
    ctx.globalAlpha = 1;
  }

  expanded(node) {
    return node.children.length > 0 && (this.trail.has(node) || node.gr * this.cam.k > EXPAND);
  }

  // Radius of what is drawn for the node (a body is smaller than the room it has on its orbit).
  shown(node) {
    const size = node.gr * this.cam.k;
    return this.expanded(node) ? size : size * (node.children.length ? 0.72 : 0.6);
  }

  walk(node, within, time) {
    const size = node.gr * this.cam.k;
    const x = this.sx(node.gx);
    const y = this.sy(node.gy);
    if (x + size < -60 || y + size < -60 || x - size > this.width + 60 || y - size > this.height + 60) return;
    if (size < 0.3) return;
    if (!this.expanded(node)) {
      this.bodies.push({ node, x, y, size, within });
      return;
    }
    const ctx = this.ctx;
    const color = COLOR[node.kind];
    const onTrail = this.trail.has(node);
    const isFocus = node === this.focus;
    const strength = within || isFocus ? 1 : 0.45;
    const passed = onTrail && !isFocus;      // a level the camera is already inside of: only its outline
    if (node !== this.root && !passed) {
      ctx.globalCompositeOperation = "lighter";
      this.glow(color, x, y, size * 1.05, 0.2 * strength);
      ctx.globalCompositeOperation = "source-over";
    }
    ctx.lineWidth = 1;
    ctx.globalAlpha = 1;
    for (const ring of node.grings) {
      ctx.strokeStyle = rgba(color, 0.11 * strength);
      ctx.beginPath();
      ctx.arc(x, y, ring * this.cam.k, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.strokeStyle = rgba(color, (isFocus ? 0.5 : 0.22) * strength);
    ctx.lineWidth = isFocus ? 1.4 : 1;
    ctx.beginPath();
    ctx.arc(x, y, size, 0, Math.PI * 2);
    ctx.stroke();
    if (node !== this.root && !passed && node.children.length > 1) {
      // the sun of the system
      const sun = Math.min(size * 0.16, node.grings[0] * this.cam.k * 0.3);
      ctx.globalCompositeOperation = "lighter";
      this.glow(color, x, y, sun * 2.6, 0.75 * strength);
      this.glow("#ffffff", x, y, sun * 0.9, 0.8 * strength);
      ctx.globalCompositeOperation = "source-over";
    }
    if (!onTrail) {
      this.areas.push({ node, x, y, r: size });
      this.labels.push({ text: node.name, x, y: y - size + 8, width: size * 1.5, strong: node.parentNode === this.focus,
        alpha: strength, color, node, title: true, priority: size });
      if (this.selected === node.id || this.hovered === node.id) this.ring(x, y, size + 5, color, time, this.selected === node.id);
    }
    for (const kid of node.children) this.walk(kid, within || isFocus, time);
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

  drawBody(body, time) {
    const { ctx } = this;
    const { node, x, y, size, within } = body;
    const color = COLOR[node.kind];
    const level = node.parentNode === this.focus;
    const chosen = this.selected === node.id;
    const lit = this.near.has(node.id);
    let alpha = within ? 1 : 0.4;
    if (this.active && level && !lit) alpha *= 0.4;
    if (lit) alpha = 1;
    const radius = Math.max(size * (node.children.length ? 0.72 : 0.6), level ? 5 : 0);
    ctx.globalCompositeOperation = "lighter";
    this.glow(color, x, y, Math.max(2.2, radius * (node.children.length ? 1.5 : 2.1)), alpha * (radius < 3 ? 0.9 : 0.55));
    ctx.globalCompositeOperation = "source-over";
    if (radius >= 3) {
      if (node.children.length) {
        // a closed system: its parts as points of light around a sun
        ctx.globalAlpha = alpha;
        ctx.strokeStyle = rgba(color, 0.4);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(x, y, radius, 0, Math.PI * 2);
        ctx.stroke();
        ctx.fillStyle = rgba(mixHex(color), 0.5);
        ctx.fill();
        const scale = (radius / node.gr) * 0.94;
        for (const kid of node.children) {
          const dot = Math.max(0.9, kid.gr * scale * 0.55);
          ctx.globalAlpha = alpha * 0.95;
          ctx.fillStyle = COLOR[kid.kind];
          ctx.beginPath();
          ctx.arc(x + (kid.gx - node.gx) * scale, y + (kid.gy - node.gy) * scale, dot, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.globalCompositeOperation = "lighter";
        this.glow("#ffffff", x, y, Math.max(2, radius * 0.22), alpha * 0.9);
        ctx.globalCompositeOperation = "source-over";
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
        if (node.kind === "class" || node.kind === "code") {
          ctx.strokeStyle = rgba(color, 0.75);
          ctx.lineWidth = Math.max(1, core * 0.09);
          ctx.beginPath();
          ctx.ellipse(x, y, core * 1.55, core * 0.42, -0.4, 0, Math.PI * 2);
          ctx.stroke();
        }
      }
    }
    const reach = Math.max(radius, 9);
    this.hits.push({ node, x, y, r: reach });
    if (chosen || this.hovered === node.id) this.ring(x, y, reach + 5, color, time, chosen);
    if (level || size > 30 || lit) {
      this.labels.push({ text: node.name, sub: level && size > 30 ? this.callbacks.sub(node) : "", x, y: y + reach + 5,
        width: lit ? 420 : Math.max(104, size * 2.3), strong: level || lit, alpha: Math.max(alpha, 0.55), color, node,
        mono: !KIND[node.kind].container, priority: (level ? 1e6 : 0) + size });
    }
  }

  drawLinks(time) {
    const { ctx } = this;
    const anyOn = !!this.active || !!this.selectedLink || !!this.hoveredLink;
    for (const pass of [false, true]) {
      for (const link of this.links) {
        if (link.on !== pass) continue;
        const line = segment(this.sx(link.a.gx), this.sy(link.a.gy), this.shown(link.a) + 3,
          this.sx(link.b.gx), this.sy(link.b.gy), this.shown(link.b) + 5);
        link.line = line;
        if (!line) continue;
        const weight = 1 + Math.min(2.4, Math.log2(link.count || 1) * 0.5);
        const base = link.outside ? 0.1 : 0.5;
        const alpha = link.on ? 1 : anyOn ? base * 0.3 : base;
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
        // the signal runs from the part that uses to the part that is used
        const count = link.on ? Math.max(1, Math.min(4, Math.round(line.length / 130))) : anyOn || link.outside ? 0 : 1;
        const period = link.on ? 1500 : 4200;
        ctx.globalCompositeOperation = "lighter";
        for (let index = 0; index < count; index += 1) {
          const t = ((time + (link.a.index * 977) % period) / period + index / count) % 1;
          this.glow(link.on ? "#ffffff" : "#9db8ff", line.x1 + (line.x2 - line.x1) * t, line.y1 + (line.y2 - line.y1) * t,
            link.on ? 7 + weight : 4.5, link.on ? 1 : 0.75 * Math.sin(t * Math.PI));
        }
      }
    }
    ctx.globalCompositeOperation = "source-over";
  }

  drawLabels() {
    const { ctx } = this;
    const taken = [];
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    ctx.lineJoin = "round";
    this.labels.sort((a, b) => b.priority - a.priority);
    for (const label of this.labels) {
      const size = label.strong ? 13 : 11.5;
      const family = label.mono ? 'ui-monospace, "Cascadia Mono", Consolas, monospace' : FONT;
      ctx.font = `${label.strong ? 600 : 500} ${label.mono ? size - 0.5 : size}px ${family}`;
      let text = label.text;
      const room = Math.max(4, Math.floor(label.width / (size * (label.mono ? 0.6 : 0.54))));
      if (text.length > room) text = `${text.slice(0, room - 1)}…`;
      const width = ctx.measureText(text).width;
      const box = { x1: label.x - width / 2 - 3, x2: label.x + width / 2 + 3, y1: label.y, y2: label.y + size + (label.sub ? 16 : 3) };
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
