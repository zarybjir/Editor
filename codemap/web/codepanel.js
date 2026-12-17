// The editing side of the screen: code of one part (or of a whole file), guided help and saving.

import { CodeEditor } from "./editor.js";
import { KIND, plural } from "./graph.js";
import { lineHelp, rules } from "./guide.js";
import { literalSource, literals } from "./highlight.js";
import { dialog, el, icon, toast } from "./ui.js";

const EXACT_CHECK = new Set(["python", "json", "xml"]);   // languages whose check finds real errors only

export class CodePanel {
  // app: {graph, go(id, options), source(path), save(payload), check(path, text), setNote(node), afterSave(...), onDirty()}
  constructor(host, app) {
    this.host = host;
    this.app = app;
    this.node = null;
    this.editor = null;
    this.tab = "values";
  }

  get dirty() {
    return !!this.editor && this.editor.dirty;
  }

  async open(node, options = {}) {
    const source = await this.app.source(node.path);
    this.node = node;
    this.source = source;
    this.fileLines = source.text.split("\n");
    this.whole = !!options.wholeFile || node.kind === "file";
    this.start = this.whole ? 1 : node.start;
    this.end = this.whole ? this.fileLines.length : Math.min(node.end, this.fileLines.length);
    const text = this.fileLines.slice(this.start - 1, this.end).join("\n");
    this.lang = node.lang === "html" && !this.whole ? "javascript" : node.lang;
    this.build(text);
    if (options.line) this.editor.revealLine(options.line);
    else if (this.whole && node.kind !== "file") this.editor.revealLine(node.start);
    this.app.onDirty();
  }

  build(text) {
    const node = this.node;
    const kind = KIND[node.kind];
    const isFile = node.kind === "file";
    const range = this.whole ? plural(this.fileLines.length, "line")
      : this.start === this.end ? `řádek ${this.start}` : `řádky ${this.start}–${this.end}`;
    this.saveButton = el("button", { class: "btn primary", text: "Uložit", title: "Uložit změny do souboru (Ctrl+S)", onclick: () => this.save(false) });
    this.checkButton = el("button", { class: "btn", text: "Zkontrolovat", title: "Zkontrolovat zápis bez uložení", onclick: () => this.check() });
    this.resetButton = el("button", { class: "btn", text: "Vrátit úpravy", title: "Zahodit neuložené úpravy", onclick: () => this.reset() });
    this.state = el("span", { class: "ed-state" });
    this.problemsBox = el("div", { class: "ed-problems" });
    this.codeHost = el("div", { class: "ed-code" });
    this.guideBody = el("div", { class: "guide-body" });
    const tabs = [["values", "Hodnoty"], ["line", "Řádek"], ["rules", "Pravidla"]].map(([key, label]) => el("button", {
      class: "tab", text: label, role: "tab", dataset: { tab: key }, onclick: () => this.showTab(key),
    }));
    this.tabsEl = el("div", { class: "tabs", role: "tablist" }, tabs);
    const scope = isFile ? null : el("button", {
      class: "btn quiet",
      text: this.whole ? "Jen tato část" : "Celý soubor",
      title: this.whole ? "Zobrazit jen kód této části" : "Zobrazit celý soubor, ve kterém tato část je",
      onclick: () => this.app.go(node.id, { wholeFile: !this.whole }),
    });
    this.host.replaceChildren(el("div", { class: "ed" },
      el("header", { class: "ed-head" },
        el("div", { class: `kind-line k-${node.kind}`, title: kind.plain }, el("span", { class: "kind-icon", html: icon(node.kind) }),
          `${this.whole && !isFile ? "Celý soubor" : kind.one}${node.langName ? ` · ${node.langName}` : ""}`),
        el("h2", { text: this.whole && !isFile ? node.path.split("/").pop() : node.signature && node.kind === "function" ? node.signature : node.name }),
        el("div", { class: "ed-path", text: `${node.path} · ${range}` }),
        node.desc && !this.whole ? el("p", { class: "ed-desc", text: node.desc }) : null,
        node.note && (isFile || !this.whole) ? el("p", { class: "ed-note", text: node.note }) : null),
      el("div", { class: "ed-bar" }, this.saveButton, this.checkButton, this.resetButton, this.state,
        el("span", { class: "spacer" }),
        isFile && this.app.canAdd(node) ? el("button", { class: "btn", id: "ed-add", text: "Nová funkce nebo hodnota", onclick: () => this.app.add(node) }) : null,
        scope,
        el("button", { class: "btn quiet", html: `${icon("note")}<span>Poznámka</span>`, title: "Vlastní poznámka k této části", onclick: () => this.app.setNote(node) })),
      this.problemsBox,
      this.codeHost,
      el("section", { class: "guide" }, this.tabsEl, this.guideBody)));
    this.editor = new CodeEditor(this.codeHost, {
      lang: this.lang,
      firstLine: this.start,
      text,
      onChange: () => this.changed(),
      onCursor: (line) => this.cursor(line),
      onSave: () => this.save(false),
    });
    this.showTab(this.tab);
    this.changed(true);
  }

  changed(first = false) {
    const dirty = this.dirty;
    this.saveButton.disabled = !dirty;
    this.resetButton.disabled = !dirty;
    this.state.textContent = dirty ? "Neuložené úpravy" : first ? "" : this.state.textContent;
    this.state.className = `ed-state${dirty ? " dirty" : ""}`;
    if (!first) this.problemsBox.replaceChildren();
    if (this.tab === "values") this.refreshValues();
    this.app.onDirty();
  }

  reset() {
    this.editor.setText(this.editor.original);
    this.state.textContent = "";
    this.valueKey = "";
    this.refreshValues();
  }

  // --- guide

  showTab(key) {
    this.tab = key;
    for (const button of this.tabsEl.children) {
      button.classList.toggle("active", button.dataset.tab === key);
      button.setAttribute("aria-selected", button.dataset.tab === key ? "true" : "false");
    }
    this.valueKey = "";
    if (key === "values") this.refreshValues();
    else if (key === "line") this.cursor(this.editor.cursorLine());
    else this.guideBody.replaceChildren(el("ul", { class: "rules" }, rules(this.lang).map((text) => el("li", { text }))));
  }

  refreshValues() {
    if (this.tab !== "values" || !this.editor) return;
    const found = literals(this.editor.value, this.editor.tokens, this.start).slice(0, 250);
    const key = found.map((item) => `${item.kind}:${item.line}`).join("|");
    if (key === this.valueKey && this.valueRows) {
      found.forEach((item, index) => {
        const row = this.valueRows[index];
        row.item = item;
        if (document.activeElement !== row.field && row.field.value !== item.value) row.field.value = item.value;
      });
      return;
    }
    this.valueKey = key;
    this.valueRows = [];
    if (!found.length) {
      this.guideBody.replaceChildren(el("p", { class: "muted", text: "V této části nejsou žádné texty, čísla ani přepínače ano/ne." }));
      return;
    }
    const list = el("div", { class: "values" });
    for (const item of found) {
      const row = { item };
      let field;
      if (item.kind === "bool") {
        field = el("select", { class: "val-field" }, item.options.map((option) => el("option", { value: option, text: option })));
        field.value = item.value;
      } else {
        field = el("input", { class: `val-field ${item.kind}`, type: "text", value: item.value, spellcheck: "false",
          inputmode: item.kind === "number" ? "decimal" : null });
      }
      row.field = field;
      const apply = () => {
        const sourceText = literalSource(row.item, field.value);
        field.classList.toggle("invalid", sourceText === null);
        if (sourceText === null) return;
        this.editor.replaceRange(row.item.start, row.item.end, sourceText);
      };
      field.addEventListener(item.kind === "bool" ? "change" : "input", apply);
      field.addEventListener("focus", () => this.editor.revealLine(row.item.line));
      const kindText = item.kind === "text" ? "text" : item.kind === "number" ? "číslo" : "ano/ne";
      list.append(el("label", { class: "val-row" },
        el("button", { class: "val-line", type: "button", text: `ř. ${item.line}`, title: "Ukázat řádek v kódu", onclick: () => this.editor.revealLine(row.item.line, true) }),
        el("span", { class: "val-label", title: item.label || "" }, item.label || el("span", { class: "muted", text: kindText })),
        field,
        item.template ? el("span", { class: "val-hint", title: "Text obsahuje vložené hodnoty ve složených závorkách nebo se znakem $. Ty je potřeba zachovat.", text: "{ }" }) : null));
      this.valueRows.push(row);
    }
    this.guideBody.replaceChildren(
      el("p", { class: "guide-lead", text: "Texty a čísla z kódu. Změna v poli se hned promítne do kódu; uloží se až tlačítkem Uložit." }),
      list);
  }

  cursor(lineIndex) {
    if (this.tab !== "line" || !this.editor) return;
    const lines = this.editor.value.split("\n");
    const text = lines[lineIndex] || "";
    const help = lineHelp(text, this.lang);
    const fileLine = this.start + lineIndex;
    const parts = [
      el("div", { class: "line-head" }, el("span", { class: "line-no", text: `Řádek ${fileLine}` }), el("strong", { text: help.title })),
      el("p", { text: help.text }),
    ];
    if (this.dirty) {
      parts.push(el("p", { class: "muted", text: "Odkazy na další části se po úpravách zobrazí až po uložení." }));
    } else {
      const graph = this.app.graph();
      const owner = graph.nodeAtLine(this.node.path, fileLine);
      const targets = new Map();
      if (owner) {
        for (const inner of graph.subtree(owner)) {
          for (const edge of inner.out) if (edge.lines.includes(fileLine)) targets.set(edge.to, edge);
        }
      }
      if (targets.size) {
        parts.push(el("div", { class: "line-links" }, el("span", { class: "muted", text: "Na tomto řádku se používá:" }),
          [...targets.keys()].map((target) => el("button", {
            class: `chip k-${target.kind}`, title: `${KIND[target.kind].one} · ${graph.place(target)}`,
            onclick: () => this.app.go(target.id),
          }, el("span", { html: icon(target.kind, 14) }), target.name))));
      }
    }
    this.guideBody.replaceChildren(...parts);
  }

  // --- checking and saving

  fullText() {
    return [...this.fileLines.slice(0, this.start - 1), ...this.editor.value.split("\n"), ...this.fileLines.slice(this.end)].join("\n");
  }

  showProblems(problems, canForce) {
    this.editor.setProblems(problems);
    const rows = problems.map((problem) => el("button", {
      class: `problem ${problem.severity}`,
      onclick: () => this.editor.revealLine(problem.line, true),
    },
    el("span", { class: "problem-line", text: `Řádek ${problem.line}` }),
    el("span", { class: "problem-text" }, problem.message, problem.detail ? el("small", { text: problem.detail }) : null)));
    const onlyWarnings = problems.every((problem) => problem.severity === "warning");
    const lead = onlyWarnings ? "Úprava je zapsaná správně, ale změnila by něco, na co navazuje jiný kód:"
      : "Soubor zatím nejde uložit. Kontrola našla chybu v zápisu:";
    const force = canForce ? el("button", {
      class: "btn", text: "Uložit i tak", onclick: () => this.save(true),
    }) : null;
    this.problemsBox.replaceChildren(el("div", { class: `problems ${onlyWarnings ? "warning" : "error"}` },
      el("p", { class: "problems-lead", text: lead }), rows, force ? el("div", { class: "problems-foot" }, force) : null));
    if (problems.length) this.editor.revealLine(problems[0].line);
  }

  canForce(problems) {
    return problems.every((problem) => problem.severity === "warning") || !EXACT_CHECK.has(this.source.lang);
  }

  async check() {
    try {
      const result = await this.app.check(this.node.path, this.fullText());
      if (result.problems.length) {
        this.showProblems(result.problems, false);
      } else {
        this.editor.setProblems([]);
        this.problemsBox.replaceChildren(el("div", { class: "problems ok" }, el("p", { class: "problems-lead", text: EXACT_CHECK.has(this.source.lang)
          ? "Kontrola nenašla žádnou chybu v zápisu."
          : "Závorky a uvozovky jsou v pořádku. U tohoto typu souboru se kontroluje jen to." })));
      }
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async save(force) {
    if (!this.dirty) return;
    this.saveButton.disabled = true;
    try {
      const label = this.whole ? "Celý soubor" : `${KIND[this.node.kind].one} ${this.node.name}`;
      const result = await this.app.save({
        path: this.node.path, start: this.start, end: this.end, text: this.editor.value, digest: this.source.digest, force, label,
      });
      if (result.conflict) {
        const reload = await dialog({
          title: "Soubor se mezitím změnil",
          body: result.message,
          actions: [{ label: "Nechat úpravy v editoru", value: false }, { label: "Načíst soubor znovu", value: true, kind: "primary" }],
        });
        if (reload) await this.app.afterSave(null, this.node, this.whole);
        return;
      }
      if (!result.ok) {
        this.showProblems(result.problems, this.canForce(result.problems));
        return;
      }
      await this.app.afterSave(result, this.node, this.whole);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      if (this.saveButton.isConnected) this.saveButton.disabled = !this.dirty;
    }
  }
}
