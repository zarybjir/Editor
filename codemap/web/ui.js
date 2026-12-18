// Small building blocks of the interface: elements, icons, dialogs, short messages.

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "html") node.innerHTML = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "dataset") Object.assign(node.dataset, value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

const PATHS = {
  project: '<path d="M2.5 6.5 8 2.5l5.5 4v7h-11z"/><path d="M6.5 13.5v-4h3v4"/>',
  folder: '<path d="M1.5 4.5v8h13v-7H8L6.5 3.5h-5z"/>',
  file: '<path d="M4 1.5h5l3 3v10H4z"/><path d="M9 1.5v3h3"/>',
  section: '<path d="M2.5 3.5h11M2.5 8h11M2.5 12.5h11"/>',
  class: '<rect x="2.5" y="2.5" width="11" height="11" rx="2"/><path d="M2.5 6.5h11"/>',
  function: '<path d="M6 3.5 2.5 8 6 12.5M10 3.5 13.5 8 10 12.5"/>',
  value: '<path d="M3 5.5h10M3 10.5h10"/><circle cx="6" cy="5.5" r="1.6" fill="currentColor"/>'
    + '<circle cx="10.5" cy="10.5" r="1.6" fill="currentColor"/>',
  code: '<path d="M3 4h10M3 8h7M3 12h9"/>',
  search: '<circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/>',
  up: '<path d="M8 13V3M3.5 7.5 8 3l4.5 4.5"/>',
  changes: '<path d="M3 4.5h7m0 0L7.5 2M10 4.5 7.5 7M13 11.5H6m0 0L8.5 9M6 11.5 8.5 14"/>',
  history: '<circle cx="8" cy="8" r="5.5"/><path d="M8 5v3.2l2 1.3"/>',
  help: '<circle cx="8" cy="8" r="5.5"/><path d="M6.3 6.3a1.8 1.8 0 1 1 2.5 1.7c-.6.3-.8.7-.8 1.3M8 11.4v.2"/>',
  power: '<path d="M8 2v5.5"/><path d="M4.6 4.2a5 5 0 1 0 6.8 0"/>',
  plus: '<path d="M8 3.5v9M3.5 8h9"/>',
  minus: '<path d="M3.5 8h9"/>',
  fit: '<path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10"/>',
  note: '<path d="M3 2.5h10v8l-3 3H3z"/><path d="M13 10.5h-3v3"/>',
  close: '<path d="m4 4 8 8M12 4l-8 8"/>',
  arrow: '<path d="M3 8h10M9 4l4 4-4 4"/>',
  theme: '<path d="M13 9.5A5.5 5.5 0 1 1 6.5 3 4.5 4.5 0 0 0 13 9.5z"/>',
};

export function icon(name, size = 16) {
  return `<svg class="icon" viewBox="0 0 16 16" width="${size}" height="${size}" fill="none" stroke="currentColor" `
    + `stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PATHS[name] || ""}</svg>`;
}

export function iconEl(name, size = 16) {
  return el("span", { class: "icon-wrap", html: icon(name, size) });
}

let toastTimer = 0;

export function toast(message, kind = "info") {
  const host = document.getElementById("toast");
  host.textContent = message;
  host.className = `toast show ${kind}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { host.className = "toast"; }, kind === "error" ? 9000 : 3500);
}

// A modal window. actions: [{label, value, kind: "primary" | "danger" | ""}], -> Promise(value | null)
export function dialog({ title, body, actions = [], wide = false, onOpen = null }) {
  return new Promise((resolve) => {
    const close = (value) => {
      document.removeEventListener("keydown", onKey, true);
      back.remove();
      resolve(value);
    };
    const onKey = (event) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        close(null);
      }
    };
    const buttons = actions.map((action) => el("button", {
      class: `btn ${action.kind || ""}`,
      text: action.label,
      onclick: () => close(action.value),
    }));
    const content = el("div", { class: "dlg-body" }, typeof body === "string" ? el("p", { text: body }) : body);
    const box = el("div", { class: `dlg ${wide ? "wide" : ""}`, role: "dialog", "aria-modal": "true", "aria-label": title },
      el("header", { class: "dlg-head" },
        el("h2", { text: title }),
        el("button", { class: "icon-btn", title: "Zavřít", "aria-label": "Zavřít", html: icon("close"), onclick: () => close(null) })),
      content,
      buttons.length ? el("footer", { class: "dlg-foot" }, buttons) : null);
    const back = el("div", { class: "dlg-back", onmousedown: (event) => { if (event.target === back) close(null); } }, box);
    document.body.append(back);
    document.addEventListener("keydown", onKey, true);
    const first = box.querySelector(".btn.primary") || box.querySelector("input, textarea, button.btn");
    if (first) first.focus();
    if (onOpen) onOpen({ close, box, content });
  });
}

export function confirmDialog(title, text, yes, kind = "primary") {
  return dialog({ title, body: text, actions: [{ label: "Zrušit", value: false }, { label: yes, value: true, kind }] });
}

export function formatTime(seconds) {
  const date = new Date(seconds * 1000);
  const pad = (value) => String(value).padStart(2, "0");
  const day = `${date.getDate()}. ${date.getMonth() + 1}. ${date.getFullYear()}`;
  const today = new Date();
  const sameDay = date.toDateString() === today.toDateString();
  return `${sameDay ? "dnes" : day} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

// Rows of a comparison (from the server) as a table of lines. A row with "mark": [start, end] has that part
// of its text marked: the characters that differ from the paired row.
export function diffView(rows) {
  if (!rows.length) return el("p", { class: "muted", text: "Beze změny." });
  const table = el("div", { class: "diff" });
  for (const row of rows) {
    if (row.kind === "gap") {
      table.append(el("div", { class: "diff-row gap" }, el("span", { class: "diff-no" }), el("span", { class: "diff-no" }),
        el("span", { class: "diff-text", text: "⋯" })));
      continue;
    }
    const sign = row.kind === "add" ? "+" : row.kind === "del" ? "−" : " ";
    const text = row.mark && row.mark[1] > row.mark[0]
      ? [row.text.slice(0, row.mark[0]), el("mark", { text: row.text.slice(row.mark[0], row.mark[1]) }), row.text.slice(row.mark[1])]
      : [row.text];
    table.append(el("div", { class: `diff-row ${row.kind}` },
      el("span", { class: "diff-no", text: row.old || "" }),
      el("span", { class: "diff-no", text: row.new || "" }),
      el("span", { class: "diff-text" }, `${sign} `, text)));
  }
  return table;
}
