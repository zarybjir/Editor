// The map on screen: boxes and arrows that can be moved, zoomed and clicked.

import { layout, linkPath, shortcuts } from "./layout.js";
import { el, icon } from "./ui.js";

const SVG = "http://www.w3.org/2000/svg";

export class MapView {
  // callbacks: onSelect(id | null), onOpen(id), onLink(link)
  constructor(host, callbacks) {
    this.host = host;
    this.callbacks = callbacks;
    this.view = { x: 0, y: 0, k: 1 };
    this.scene = null;
    this.selected = null;
    this.selectedLink = null;
    this.hovered = null;
    this.allLinks = false;
    this.extra = new Set();
    this.world = el("div", { class: "map-world" });
    this.links = document.createElementNS(SVG, "svg");
    this.links.setAttribute("class", "map-links");
    this.links.innerHTML = `<defs>
      <marker id="arrow" viewBox="0 0 10 10" refX="8.5" refY="5" markerUnits="userSpaceOnUse" markerWidth="11" markerHeight="11" orient="auto-start-reverse"><path class="arrow-head" d="M1,1.5 9,5 1,8.5z"/></marker>
      <marker id="arrow-on" viewBox="0 0 10 10" refX="8.5" refY="5" markerUnits="userSpaceOnUse" markerWidth="11" markerHeight="11" orient="auto-start-reverse"><path class="arrow-head on" d="M1,1.5 9,5 1,8.5z"/></marker>
    </defs><g class="link-layer"></g>`;
    this.boxes = el("div", { class: "map-nodes" });
    this.world.append(this.links, this.boxes);
    this.host.append(this.world);
    this.bind();
  }

  bind() {
    let drag = null;
    this.host.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest(".mnode, .map-tools")) return;
      drag = { x: event.clientX, y: event.clientY, viewX: this.view.x, viewY: this.view.y, moved: false, link: event.target.closest(".mlink-hit") };
      this.host.setPointerCapture(event.pointerId);
    });
    this.host.addEventListener("pointermove", (event) => {
      if (!drag) return;
      const dx = event.clientX - drag.x;
      const dy = event.clientY - drag.y;
      if (!drag.moved && Math.hypot(dx, dy) < 4) return;
      drag.moved = true;
      this.host.classList.add("dragging");
      this.view.x = drag.viewX + dx;
      this.view.y = drag.viewY + dy;
      this.apply();
    });
    const end = (event) => {
      if (!drag) return;
      const wasClick = !drag.moved;
      const link = drag.link;
      drag = null;
      this.host.classList.remove("dragging");
      if (event.type === "pointerup" && wasClick) {
        if (link) this.pickLink(link.dataset.key);
        else this.pick(null);
      }
    };
    this.host.addEventListener("pointerup", end);
    this.host.addEventListener("pointercancel", end);
    this.host.addEventListener("wheel", (event) => {
      event.preventDefault();
      const rect = this.host.getBoundingClientRect();
      const factor = Math.exp(-event.deltaY * (event.ctrlKey ? 0.01 : 0.0016));
      this.zoomAt(event.clientX - rect.left, event.clientY - rect.top, factor);
    }, { passive: false });
    new ResizeObserver(() => {
      if (this.scene && !this.touched) this.fit();
    }).observe(this.host);
  }

  apply() {
    this.world.style.transform = `translate(${this.view.x}px, ${this.view.y}px) scale(${this.view.k})`;
    this.host.classList.toggle("far", this.view.k < 0.5);
  }

  zoomAt(x, y, factor) {
    const k = Math.max(0.15, Math.min(1.8, this.view.k * factor));
    const ratio = k / this.view.k;
    this.view.x = x - (x - this.view.x) * ratio;
    this.view.y = y - (y - this.view.y) * ratio;
    this.view.k = k;
    this.touched = true;
    this.apply();
  }

  zoomBy(factor) {
    this.zoomAt(this.host.clientWidth / 2, this.host.clientHeight / 2, factor);
  }

  // whole: the entire map even when its boxes get too small to read
  fit(whole = false) {
    if (!this.scene) return;
    const width = this.host.clientWidth;
    const height = this.host.clientHeight;
    if (!width || !height) return;
    // a big map is not shrunk below a readable size: it starts at its top and is moved by dragging
    const all = Math.min(1, width / this.size.width, height / this.size.height);
    const k = Math.max(whole ? 0 : Math.min(0.6, width / this.size.width), all, 0.15);
    this.view = { k, x: (width - this.size.width * k) / 2, y: Math.max(8, (height - this.size.height * k) / 2) };
    this.touched = false;
    this.apply();
  }

  // Moves the view so that the box is visible (used after a selection made outside the map).
  reveal(id) {
    const box = this.placed && this.placed.boxes.get(id);
    if (!box) return;
    const width = this.host.clientWidth;
    const height = this.host.clientHeight;
    const left = box.x * this.view.k + this.view.x;
    const top = box.y * this.view.k + this.view.y;
    const right = left + box.w * this.view.k;
    const bottom = top + box.h * this.view.k;
    if (left >= 10 && top >= 10 && right <= width - 10 && bottom <= height - 10 && this.view.k >= 0.5) return;
    const k = Math.max(this.view.k, 0.75);
    this.view = { k, x: width / 2 - (box.x + box.w / 2) * k, y: height / 2 - (box.y + box.h / 2) * k };
    this.touched = true;
    this.world.classList.add("gliding");
    this.apply();
    setTimeout(() => this.world.classList.remove("gliding"), 260);
  }

  // scene: {nodes: [{id, kind, name, sub, rail, ghost, focus, enter, counts, title}],
  //         links: [{key, from, to, count, guess}], labels: {top, bottom}}
  show(scene) {
    this.scene = scene;
    this.selected = null;
    this.selectedLink = null;
    this.hovered = null;
    const placed = layout(scene.nodes.map((node) => ({ id: node.id, rail: node.rail })), scene.links, scene.layout || {});
    this.placed = placed;
    this.size = { width: placed.width, height: placed.height };
    this.world.style.width = `${placed.width}px`;
    this.world.style.height = `${placed.height}px`;
    this.links.setAttribute("width", placed.width);
    this.links.setAttribute("height", placed.height);
    this.links.setAttribute("viewBox", `0 0 ${placed.width} ${placed.height}`);

    this.boxes.replaceChildren();
    this.nodeEls = new Map();
    for (const node of scene.nodes) {
      const box = placed.boxes.get(node.id);
      const button = el("button", {
        class: `mnode k-${node.kind}${node.ghost ? " ghost" : ""}${node.focus ? " focus" : ""}${node.enter ? " enter" : ""}`,
        style: `left:${box.x}px;top:${box.y}px;width:${box.w}px;height:${box.h}px`,
        title: node.title || node.name,
        dataset: { id: node.id },
      },
      el("span", { class: "mn-icon", html: icon(node.kind, 18) }),
      el("span", { class: "mn-text" },
        el("span", { class: "mn-name", text: node.name }),
        el("span", { class: "mn-sub", text: node.sub || "" })),
      node.enter ? el("span", { class: "mn-enter", html: icon("arrow", 14) }) : null);
      button.addEventListener("click", () => {
        if (this.selected === node.id && !node.focus) this.callbacks.onOpen(node.id);
        else this.pick(node.id);
      });
      button.addEventListener("dblclick", (event) => {
        event.preventDefault();
        if (!node.focus) this.callbacks.onOpen(node.id);
      });
      button.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !node.focus) {
          event.preventDefault();
          this.callbacks.onOpen(node.id);
        }
      });
      button.addEventListener("pointerenter", () => this.hover(node.id));
      button.addEventListener("pointerleave", () => this.hover(null));
      this.boxes.append(button);
      this.nodeEls.set(node.id, button);
    }
    const rows = [...placed.boxes.values()];
    const railLabel = (text, y) => this.boxes.append(el("div", { class: "map-label", style: `top:${y}px`, text }));
    for (const side of ["top", "bottom"]) {
      const ys = scene.nodes.filter((node) => node.rail === side).map((node) => placed.boxes.get(node.id).y);
      if (ys.length && scene.labels && scene.labels[side]) railLabel(scene.labels[side], Math.min(...ys) - 24);
    }
    if (placed.looseFrom !== null && scene.labels && scene.labels.loose) {
      railLabel(scene.labels.loose, placed.looseFrom);
    }

    // in a dense map the links that only shorten a path wait until one of their ends is chosen
    const dense = scene.links.length > 14 && scene.links.length > scene.nodes.length * 1.3;
    this.extra = dense ? shortcuts(scene.links, placed.boxes) : new Set();
    const layer = this.links.querySelector(".link-layer");
    layer.replaceChildren();
    this.linkEls = new Map();
    for (const link of scene.links) {
      const from = placed.boxes.get(link.from);
      const to = placed.boxes.get(link.to);
      if (!from || !to) continue;
      const d = linkPath(from, to, rows);
      const path = document.createElementNS(SVG, "path");
      path.setAttribute("d", d);
      path.setAttribute("class", `mlink${link.guess ? " guess" : ""}`);
      path.style.strokeWidth = `${1.3 + Math.min(2.6, Math.log2(link.count || 1) * 0.55)}px`;
      const hit = document.createElementNS(SVG, "path");
      hit.setAttribute("d", d);
      hit.setAttribute("class", "mlink-hit");
      hit.dataset.key = link.key;
      const label = document.createElementNS(SVG, "title");
      label.textContent = link.title || "";
      hit.append(label);
      hit.addEventListener("pointerenter", () => path.classList.add("hover"));
      hit.addEventListener("pointerleave", () => path.classList.remove("hover"));
      layer.append(path, hit);
      this.linkEls.set(link.key, { path, hit, link });
    }
    this.world.classList.remove("appear");
    void this.world.offsetWidth;
    this.world.classList.add("appear");
    this.touched = false;
    this.paint();
    this.fit();
  }

  showAllLinks(on) {
    this.allLinks = on;
    this.paint();
  }

  hover(id) {
    this.hovered = id;
    this.paint();
  }

  // Selection without telling the application (it already knows).
  mark(id) {
    this.selected = id;
    this.selectedLink = null;
    this.paint();
  }

  pick(id) {
    this.mark(id);
    this.callbacks.onSelect(id);
  }

  pickLink(key) {
    this.selected = null;
    this.selectedLink = key;
    this.paint();
    const item = this.linkEls.get(key);
    if (item) this.callbacks.onLink(item.link);
  }

  paint() {
    const active = this.hovered || this.selected;
    const near = new Set();
    if (active) near.add(active);
    for (const [key, { path, hit, link }] of this.linkEls) {
      const touches = active && (link.from === active || link.to === active);
      const chosen = this.selectedLink === key;
      if (touches || chosen) {
        near.add(link.from);
        near.add(link.to);
      }
      const waits = this.extra.has(key) && !this.allLinks && !touches && !chosen;
      path.classList.toggle("waits", waits);
      hit.classList.toggle("waits", waits);
      path.classList.toggle("on", !!touches || chosen);
      path.classList.toggle("dim", !!(active || this.selectedLink) && !touches && !chosen);
    }
    const dimOthers = !!active || !!this.selectedLink;
    for (const [id, button] of this.nodeEls) {
      button.classList.toggle("selected", id === this.selected);
      button.classList.toggle("near", dimOthers && near.has(id) && id !== active);
      button.classList.toggle("dim", dimOthers && !near.has(id));
    }
  }
}
