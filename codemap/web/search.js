// Search results: grouped by what a hit is (a text or number of the program, a named part, other code,
// documentation, tests), the program first. Nothing is cut silently: every group says how many hits it has.

import { ROLE } from "./codepanel.js";
import { KIND } from "./graph.js";
import { el, icon } from "./ui.js";

const SHOWN = { values: 8, names: 6, code: 5, docs: 0, tests: 0 };
const NAME_LIMIT = 200;

// The text with the searched part marked.
function marked(text, query) {
  const at = text.toLowerCase().indexOf(query.trim().toLowerCase());
  if (at < 0 || !query.trim()) return [text];
  const end = at + query.trim().length;
  return [text.slice(0, at), el("mark", { text: text.slice(at, end) }), text.slice(end)];
}

function firstSentence(text) {
  const clean = (text || "").replace(/`/g, "").replace(/\s+/g, " ").trim();
  const stop = clean.search(/[.;:]\s/);
  const cut = stop > 20 ? clean.slice(0, stop + 1) : clean;
  return cut.length > 110 ? `${cut.slice(0, 109)}…` : cut;
}

// -> rows that can be walked with the arrow keys
export function runSearch(box, { graph, query, data, isLeaf, open }) {
  const all = [];
  const out = [];
  const group = (key, title, note, total, rows, truncated) => {
    if (!rows.length) return;
    const shown = SHOWN[key];
    const head = el("div", { class: "search-group" }, `${title} (${total})`, note ? el("span", { class: "search-note", text: note }) : null);
    const visible = rows.slice(0, shown);
    const hidden = rows.slice(shown);
    const more = el("div", { hidden: true }, hidden);
    const rest = total - visible.length;
    const button = hidden.length ? el("button", {
      class: "search-more", type: "button",
      text: shown ? `zobrazit dalších ${rest}` : `zobrazit (${total})`,
      onclick: () => {
        more.hidden = false;
        button.remove();
      },
    }) : null;
    const cut = truncated ? el("p", { class: "muted pad", text: `Vypsáno prvních ${rows.length} z ${total}. Delší hledaný text výběr zúží.` }) : null;
    more.append(...(cut ? [cut] : []));
    out.push(head, ...visible, button, more);
    all.push(...rows);
  };
  const row = (node, main, sub, action) => {
    const item = el("button", { class: `search-row k-${node.kind}`, type: "button" },
      el("span", { class: "kind-icon", html: icon(node.kind) }),
      el("span", { class: "grow" }, main, el("small", { text: sub })));
    item.addEventListener("click", action);
    return item;
  };
  const place = (hit, node) => `${node.kind === "file" ? "" : `${node.name} · `}${hit.path} · ř. ${hit.line}`;
  const byKey = new Map(data.groups.map((item) => [item.key, item]));

  const values = byKey.get("values");
  if (values) {
    const rows = [];
    for (const hit of values.hits) {
      const node = graph.node(hit.node) || graph.node(hit.path);
      if (!node) continue;
      const role = ROLE[hit.role];
      const what = [hit.name, role ? role[0] : "", hit.comment].filter(Boolean).join(" · ");
      const main = el("span", { class: `search-value ${hit.kind}` },
        hit.kind === "text" ? ["„", ...marked(hit.value, query), "“"] : marked(hit.value, query));
      rows.push(row(node, main, `${what ? `${what} — ` : ""}${place(hit, node)}`,
        () => open(node.id, { line: hit.line, wholeFile: !isLeaf(node) })));
    }
    group("values", "Texty a čísla v programu", "", values.total, rows, values.total > values.hits.length);
  }

  const names = graph.findByName(query, NAME_LIMIT + 1);
  const nameRows = names.slice(0, NAME_LIMIT).map((node) => row(node,
    el("span", { class: "rel-name" }, marked(node.name, query)),
    `${KIND[node.kind].one} · ${graph.place(node) || graph.name}${node.note || node.desc ? ` — ${firstSentence(node.note || node.desc)}` : ""}`,
    () => open(node.id, {})));
  group("names", "Části kódu podle názvu a popisu", "", names.length > NAME_LIMIT ? `${NAME_LIMIT}+` : names.length, nameRows, names.length > NAME_LIMIT);

  for (const [key, title, note] of [
    ["code", "Ostatní řádky kódu", "názvy v kódu a komentáře"],
    ["docs", "Dokumentace", "popis pro lidi; program ji nečte"],
    ["tests", "Testy", "kód, který hlídá, že program dává stále stejné výsledky"]]) {
    const found = byKey.get(key);
    if (!found) continue;
    const rows = [];
    for (const hit of found.hits) {
      const node = graph.node(hit.node) || graph.node(hit.path);
      if (!node) continue;
      rows.push(row(node, el("code", { class: "search-text" }, marked(hit.text, query)), place(hit, node),
        () => open(node.id, { line: hit.line, wholeFile: !isLeaf(node) })));
    }
    group(key, title, note, found.total, rows, found.total > found.hits.length);
  }

  if (!out.length) {
    out.push(el("p", { class: "muted pad", text: "Nic nenalezeno. Hledá se přesné znění, jak ho program zobrazuje, číslo (0,5 i 0.5), nebo název části kódu." }));
  }
  box.replaceChildren(...out.filter(Boolean));
  return all;
}
