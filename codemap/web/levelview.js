// One level of the project as one column: the chosen part, what is inside it, and (folded) what it is
// linked with. Plain DOM. Terms of code are explained in tooltips, not in the page.

import { KIND } from "./graph.js";
import { el, icon } from "./ui.js";

const LIMIT = 80;

function row(node, { sub = "", badge = null, onOpen, marked = false, guess = false }) {
  const leaf = !KIND[node.kind].container || !node.children.length;
  return el("div", { class: `lv-row k-${node.kind}${marked ? " marked" : ""}` },
    el("button", { class: "lv-open", dataset: { id: node.id }, title: KIND[node.kind].plain, onclick: () => onOpen(node.id) },
      el("span", { class: "kind-icon", html: icon(node.kind, 20) }),
      el("span", { class: "grow" },
        el("span", { class: `lv-name${KIND[node.kind].container ? "" : " mono"}`, text: node.name }),
        sub ? el("small", { text: sub }) : null),
      guess ? el("span", { class: "tag", text: "pravděpodobně", title: "Vazba je odhadnutá podle názvu, nemusí platit." }) : null,
      el("span", { class: "lv-kind", text: KIND[node.kind].one }),
      el("span", { class: "lv-do", text: leaf ? "Upravit" : "Otevřít" }),
      el("span", { class: "lv-go", html: icon("arrow", 14) })),
    badge);
}

function listOf(rows, empty) {
  const shown = rows.slice(0, LIMIT);
  return el("div", { class: "lv-list" },
    shown.length ? shown : el("p", { class: "muted lv-empty", text: empty }),
    rows.length > LIMIT ? el("p", { class: "muted lv-empty", text: `a dalších ${rows.length - LIMIT} – dají se najít hledáním nahoře` }) : null);
}

// model: { node, name, kindText, where, desc, note, problem, inside, actions: [element], marked: id | null,
//          parts: [{node, sub}], usedBy: [{node, sub, link}], uses: [{node, sub, link}], sides: boolean, canAdd: text | "",
//          extra: element shown between the card and the content | null }
// handlers: onOpen(id), onLink(link), onAdd()
export function renderLevel(host, model, handlers) {
  const { node } = model;
  const linked = (item) => row(item.node, {
    sub: item.sub,
    onOpen: handlers.onOpen,
    guess: item.link.guess,
    badge: el("button", { class: "lv-count", title: "Ukázat přesná místa v kódu", text: `${item.link.count}×`, onclick: () => handlers.onLink(item.link) }),
  });
  const add = model.canAdd ? el("button", { class: "btn", id: "lv-add", text: model.canAdd, onclick: handlers.onAdd }) : null;
  const here = el("section", { class: `lv-box lv-card k-${node.kind}` },
    el("div", { class: "kind-line", title: KIND[node.kind].plain }, el("span", { class: "kind-icon", html: icon(node.kind) }), model.kindText),
    el("h2", { text: model.name }),
    model.where ? el("div", { class: "ed-path", text: model.where }) : null,
    model.desc ? el("p", { class: "ed-desc", text: model.desc }) : null,
    model.note ? el("p", { class: "ed-note", text: model.note }) : null,
    model.problem ? el("p", { class: "warn-text", text: model.problem }) : null,
    el("div", { class: "info-actions" }, add, model.actions));
  const parts = model.parts.map((item) => row(item.node, { sub: item.sub, onOpen: handlers.onOpen, marked: item.node.id === model.marked }));
  const inside = el("section", { class: "lv-box" },
    el("header", { class: "lv-head" }, el("h3", { text: `Obsah (${parts.length})` }),
      model.inside ? el("p", { text: `Celkem ${model.inside}.` }) : null),
    listOf(parts, "Nic dalšího tu není."));
  const view = el("div", { class: "level" }, el("div", { class: "lv-column" }, here, model.extra || null, inside));
  if (model.sides) {
    const fold = (title, hint, rows, empty) => el("details", { class: "lv-box lv-fold" },
      el("summary", {}, el("strong", { text: `${title} (${rows.length})` }), el("span", { text: hint })),
      listOf(rows, empty));
    view.firstChild.append(
      fold("Kde se používá", "Změna se může projevit i tady.", model.usedBy.map(linked),
        "Žádná jiná část programu ji nepoužívá (nebo způsobem, který aplikace nepozná)."),
      fold("Co sama používá", "Na těchto částech závisí.", model.uses.map(linked), "Nic dalšího z programu nepoužívá."));
  }
  host.querySelector(".level")?.remove();
  host.prepend(view);
  const mark = view.querySelector(".lv-row.marked");
  // only the list scrolls (scrollIntoView would also move the page around it)
  if (mark) view.scrollTop = Math.max(0, mark.getBoundingClientRect().top - view.getBoundingClientRect().top - view.clientHeight / 2);
}
