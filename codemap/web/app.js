// The application: which part of the project is shown, moving around the map, the side panel.

import * as api from "./api.js";
import { CodePanel } from "./codepanel.js";
import { Graph, KIND, LINK, ROOT, contentSummary, plural } from "./graph.js";
import { renderLevel } from "./levelview.js";
import { MapView } from "./mapview.js";
import { changesDialog, helpDialog, historyDialog, projectDialog } from "./panels.js";
import { confirmDialog, dialog, el, icon, toast } from "./ui.js";

const RAIL_LIMIT = 8;
const $ = (id) => document.getElementById(id);

const app = {
  state: null,        // answer of the server: project, recent projects
  graph: null,
  current: null,      // node shown on the map / in the editor
  wholeFile: false,
  selected: null,
  sources: new Map(),
};

const map = new MapView($("map"), {
  onSelect: (id) => select(id),
  onOpen: (id) => go(id),
  onLink: (link) => showLink(link),
});

const panel = new CodePanel($("side"), {
  graph: () => app.graph,
  go: (id, options) => go(id, options),
  source,
  save: (payload) => api.post("save", payload),
  check: (path, text) => api.post("check", { path, text }),
  setNote: (node) => editNote(node),
  canAdd: (node) => !!addHint(node),
  add: async (node) => { if (await leaveAllowed()) addDialog(node); },
  afterSave,
  onDirty: () => document.body.classList.toggle("dirty", panel.dirty),
});

// --- data

function applyGraph(data, rerender = true) {
  app.graph = new Graph(data);
  app.sources.clear();
  if (!rerender) return;
  const id = app.current ? app.current.id : ROOT;
  app.current = app.graph.node(id) || app.graph.node(ROOT);
  render();
}

async function source(path) {
  if (!app.sources.has(path)) app.sources.set(path, await api.get("source", { path }));
  return app.sources.get(path);
}

async function refreshStatus() {
  const badge = $("changes-count");
  try {
    const status = await api.get("git/status");
    const count = status.repo ? status.files.length : 0;
    badge.textContent = count || "";
    badge.hidden = !count;
  } catch (error) {
    badge.hidden = true;
  }
}

// --- moving around

function isLeaf(node) {
  return !app.graph.isContainer(node);
}

function hashFor(id, options = {}) {
  const params = new URLSearchParams();
  if (options.wholeFile) params.set("file", "1");
  if (options.line) params.set("line", String(options.line));
  const query = params.toString();
  return `#/${encodeURIComponent(id)}${query ? `?${query}` : ""}`;
}

function parseHash() {
  const raw = location.hash.startsWith("#/") ? location.hash.slice(2) : "";
  const [idPart, query = ""] = raw.split("?");
  const params = new URLSearchParams(query);
  return { id: idPart ? decodeURIComponent(idPart) : ROOT, wholeFile: params.get("file") === "1", line: Number(params.get("line")) || 0 };
}

async function leaveAllowed() {
  if (!panel.dirty || !document.body.classList.contains("mode-code")) return true;
  return confirmDialog("Neuložené úpravy", "V editoru jsou úpravy, které nejsou uložené. Při odchodu se zahodí.", "Zahodit úpravy", "danger");
}

let navigating = false;

async function go(id, options = {}) {
  if (!app.graph) return;
  const node = app.graph.node(id);
  if (!node) return;
  if (!(await leaveAllowed())) return;
  const hash = hashFor(id, options);
  navigating = true;
  if (location.hash !== hash) history.pushState(null, "", hash);
  navigating = false;
  await show(node, options);
}

async function show(node, options = {}) {
  app.current = node;
  app.wholeFile = !!options.wholeFile;
  app.selected = null;
  app.pendingLine = options.line || 0;
  app.pendingSelect = options.select || null;
  await render();
}

window.addEventListener("popstate", async () => {
  if (navigating || !app.graph) return;
  const target = parseHash();
  if (!(await leaveAllowed())) {
    history.pushState(null, "", hashFor(app.current.id, { wholeFile: app.wholeFile }));
    return;
  }
  await show(app.graph.node(target.id) || app.graph.node(ROOT), target);
});

window.addEventListener("beforeunload", (event) => {
  if (panel.dirty && document.body.classList.contains("mode-code")) {
    event.preventDefault();
    event.returnValue = "";
  }
});

// --- drawing

async function render() {
  const graph = app.graph;
  const node = app.current;
  const code = isLeaf(node) || app.wholeFile;
  document.body.classList.toggle("mode-code", code);
  document.body.classList.toggle("mode-map", !code);
  document.body.classList.remove("no-project");
  document.title = `${node.kind === "project" ? graph.name : node.name} – Mapa kódu`;
  $("project-name").textContent = graph.name;
  renderCrumbs(node);
  if (code) {
    map.show(leafScene(node));
    map.mark(node.id);
    $("level-hint").textContent = "Vlevo nahoře je, kde se tato část používá, vlevo dole, co sama používá.";
    try {
      await panel.open(node, { wholeFile: app.wholeFile, line: app.pendingLine });
    } catch (error) {
      $("side").replaceChildren(el("div", { class: "info" }, el("p", { class: "muted", text: error.message })));
    }
  } else {
    panel.editor = null;
    if (app.pendingSelect && app.graph.node(app.pendingSelect)) app.selected = app.pendingSelect;
    renderLevel($("map"), levelModel(node), {
      onOpen: (id) => go(id),
      onLink: (link) => showLink(link),
      onAdd: () => addDialog(node),
    });
    $("level-hint").textContent = levelHint();
  }
  document.body.classList.toggle("dirty", panel.dirty && code);
}

function levelHint() {
  return "Uprostřed je vybraná část a to, co obsahuje. Vlevo je, kdo ji používá, vpravo, co používá ona. Kliknutím na řádek se na danou část přejde.";
}

function renderCrumbs(node) {
  const trail = app.graph.trail(node);
  const items = [];
  trail.forEach((item, index) => {
    if (index) items.push(el("span", { class: "crumb-sep", text: "›" }));
    const last = index === trail.length - 1 && !app.wholeFile;
    items.push(el("button", {
      class: `crumb k-${item.kind}${last ? " here" : ""}`,
      title: KIND[item.kind].one,
      onclick: () => go(item.id),
    }, el("span", { html: icon(item.kind, 14) }), item.kind === "project" ? app.graph.name : item.name));
  });
  if (app.wholeFile) {
    items.push(el("span", { class: "crumb-sep", text: "›" }), el("span", { class: "crumb here", text: "celý soubor" }));
  }
  $("crumbs").replaceChildren(...items);
  $("btn-up").disabled = !node.parentNode && !app.wholeFile;
}

function subText(node) {
  if (node.note) return node.note;
  if (app.graph.isContainer(node)) return contentSummary(app.graph, node) || node.desc || "";
  if (node.kind === "file") return node.desc || `${node.langName || ""} · ${plural(node.end, "line")}`;
  if (node.desc) return node.desc;
  if (node.kind === "function") return node.signature || "";
  return plural(node.end - node.start + 1, "line");
}

function sceneNode(node, extra = {}) {
  return {
    id: node.id,
    kind: node.kind,
    name: node.name,
    sub: extra.ghost || extra.rail ? app.graph.place(node) || KIND[node.kind].one : subText(node),
    enter: app.graph.isContainer(node),
    title: `${KIND[node.kind].one}: ${node.name}${node.desc ? `\n${node.desc}` : ""}`,
    ...extra,
  };
}

function linkTitle(from, to, edges) {
  return `${from.name} → ${to.name}: ${plural(edges.length, "link")}`;
}

function linkRecord(item, extra = {}) {
  return {
    key: `${item.from.id}>${item.to.id}`, from: item.from.id, to: item.to.id, count: item.edges.length, guess: item.guess,
    edges: item.edges, title: linkTitle(item.from, item.to, item.edges), ...extra,
  };
}

// What lies outside `node` and is linked with it, as whole neighbours (the nearest branch next to the node's own).
function around(node) {
  const graph = app.graph;
  const relations = graph.relations(node);
  const group = (items, outgoing) => {
    const found = new Map();
    for (const item of items) {
      const other = graph.outsideRepresentative(node, item.node);
      if (graph.contains(other, node)) continue;
      let entry = found.get(other);
      if (!entry) {
        entry = { from: outgoing ? node : other, to: outgoing ? other : node, edges: [], guess: true };
        found.set(other, entry);
      }
      entry.edges.push(...item.edges);
      entry.guess = entry.guess && item.guess;
    }
    return [...found.entries()].sort((a, b) => b[1].edges.length - a[1].edges.length || a[0].name.localeCompare(b[0].name))
      .map(([other, entry]) => linkRecord(entry, { node: other }));
  };
  return { usedBy: group(relations.usedBy, false), uses: group(relations.uses, true) };
}

function leafScene(node) {
  const graph = app.graph;
  const relations = graph.relations(node);
  const nodes = [sceneNode(node, { focus: true, enter: false })];
  const links = [];
  const users = relations.usedBy.slice(0, RAIL_LIMIT + 2);
  const userNodes = new Set(users.map((item) => item.node));
  for (const item of users) {
    nodes.push(sceneNode(item.node, { rail: "top" }));
    links.push({ key: `${item.node.id}>${node.id}`, from: item.node.id, to: node.id, count: item.edges.length, guess: item.guess,
      edges: item.edges, title: linkTitle(item.node, node, item.edges) });
  }
  const used = relations.uses.filter((item) => !userNodes.has(item.node)).slice(0, RAIL_LIMIT + 2);
  for (const item of relations.uses) {
    if (!userNodes.has(item.node) && !used.includes(item)) continue;
    if (!userNodes.has(item.node)) nodes.push(sceneNode(item.node, { rail: "bottom" }));
    links.push({ key: `${node.id}>${item.node.id}`, from: node.id, to: item.node.id, count: item.edges.length, guess: item.guess,
      edges: item.edges, title: linkTitle(node, item.node, item.edges) });
  }
  const hiddenTop = relations.usedBy.length - users.length;
  const hiddenBottom = relations.uses.filter((item) => !userNodes.has(item.node)).length - used.length;
  return {
    nodes,
    links,
    layout: { railGap: 70, railPerRow: 3 },
    labels: {
      top: `Kdo tuto část používá${hiddenTop > 0 ? ` (zobrazeno ${users.length} z ${relations.usedBy.length})` : ""}`,
      bottom: `Co tato část používá${hiddenBottom > 0 ? ` (zobrazeno ${used.length} z ${used.length + hiddenBottom})` : ""}`,
      loose: "",
    },
  };
}

// --- side panel on the map

function select(id) {
  if (document.body.classList.contains("mode-code")) {
    if (id && id !== app.current.id) map.mark(id);
    else map.mark(app.current.id);
    return;
  }
}

// Everything the map shows for one part that contains others.
function levelModel(node) {
  const graph = app.graph;
  const actions = [];
  if (node.kind === "file") {
    actions.push(el("button", { class: "btn", text: "Celý soubor jako text", onclick: () => go(node.id, { wholeFile: true }) }));
  }
  if (node.kind === "class" || node.kind === "section") {
    actions.push(el("button", { class: "btn", text: "Kód v souboru", onclick: () => go(node.id, { wholeFile: true }) }));
  }
  actions.push(el("button", { class: "btn quiet", html: `${icon("note")}<span>${node.note ? "Upravit poznámku" : "Přidat poznámku"}</span>`, onclick: () => editNote(node) }));
  const where = node.kind === "project" ? graph.root
    : node.kind === "folder" ? node.path
      : node.kind === "file" ? `${node.path} · ${plural(node.end, "line")}`
        : `${node.path} · řádky ${node.start}–${node.end}`;
  const linked = (link) => ({ node: link.node, sub: link.node.kind === "folder" ? subText(link.node) : graph.place(link.node) || subText(link.node), link });
  const sides = node.kind !== "project";
  const near = sides ? around(node) : { usedBy: [], uses: [] };
  return {
    node,
    name: node.kind === "project" ? graph.name : node.name,
    kindText: `${KIND[node.kind].one}${node.langName ? ` · ${node.langName}` : ""}`,
    where,
    desc: node.desc,
    note: node.note,
    problem: node.problem ? `Soubor se nepodařilo rozebrat (${node.problem}). Jde otevřít jako text.` : "",
    inside: contentSummary(graph, node),
    actions,
    marked: app.selected,
    parts: node.children.map((child) => ({ node: child, sub: subText(child) })),
    usedBy: near.usedBy.map(linked),
    uses: near.uses.map(linked),
    sides,
    canAdd: addHint(node),
  };
}

const ADD_LANGS = new Set(["python", "javascript", "typescript"]);

// What can be added to the node, as the label of the button ("" = nothing).
function addHint(node) {
  if (node.kind === "project" || node.kind === "folder") return "Nový soubor";
  if (node.kind === "file" && ADD_LANGS.has(node.lang)) return "Nová funkce nebo hodnota";
  return "";
}

// Turns what the user typed into a name the language accepts: no accents, no spaces.
function safeName(text, file) {
  const plain = text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim();
  const name = plain.replace(/\s+/g, "_").replace(file ? /[^A-Za-z0-9_.-]/g : /[^A-Za-z0-9_]/g, "");
  return file ? name : name.replace(/^(\d)/, "_$1");
}

async function addDialog(node) {
  const isFolder = node.kind === "project" || node.kind === "folder";
  const choice = (value, title, text, checked) => el("label", { class: "add-choice" },
    el("input", { type: "radio", name: "add-kind", value, checked }), el("span", {}, el("strong", { text: title }), text));
  const kinds = isFolder
    ? [[".py", "Soubor s kódem (Python)", ""], [".txt", "Textový soubor", ""]]
    : [["function", "Funkce", KIND.function.plain], ["value", "Hodnota", KIND.value.plain]];
  const name = el("input", { type: "text", id: "add-name", autocomplete: "off", placeholder: isFolder ? "například doprava" : "například spocitej dopravu" });
  const about = el("input", { type: "text", id: "add-about", autocomplete: "off", placeholder: "k čemu slouží" });
  const result = el("div", { class: "add-result" });
  const error = el("p", { class: "add-error" });
  const form = el("form", { class: "add-form" },
    el("fieldset", {}, "Druh", kinds.map(([value, title, text], index) => choice(value, title, text, index === 0))),
    el("label", {}, "Název", name,
      el("small", { text: "Názvy v kódu nesmí obsahovat mezery ani diakritiku; aplikace je převede." })),
    el("label", {}, "Popis (nepovinné)", about),
    result, error);
  const picked = () => form.querySelector('input[name="add-kind"]:checked').value;
  const finalName = () => {
    const base = safeName(name.value, isFolder);
    if (!base) return "";
    if (!isFolder) return picked() === "value" ? base.toUpperCase() : base.toLowerCase();
    return /\.[A-Za-z0-9]+$/.test(base) ? base : `${base}${picked()}`;
  };
  const refresh = () => {
    const final = finalName();
    result.hidden = !final;
    result.replaceChildren("Vznikne: ", el("code", { text: final }),
      final ? ` – ${isFolder ? "nový soubor ve složce" : picked() === "value" ? "nová hodnota na konci souboru" : "nová funkce na konci souboru"} ${node.kind === "project" ? app.graph.name : node.name}.` : "");
  };
  form.addEventListener("input", refresh);
  refresh();
  for (;;) {
    const go_on = await dialog({
      title: isFolder ? "Přidat nový soubor" : "Přidat do souboru",
      body: form,
      actions: [{ label: "Zrušit", value: false }, { label: "Přidat", value: true, kind: "primary" }],
      onOpen: () => name.focus(),
    });
    if (!go_on) return;
    const final = finalName();
    if (!final) {
      error.textContent = "Chybí název.";
      continue;
    }
    try {
      const answer = isFolder
        ? await api.post("create/file", { folder: node.kind === "project" ? "" : node.path, name: final, description: about.value })
        : await api.post("create/part", { path: node.path, kind: picked(), name: final, description: about.value });
      if (!answer.ok) {
        error.textContent = (answer.problems || []).map((item) => item.message).join(" ") || answer.message || "Přidání se nepodařilo.";
        continue;
      }
      app.sources.clear();
      applyGraph(answer.graph, false);
      toast(isFolder ? "Soubor je založený." : "Přidáno na konec souboru.");
      refreshStatus();
      await go(answer.id);
      return;
    } catch (failure) {
      error.textContent = failure.message;
    }
  }
}

function showLink(link) {
  if (document.body.classList.contains("mode-code")) return;
  const graph = app.graph;
  const from = graph.node(link.from);
  const to = graph.node(link.to);
  dialog({
    title: `${from.name} používá ${to.name}`,
    wide: true,
    onOpen: ({ close, content }) => {
      const rows = link.edges.slice(0, 80).map((edge) => el("button", {
        class: "rel-row",
        title: "Otevřít místo v kódu",
        onclick: () => {
          close(null);
          go(edge.from.id, { line: edge.lines[0] || 0, wholeFile: !isLeaf(edge.from) });
        },
      },
      el("span", { class: `kind-icon k-${edge.from.kind}`, html: icon(edge.from.kind) }),
      el("span", { class: "grow" },
        el("span", { class: "rel-name" }, edge.from.name, el("span", { class: "muted", text: ` ${LINK[edge.kind]} ` }), edge.to.name),
        el("small", { text: `${graph.place(edge.from)}${edge.lines.length ? ` · řádek ${edge.lines.join(", ")}` : ""}` })),
      edge.guess ? el("span", { class: "tag", text: "pravděpodobně" }) : null));
      content.replaceChildren(
        el("p", { class: "ed-desc", text: `Použití je na ${plural(link.edges.length, "place")}. Kliknutí na řádek otevře příslušné místo v kódu.` }),
        el("div", { class: "rel-list" }, rows));
    },
    body: "",
  });
}

async function editNote(node) {
  const field = el("textarea", { class: "field note-field", rows: "5", placeholder: "Vlastní poznámka: k čemu část slouží, na co si dát pozor…" });
  field.value = node.note || "";
  const save = await dialog({
    title: `Poznámka: ${node.kind === "project" ? app.graph.name : node.name}`,
    body: el("div", {}, field, el("p", { class: "muted", text: "Poznámka se ukládá do souboru .mapa-kodu.json ve složce projektu, zobrazuje se na mapě a prohledává se." })),
    actions: [{ label: "Zrušit", value: false }, { label: "Uložit poznámku", value: true, kind: "primary" }],
  });
  if (!save) return;
  try {
    const data = await api.post("note", { id: node.id, text: field.value });
    if (panel.dirty && document.body.classList.contains("mode-code")) {
      applyGraph(data.graph, false);
      toast("Poznámka je uložená. Zobrazí se po uložení nebo zavření rozpracovaného kódu.");
    } else {
      applyGraph(data.graph);
      toast("Poznámka je uložená.");
    }
    refreshStatus();
  } catch (error) {
    toast(error.message, "error");
  }
}

async function afterSave(result, node, whole) {
  const data = result ? result.graph : await api.get("graph");
  applyGraph(data, false);
  const graph = app.graph;
  const target = graph.node(node.id) || (result ? graph.nodeAtLine(node.path, result.start) : null) || graph.node(node.path) || graph.node(ROOT);
  app.current = target;
  app.wholeFile = whole && target.kind !== "file" && !isLeaf(target) ? true : whole && target.id === node.id;
  app.pendingLine = 0;
  panel.editor = null;
  history.replaceState(null, "", hashFor(target.id, { wholeFile: app.wholeFile }));
  await render();
  if (result) {
    panel.state.textContent = "Uloženo";
    panel.state.className = "ed-state saved";
    toast(result.unchanged ? "Soubor už tento obsah má." : "Uloženo. Změnu jde kdykoli vrátit v Historii.");
  }
  refreshStatus();
}

// --- search

let searchTimer = 0;
let searchRun = 0;
let searchRows = [];
let searchAt = -1;

function closeSearch() {
  $("search-results").hidden = true;
  searchRows = [];
  searchAt = -1;
}

async function runSearch(query) {
  const box = $("search-results");
  const run = ++searchRun;
  if (!app.graph || query.trim().length < 2) {
    closeSearch();
    return;
  }
  const names = app.graph.findByName(query, 12);
  let texts = [];
  try {
    texts = (await api.get("search", { q: query })).results;
  } catch (error) {
    texts = [];
  }
  if (run !== searchRun) return;
  searchRows = [];
  const rows = [];
  const add = (row, action) => {
    row.addEventListener("click", () => {
      closeSearch();
      $("search").blur();
      action();
    });
    searchRows.push(row);
    rows.push(row);
  };
  if (names.length) rows.push(el("div", { class: "search-group", text: "Části podle názvu a popisu" }));
  for (const node of names) {
    add(el("button", { class: `search-row k-${node.kind}` },
      el("span", { class: "kind-icon", html: icon(node.kind) }),
      el("span", { class: "grow" }, el("span", { class: "rel-name", text: node.name }),
        el("small", { text: `${KIND[node.kind].one} · ${app.graph.place(node) || app.graph.name}` }))), () => go(node.id));
  }
  if (texts.length) rows.push(el("div", { class: "search-group", text: `Text v kódu (${texts.length}${texts.length >= 200 ? "+" : ""})` }));
  for (const hit of texts.slice(0, 60)) {
    const node = app.graph.node(hit.node) || app.graph.node(hit.path);
    if (!node) continue;
    add(el("button", { class: `search-row k-${node.kind}` },
      el("span", { class: "kind-icon", html: icon(node.kind) }),
      el("span", { class: "grow" }, el("code", { class: "search-text", text: hit.text }),
        el("small", { text: `${node.kind === "file" ? "" : `${node.name} · `}${hit.path} · řádek ${hit.line}` }))),
    () => go(node.id, { line: hit.line, wholeFile: !isLeaf(node) }));
  }
  if (!rows.length) rows.push(el("p", { class: "muted pad", text: "Nic nenalezeno." }));
  box.replaceChildren(...rows);
  box.hidden = false;
}

function bindSearch() {
  const input = $("search");
  input.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => runSearch(input.value), 180);
  });
  input.addEventListener("focus", () => { if (input.value.trim().length >= 2) runSearch(input.value); });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeSearch();
      input.blur();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!searchRows.length) return;
      searchAt = (searchAt + (event.key === "ArrowDown" ? 1 : -1) + searchRows.length) % searchRows.length;
      searchRows.forEach((row, index) => row.classList.toggle("active", index === searchAt));
      searchRows[searchAt].scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter" && searchRows.length) {
      searchRows[Math.max(0, searchAt)].click();
    }
  });
  document.addEventListener("pointerdown", (event) => {
    if (!event.target.closest(".search-wrap")) closeSearch();
  });
}

// --- top bar, start

async function openProject(path) {
  if (!path) return;
  if (!(await leaveAllowed())) return;
  $("busy").hidden = false;
  try {
    const data = await api.post("open", { path });
    app.state = data.state;
    app.current = null;
    panel.editor = null;
    applyGraph(data.graph, false);
    history.replaceState(null, "", hashFor(ROOT));
    await show(app.graph.node(ROOT));
    refreshStatus();
    if (data.graph.problems.length) {
      toast(`Soubory, které se nepodařilo rozebrat: ${data.graph.problems.length}. Na mapě jsou jako celek.`);
    }
  } catch (error) {
    toast(error.message, "error");
  } finally {
    $("busy").hidden = true;
  }
}

async function chooseProject() {
  try {
    app.state = await api.get("state");
  } catch (error) {
    toast(error.message, "error");
    return;
  }
  const path = await projectDialog(app.state);
  if (path) await openProject(path);
}

async function reload() {
  if (!app.graph || !(await leaveAllowed())) return;
  try {
    panel.editor = null;
    applyGraph(await api.get("graph"));
    refreshStatus();
    toast("Projekt je načtený znovu z disku.");
  } catch (error) {
    toast(error.message, "error");
  }
}

function up() {
  if (!app.graph || !app.current) return;
  if (app.wholeFile) go(app.current.id);
  else if (app.current.parentNode) go(app.current.parentNode.id, { select: app.current.id });
}

function bind() {
  $("project-btn").addEventListener("click", chooseProject);
  $("welcome-open").addEventListener("click", chooseProject);
  $("btn-up").addEventListener("click", up);
  $("btn-reload").addEventListener("click", reload);
  $("btn-changes").addEventListener("click", () => changesDialog({ applyGraph, refreshStatus }));
  $("btn-history").addEventListener("click", () => historyDialog({ applyGraph, refreshStatus }));
  $("btn-help").addEventListener("click", helpDialog);
  $("btn-theme").addEventListener("click", () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem("mapa-theme", dark ? "dark" : "light");
  });
  $("btn-quit").addEventListener("click", async () => {
    if (!(await leaveAllowed())) return;
    const sure = await confirmDialog("Ukončit aplikaci", "Aplikace se ukončí. Znovu se spustí souborem run_editor.bat.", "Ukončit");
    if (!sure) return;
    try {
      await api.post("quit");
    } catch (error) { /* the server is already down */ }
    document.body.replaceChildren(el("div", { class: "ended" }, el("h1", { text: "Aplikace je ukončená" }),
      el("p", { text: "Toto okno lze zavřít." })));
    window.close();     // works in the application's own window; a browser tab stays with the message
  });
  $("zoom-in").addEventListener("click", () => map.zoomBy(1.3));
  $("zoom-out").addEventListener("click", () => map.zoomBy(1 / 1.3));
  $("zoom-fit").addEventListener("click", () => map.fit(true));
  document.addEventListener("keydown", (event) => {
    const typing = event.target.closest("input, textarea, select");
    if (event.key === "Escape" && !typing && !document.querySelector(".dlg-back")) up();
    if (event.key === "/" && !typing && !document.querySelector(".dlg-back")) {
      event.preventDefault();
      $("search").focus();
    }
  });
  bindSearch();
  bindSplitter();
}

// The border between the map and the editor can be dragged.
function bindSplitter() {
  const handle = $("splitter");
  let start = null;
  handle.addEventListener("pointerdown", (event) => {
    start = { x: event.clientX, width: $("side").getBoundingClientRect().width };
    handle.setPointerCapture(event.pointerId);
    document.body.classList.add("resizing");
  });
  handle.addEventListener("pointermove", (event) => {
    if (!start) return;
    const total = $("main").getBoundingClientRect().width;
    const width = Math.max(320, Math.min(total - 260, start.width + (start.x - event.clientX)));
    const key = document.body.classList.contains("mode-code") ? "--side-code" : "--side-map";
    document.documentElement.style.setProperty(key, `${width}px`);
  });
  const end = () => {
    start = null;
    document.body.classList.remove("resizing");
  };
  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);
}

async function boot() {
  const theme = localStorage.getItem("mapa-theme");
  if (theme) document.documentElement.dataset.theme = theme;
  bind();
  try {
    app.state = await api.get("state");
    $("version").textContent = `verze ${app.state.version}`;
    if (!app.state.project) {
      document.body.classList.add("no-project");
      return;
    }
    $("busy").hidden = false;
    applyGraph(await api.get("graph"), false);
    const target = parseHash();
    await show(app.graph.node(target.id) || app.graph.node(ROOT), target);
    refreshStatus();
  } catch (error) {
    toast(error.message, "error");
  } finally {
    $("busy").hidden = true;
  }
}

boot();
