// One level of the project as three lists, read from the left: who uses the chosen part, the chosen
// part with what it contains, and what the chosen part uses. Plain DOM, no drawing.

import { KIND } from "./graph.js";
import { el, icon } from "./ui.js";

const LIMIT = 60;

function row(node, { sub = "", badge = null, onOpen, marked = false, guess = false }) {
  return el("div", { class: `lv-row k-${node.kind}${marked ? " marked" : ""}` },
    el("button", { class: "lv-open", dataset: { id: node.id }, title: `${KIND[node.kind].one}: ${node.name}`, onclick: () => onOpen(node.id) },
      el("span", { class: "kind-icon", html: icon(node.kind, 18) }),
      el("span", { class: "grow" },
        el("span", { class: `lv-name${KIND[node.kind].container || node.kind === "file" ? "" : " mono"}`, text: node.name }),
        sub ? el("small", { text: sub }) : null),
      guess ? el("span", { class: "tag", text: "pravděpodobně", title: "Vazba je odhadnutá podle názvu, nemusí platit." }) : null,
      el("span", { class: "lv-kind", text: KIND[node.kind].one }),
      el("span", { class: "lv-go", html: icon("arrow", 14) })),
    badge);
}

function column(title, hint, rows, empty, extra = "") {
  const shown = rows.slice(0, LIMIT);
  return el("section", { class: `lv-col ${extra}` },
    el("header", { class: "lv-head" }, el("h3", { text: `${title} (${rows.length})` }), el("p", { text: hint })),
    el("div", { class: "lv-list" },
      shown.length ? shown : el("p", { class: "muted lv-empty", text: empty }),
      rows.length > LIMIT ? el("p", { class: "muted lv-empty", text: `a dalších ${rows.length - LIMIT} – dají se najít hledáním nahoře` }) : null));
}

// model: { node, name, where, desc, note, problem, inside, actions: [element], marked: id | null,
//          parts: [{node, sub}], usedBy: [{node, sub, link}], uses: [{node, sub, link}], sides: boolean }
// handlers: onOpen(id), onLink(link)
export function renderLevel(host, model, handlers) {
  const { node } = model;
  const linked = (item) => row(item.node, {
    sub: item.sub,
    onOpen: handlers.onOpen,
    guess: item.link.guess,
    badge: el("button", { class: "lv-count", title: "Ukázat konkrétní místa v kódu", text: `${item.link.count}×`, onclick: () => handlers.onLink(item.link) }),
  });
  const card = el("div", { class: `lv-card k-${node.kind}` },
    el("div", { class: "kind-line" }, el("span", { class: "kind-icon", html: icon(node.kind) }), model.kindText),
    el("h2", { text: model.name }),
    model.where ? el("div", { class: "ed-path", text: model.where }) : null,
    model.desc ? el("p", { class: "ed-desc", text: model.desc }) : null,
    model.note ? el("p", { class: "ed-note", text: model.note }) : null,
    model.problem ? el("p", { class: "warn-text", text: model.problem }) : null,
    model.inside ? el("p", { class: "muted", text: `Obsahuje: ${model.inside}.` }) : null,
    el("div", { class: "info-actions" }, model.actions));
  const parts = model.parts.map((item) => row(item.node, { sub: item.sub, onOpen: handlers.onOpen, marked: item.node.id === model.marked }));
  const middle = el("section", { class: "lv-col lv-main" }, card,
    el("header", { class: "lv-head" }, el("h3", { text: `Obsahuje (${parts.length})` }),
      el("p", { text: "Kliknutím se přejde dovnitř; u funkce nebo hodnoty se otevře její kód." })),
    el("div", { class: "lv-list" }, parts.length ? parts : el("p", { class: "muted lv-empty", text: "Nic dalšího neobsahuje." })));
  const view = el("div", { class: `level${model.sides ? "" : " alone"}` });
  if (model.sides) {
    view.append(
      column("Kdo ji používá", "Změna vybrané části se může projevit tady.", model.usedBy.map(linked),
        "Žádná jiná část projektu ji nepoužívá (nebo způsobem, který mapa nepozná).", "lv-side"),
      el("div", { class: "lv-arrow", html: icon("arrow", 22), title: "používá" }),
      middle,
      el("div", { class: "lv-arrow", html: icon("arrow", 22), title: "používá" }),
      column("Co používá", "Na těchto částech vybraná část závisí.", model.uses.map(linked), "Nic dalšího z projektu nepoužívá.", "lv-side"));
  } else {
    view.append(middle);
  }
  host.querySelector(".level")?.remove();
  host.prepend(view);
  const mark = view.querySelector(".lv-row.marked");
  if (mark) mark.scrollIntoView({ block: "nearest" });
}
