// The screen with code: the code of one part (or of a whole file) on the left; on the right its values as
// form fields, what the line under the cursor is, and the parts it is linked with. Under the buttons the
// editor says what the edit is and what was checked.

import { CodeEditor } from "./editor.js";
import { KIND, atPlaces, plural } from "./graph.js";
import { lineHelp } from "./guide.js";
import { literalSource, literals } from "./highlight.js";
import { dialog, el, formatTime, icon, toast } from "./ui.js";

const EXACT_CHECK = new Set(["python", "json", "xml"]);   // languages whose check finds real errors only
const ASSESS_DELAY = 450;
const ROW_LIMIT = 800;

// What a value is in the code: [label, explanation of the term]
export const ROLE = {
  key: ["klíč", "Klíč – text, podle kterého se dvě místa v kódu poznají. Na obou musí být stejný."],
  lookup: ["text, který kód hledá", "Kód tento text s něčím porovnává nebo podle něj vyhledává. Po změně ho nenajde."],
  default: ["výchozí hodnota", "Výchozí hodnota – použije se tam, kde není zadaná jiná."],
  value: ["hodnota", "Hodnota uložená pod názvem vlevo."],
  named: ["pojmenovaný údaj", "Údaj předaný pod svým názvem."],
  item: ["položka", "Položka seznamu nebo slovníku."],
  arg: ["vstup", "Vstup předaný jiné části kódu; záleží na pořadí."],
  result: ["výsledek", "Hodnota, kterou funkce vrací."],
  doc: ["popis", "Popis pro lidi. Na chování programu nemá vliv."],
};

function quoted(text, limit = 70) {
  const value = String(text);
  return `„${value.length > limit ? `${value.slice(0, limit - 1)}…` : value}“`;
}

export class CodePanel {
  // app: {graph(), go(id, options), source(path), post(route, payload), setNote(node), canAdd(node), add(node),
  //       afterSave(result, node, whole, view), onDirty(), showLink(link), around(node), brief(node, line, context),
  //       testsBlock(nodeId), restore(historyId, node)}
  constructor(host, app) {
    this.host = host;
    this.app = app;
    this.node = null;
    this.editor = null;
    this.tab = "values";
    this.facts = new Map();
    this.containers = [];
  }

  get dirty() {
    return !!this.editor && this.editor.dirty;
  }

  async open(node, options = {}) {
    // two openings can overlap (a quick move elsewhere while a file is being read): the later one wins
    const run = (this.openRun = (this.openRun || 0) + 1);
    const source = await this.app.source(node.path);
    if (run !== this.openRun) return;
    this.node = node;
    this.source = source;
    this.fileLines = source.text.split("\n");
    this.whole = !!options.wholeFile || node.kind === "file";
    this.start = this.whole ? 1 : node.start;
    this.end = this.whole ? this.fileLines.length : Math.min(node.end, this.fileLines.length);
    const text = this.fileLines.slice(this.start - 1, this.end).join("\n");
    this.lang = node.lang === "html" && !this.whole ? "javascript" : node.lang;
    this.receipt = options.receipt || null;
    this.assessment = null;
    this.refused = null;
    this.facts = new Map();
    this.containers = [];
    this.factsReady = false;
    this.focusLine = options.line || 0;
    this.build(text);
    if (options.line) this.editor.revealLine(options.line);
    else if (this.whole && node.kind !== "file") this.editor.revealLine(node.start);
    if (options.scroll !== undefined && options.scroll !== null) this.editor.root.scrollTop = options.scroll;
    this.app.onDirty();
    this.loadFacts();
  }

  // Where the user is, so that the same place can be shown again after saving.
  view() {
    return { line: this.start + this.editor.cursorLine(), scroll: this.editor.root.scrollTop };
  }

  build(text) {
    const node = this.node;
    const kind = KIND[node.kind];
    const isFile = node.kind === "file";
    const range = this.whole ? plural(this.fileLines.length, "line")
      : this.start === this.end ? `řádek ${this.start}` : `řádky ${this.start}–${this.end}`;
    this.saveButton = el("button", { class: "btn primary", text: "Uložit", title: "Uložit změny do souboru (Ctrl+S)", onclick: () => this.save(false) });
    this.resetButton = el("button", { class: "btn", text: "Vrátit úpravy", title: "Zahodit neuložené úpravy", onclick: () => this.reset() });
    this.state = el("span", { class: "ed-state" });
    this.statusBox = el("div", { class: "ed-status", "aria-live": "polite" });
    this.codeHost = el("div", { class: "ed-code" });
    this.guideBody = el("div", { class: "guide-body" });
    this.guideBody.addEventListener("focusout", () => setTimeout(() => {
      if (this.factsStale && this.tab === "values" && !this.guideBody.contains(document.activeElement)) this.refreshValues();
    }, 0));
    const around = this.app.around(node);
    this.aroundData = around;
    const tabs = [["values", "Hodnoty", "Texty a čísla zapsané v kódu této části."],
      ["line", "Řádek", "Co je řádek, na kterém stojí kurzor."],
      ["around", `Okolí (${around.usedBy.length + around.uses.length})`, "Kde se tato část používá a co sama používá."],
    ].map(([key, label, title]) => el("button", {
      class: "tab", text: label, title, role: "tab", dataset: { tab: key }, onclick: () => this.showTab(key),
    }));
    this.tabsEl = el("div", { class: "tabs", role: "tablist" }, tabs);
    const scope = isFile ? null : el("button", {
      class: "btn quiet",
      text: this.whole ? "Jen tato část" : "Celý soubor",
      title: this.whole ? "Zobrazit jen kód této části" : "Zobrazit celý soubor, ve kterém tato část je",
      onclick: () => this.app.go(node.id, { wholeFile: !this.whole }),
    });
    const title = this.whole && !isFile ? node.path.split("/").pop() : node.signature && node.kind === "function" ? node.signature : node.name;
    this.host.replaceChildren(el("div", { class: "ed" },
      el("div", { class: "ed-main" },
        el("header", { class: "ed-head" },
          el("div", { class: `kind-line k-${node.kind}`, title: kind.plain }, el("span", { class: "kind-icon", html: icon(node.kind) }),
            `${this.whole && !isFile ? "Celý soubor" : kind.one}${node.langName ? ` · ${node.langName}` : ""}`),
          el("h2", { text: title }),
          el("div", { class: "ed-path", text: `${node.path} · ${range}` }),
          node.note && (isFile || !this.whole) ? el("p", { class: "ed-note", text: node.note }) : null,
          node.desc && !this.whole ? el("p", { class: "ed-desc", text: node.desc }) : null),
        el("div", { class: "ed-bar" }, this.saveButton, this.resetButton, this.state,
          el("span", { class: "spacer" }),
          el("button", { class: "btn quiet", id: "ed-brief", text: "Zadání pro asistenta", title: "Připraví text s popisem místa pro AI asistenta nebo programátora", onclick: () => this.brief() }),
          isFile && this.app.canAdd(node) ? el("button", { class: "btn quiet", id: "ed-add", text: "Nová funkce nebo hodnota", onclick: () => this.app.add(node) }) : null,
          scope,
          el("button", { class: "btn quiet", html: `${icon("note")}<span>Poznámka</span>`, title: "Vlastní poznámka k této části", onclick: () => this.app.setNote(node) })),
        this.statusBox,
        this.codeHost),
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
    this.state.textContent = dirty ? "Neuložené úpravy" : "";
    this.state.className = `ed-state${dirty ? " dirty" : ""}`;
    if (!first) {
      this.refused = null;
      if (dirty) this.receipt = null;
      this.scheduleAssess();
    }
    this.renderStatus();
    if (this.tab === "values") this.refreshValues();
    this.app.onDirty();
  }

  reset() {
    this.editor.setText(this.editor.original);
    this.valueKey = "";
    this.assessment = null;
    this.renderStatus();
    this.refreshValues();
  }

  payload() {
    return { path: this.node.path, start: this.start, end: this.end, text: this.editor.value, digest: this.source.digest };
  }

  // --- what the edit is (asked from the server a moment after the last key)

  scheduleAssess() {
    clearTimeout(this.assessTimer);
    const run = (this.assessRun = (this.assessRun || 0) + 1);
    if (!this.dirty) {
      this.assessment = null;
      this.loadFacts();
      return;
    }
    this.assessTimer = setTimeout(async () => {
      const editor = this.editor;
      try {
        const [assessment, values] = await Promise.all([
          this.app.post("assess", this.payload()),
          this.app.post("values", this.payload()),
        ]);
        if (run !== this.assessRun || editor !== this.editor) return;
        this.assessment = assessment;
        if (values.ok) this.setFacts(values);
        this.renderStatus();
      } catch (error) { /* the edit can still be saved; saving reports what is wrong */ }
    }, ASSESS_DELAY);
  }

  async loadFacts() {
    const editor = this.editor;
    try {
      const values = await this.app.post("values", { path: this.node.path, start: this.start, end: this.end });
      if (editor !== this.editor) return;
      this.factsReady = true;
      if (values.ok && !this.dirty) this.setFacts(values);
      else if (this.tab === "values") this.refreshValues();
    } catch (error) {
      // the plain list of values is shown
      if (editor !== this.editor) return;
      this.factsReady = true;
      if (this.tab === "values") this.refreshValues();
    }
  }

  setFacts(values) {
    this.facts = new Map(values.literals.map((item) => [`${item.line}:${item.col}`, item]));
    this.containers = values.containers || [];
    this.factsStale = true;
    if (this.tab === "values") this.refreshValues();
  }

  // --- the box under the buttons

  placeRow(place, checkable, again = false) {
    const role = ROLE[place.role];
    const named = place.name && place.name.length <= 40 ? ` ${place.name}` : "";
    const group = place.group && place.group !== place.name && /^[\w.]+$/.test(place.group) ? ` v ${place.group}` : "";
    const where = `${place.path} · ř. ${place.line}${again ? " (další výskyt na řádku)" : ""}${place.part ? ` · ${place.part}` : ""}${role ? ` · ${role[0]}${named}${group}` : ""}`;
    const text = [el("code", { text: place.code }), el("small", { text: where }),
      place.linked ? el("small", { class: "place-linked", text: `Souvisí: ${place.linked}.` }) : null];
    if (!checkable) {
      return el("div", { class: "place" }, el("button", {
        class: "place-open", type: "button", title: "Otevřít místo v kódu",
        onclick: () => this.app.go(place.node || place.path, { line: place.line, wholeFile: !place.leaf }),
      }, text));
    }
    // while an edit waits for its confirmation the place is shown here: leaving would discard the edit
    const around = (place.context || []).length > 1 ? el("details", { class: "place-around" },
      el("summary", { text: "okolní řádky" }),
      el("pre", {}, place.context.map((row) => el("span", { class: row.line === place.line ? "here" : "", text: `${String(row.line).padStart(4)}  ${row.text}\n` })))) : null;
    if (place.test) return el("div", { class: "place plain" }, el("div", { class: "place-open" }, text, around));
    const box = el("input", { type: "checkbox", "aria-label": "Změnit i zde", disabled: !place.replaceable });
    box.dataset.path = place.path;
    box.dataset.line = place.line;
    box.dataset.col = place.col;
    return el("div", { class: "place" },
      el("label", { class: "place-pick", title: place.replaceable ? "Změnit text i na tomto místě" : "Tento zápis aplikace sama přepsat neumí." }, box),
      el("div", { class: "place-open" }, text, around));
  }

  placeRows(places, checkable) {
    return places.map((place, index) => this.placeRow(place, checkable,
      index > 0 && places[index - 1].path === place.path && places[index - 1].line === place.line));
  }

  twinBlock(twin, checkable) {
    if (twin.skipped) return el("p", { class: "fact muted", text: `Změněných textů je víc; pro dalších ${twin.skipped} nejsou ostatní místa vypsaná.` });
    const program = twin.places.filter((place) => !place.test);
    const tests = twin.places.filter((place) => place.test);
    if (!twin.places.length) {
      return el("p", { class: "fact", text: `Text ${quoted(twin.old, 40)} se jinde v kódu nepoužívá.` });
    }
    const sought = program.filter((place) => place.linked || place.role === "key" || place.role === "lookup");
    const lead = `Text ${quoted(twin.old, 40)} je v kódu ještě na ${atPlaces(twin.places.length)}`
      + `${sought.length ? `; ${sought.length} z nich s tímto místem ${sought.length === 1 ? "souvisí" : "souvisejí"} (důvod je u řádku). Po změně jen tady si přestanou odpovídat` : ""}.`;
    const groups = [];
    if (program.length) groups.push(el("div", { class: "place-list" }, this.placeRows(program, checkable)));
    if (tests.length) {
      groups.push(el("details", { class: "place-fold" },
        el("summary", { text: `Testy (${tests.length}) – kód, který hlídá, že program dává stále stejné výsledky. Starý text v nich zůstane; test, který ho čeká, potom neprojde a jeho úprava je práce pro asistenta.` }),
        el("div", { class: "place-list" }, this.placeRows(tests, checkable))));
    }
    return el("details", { class: `twin${sought.length ? " sought" : ""}`, open: sought.length > 0 || checkable },
      el("summary", { text: lead }),
      checkable ? el("p", { class: "muted", text: "Zaškrtnutá místa se změní zároveň. Stejný text může jinde znamenat něco jiného (jiný sloupec, jiný stav); u řádků bez důvodu to aplikace nepozná." }) : null,
      groups);
  }

  renderStatus() {
    if (!this.statusBox) return;
    const parts = [];
    if (this.refused) {
      parts.push(this.refusedBox());
    } else if (this.dirty && this.assessment) {
      const data = this.assessment;
      if (data.problems.length) {
        const first = data.problems[0];
        parts.push(el("div", { class: "note pending" },
          el("p", {}, el("strong", { text: `Zápis není úplný (ř. ${first.line}): ` }), first.message)));
      } else {
        const rows = [el("p", { class: "fact lead", text: data.change.sentence })];
        for (const twin of data.twins) rows.push(this.twinBlock(twin, false));
        if (data.change.inside) rows.push(el("p", { class: "fact", text: data.change.inside }));
        for (const trap of data.traps) rows.push(el("p", { class: "fact warn", text: `ř. ${trap.line}: ${trap.message}` }));
        if (data.change.kind === "structure") rows.push(this.handover());
        const warn = data.traps.length || data.twins.some((twin) => twin.places.some((place) => !place.test && (place.linked || place.role === "key" || place.role === "lookup")));
        parts.push(el("div", { class: `note${warn ? " warning" : ""}` }, rows));
      }
    } else if (!this.dirty && this.receipt) {
      parts.push(this.receiptBox());
    }
    this.statusBox.replaceChildren(...parts);
  }

  handover() {
    return el("p", { class: "fact" }, "U změny kódu aplikace ověří zápis a to, že se program načte. Jestli kód dělá, co má, ukážou testy a vyzkoušení v programu. ",
      el("button", { class: "linkish", type: "button", text: "Zadání pro asistenta", onclick: () => this.brief() }));
  }

  receiptBox() {
    const data = this.receipt;
    const rows = [el("p", { class: "fact lead" }, el("strong", { text: `Uloženo ${formatTime(data.time).replace("dnes ", "")}. ` }), data.change ? data.change.sentence : "")];
    for (const twin of data.twins || []) rows.push(this.twinBlock(twin, false));
    if (data.also) rows.push(el("p", { class: "fact", text: `Zároveň změněno na dalších místech: ${data.also}.` }));
    const load = data.load;
    if (load && (load.status === "ok" || load.status === "failed")) {
      // the sentence comes from the check itself: it names files that did not load and files it does not cover
      const partial = load.status === "failed" || load.unverified.length || load.missing.length;
      rows.push(el("p", { class: `fact${load.status === "failed" ? " warn" : partial ? " muted" : ""}`, text: `Načtení programu: ${load.summary}` }));
      if (load.status === "ok" && load.unverified.length) {
        rows.push(el("p", { class: "fact muted", text: `O změněném souboru kontrola načtení nic neříká (${load.unverified.join(", ")}).` }));
      }
    } else if (load && load.reason) {
      rows.push(el("p", { class: "fact muted", text: load.reason }));
    }
    if (data.change && data.change.kind === "structure") rows.push(this.handover());
    if (data.runs) rows.push(el("p", { class: "fact", text: "Změna se projeví po novém spuštění programu. Kolegové ji dostanou po odeslání (Změny)." }));
    const actions = el("div", { class: "note-actions" },
      data.history ? el("button", { class: "btn", text: "Vrátit toto uložení", onclick: () => this.app.restore(data.history, this.node) }) : null);
    const tests = this.app.testsBlock(this.node.id);
    return el("div", { class: `note saved${load && load.status === "failed" ? " warning" : ""}` }, rows, tests, actions);
  }

  refusedBox() {
    const { problems, twins, canForce } = this.refused;
    const onlyWarnings = problems.every((problem) => problem.severity === "warning");
    const rows = problems.map((problem) => el("button", {
      class: `problem ${problem.severity}`, type: "button",
      onclick: () => this.editor.revealLine(problem.line, true),
    },
    el("span", { class: "problem-line", text: `Řádek ${problem.line}` }),
    el("span", { class: "problem-text" }, problem.message,
      problem.detail ? el("small", { title: "Původní hlášení jazyka", text: problem.detail }) : null)));
    const blocks = (twins || []).filter((twin) => twin.places.length).map((twin) => this.twinBlock(twin, true));
    const lead = !onlyWarnings ? "Soubor nejde uložit, v zápisu je chyba:"
      : blocks.length ? "Zápis je v pořádku, ale změna zasahuje do něčeho, na co navazuje jiný kód:"
        : "Zápis je v pořádku. Před uložením ke zvážení:";
    const picked = () => [...this.statusBox.querySelectorAll(".place input:checked")]
      .map((box) => ({ path: box.dataset.path, line: Number(box.dataset.line), col: Number(box.dataset.col) }));
    const also = el("button", { class: "btn primary", text: "Uložit a změnit i označená místa", disabled: true, hidden: !blocks.length,
      title: "Nejdřív zaškrtnout místa, která se mají změnit zároveň", onclick: () => this.save(true, picked()) });
    const force = canForce ? el("button", { class: "btn", text: blocks.length ? "Uložit jen tady" : "Uložit i tak", onclick: () => this.save(true) }) : null;
    const inside = onlyWarnings && this.assessment && this.assessment.change ? this.assessment.change.inside : "";
    const box = el("div", { class: `problems ${onlyWarnings ? "warning" : "error"}` },
      el("p", { class: "problems-lead", text: lead }), rows,
      inside ? el("p", { class: "fact", text: inside }) : null, blocks,
      onlyWarnings ? el("p", { class: "fact" }, el("button", { class: "linkish", type: "button", text: "Zadání pro asistenta", onclick: () => this.brief() }),
        " připraví popis místa pro toho, kdo kód umí číst.") : null,
      force ? el("div", { class: "problems-foot" }, also, force) : null);
    box.addEventListener("change", () => { also.disabled = !picked().length; });
    return box;
  }

  brief() {
    const assessment = this.dirty ? this.assessment : null;
    this.app.brief(this.node, this.start + this.editor.cursorLine(), {
      payload: this.dirty ? this.payload() : null,
      sentence: assessment && assessment.change ? assessment.change.sentence : this.receipt && this.receipt.change ? this.receipt.change.sentence : "",
    });
  }

  // --- the right side

  showTab(key) {
    this.tab = key;
    for (const button of this.tabsEl.children) {
      button.classList.toggle("active", button.dataset.tab === key);
      button.setAttribute("aria-selected", button.dataset.tab === key ? "true" : "false");
    }
    this.valueKey = "";
    if (key === "values") this.refreshValues();
    else if (key === "line") this.cursor(this.editor.cursorLine());
    else this.showAround();
  }

  showAround() {
    const graph = this.app.graph();
    const list = (title, hint, links, empty) => el("section", { class: "around" },
      el("h3", { text: `${title} (${links.length})` }),
      el("p", { class: "muted", text: links.length ? hint : empty }),
      el("div", { class: "around-list" }, links.map((link) => el("div", { class: `around-row k-${link.node.kind}` },
        el("button", { class: "around-open", type: "button", title: KIND[link.node.kind].plain, onclick: () => this.app.go(link.node.id) },
          el("span", { class: "kind-icon", html: icon(link.node.kind) }),
          el("span", { class: "grow" }, el("span", { class: "around-name", text: link.node.name }),
            el("small", { text: `${KIND[link.node.kind].one} · ${graph.place(link.node) || graph.name}` })),
          link.guess ? el("span", { class: "tag", text: "pravděpodobně", title: "Vazba je odhadnutá podle názvu, nemusí platit." }) : null),
        el("button", { class: "lv-count", type: "button", title: "Ukázat přesná místa v kódu", text: `${link.count}×`, onclick: () => this.app.showLink(link) })))));
    this.guideBody.replaceChildren(
      list("Kde se používá", "Změna této části se může projevit i tady.", this.aroundData.usedBy,
        "Žádná jiná část programu ji nepoužívá (nebo způsobem, který aplikace nepozná)."),
      list("Co sama používá", "Na těchto částech závisí.", this.aroundData.uses, "Nic dalšího z programu nepoužívá."));
  }

  factOf(item) {
    const text = this.editor.value;
    const lineStart = text.lastIndexOf("\n", item.start - 1) + 1;
    const col = item.start - lineStart;
    // the server counts the minus sign of a negative number as part of the number
    return this.facts.get(`${item.line}:${col}`) || (text[item.start - 1] === "-" && this.facts.get(`${item.line}:${col - 1}`)) || null;
  }

  containerHere() {
    const line = this.start + this.editor.cursorLine();
    const usable = this.containers.filter((item) => item.plain);
    if (this.node.kind === "value" && !this.whole) return usable.find((item) => item.line === this.start) || null;
    return usable.find((item) => item.line <= line && line <= item.end_line) || null;
  }

  containerForm(container) {
    const isDict = container.shape === "dict";
    const key = isDict ? el("input", { class: "val-field", type: "text", placeholder: "klíč", "aria-label": "Klíč nové položky", spellcheck: "false" }) : null;
    const value = el("input", { class: "val-field", type: "text", placeholder: isDict ? "hodnota" : "nová položka", "aria-label": "Hodnota nové položky", spellcheck: "false" });
    const error = el("p", { class: "add-error" });
    const add = async () => {
      error.textContent = "";
      try {
        const answer = await this.app.post("item/add", { ...this.payload(), line: container.line, key: key ? key.value : null, value: value.value });
        this.editor.replaceRange(0, this.editor.value.length, answer.text);
        this.editor.revealLine(answer.line);
        if (key) key.value = "";
        value.value = "";
      } catch (failure) {
        error.textContent = failure.message;
      }
    };
    const onEnter = (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        add();
      }
    };
    value.addEventListener("keydown", onEnter);
    if (key) key.addEventListener("keydown", onEnter);
    const what = isDict ? `Slovník ${container.name}: ${container.count} dvojic klíč → hodnota. Na pořadí nezáleží.`
      : `Seznam ${container.name}: ${plural(container.count, "item")} v zapsaném pořadí.`;
    return el("div", { class: "item-add" },
      el("p", { class: "guide-lead", text: what }),
      el("div", { class: "item-add-row" }, key, key ? el("span", { class: "muted", text: "→" }) : null, value,
        el("button", { class: "btn", type: "button", text: "Přidat položku", onclick: add })),
      el("p", { class: "muted", text: "Uvozovky a čárku doplní aplikace. Položka se přidá do kódu vlevo; do souboru se zapíše až tlačítkem Uložit." }),
      error);
  }

  refreshValues() {
    if (this.tab !== "values" || !this.editor) return;
    // the roles of the values (which text is a key) come from the server; rows without them are not offered
    if (!this.factsReady && this.source.lang === "python") {
      this.guideBody.replaceChildren(el("p", { class: "muted", text: "Načítají se hodnoty…" }));
      return;
    }
    const all = literals(this.editor.value, this.editor.tokens, this.start);
    let found = all;
    let note = "";
    if (all.length > ROW_LIMIT) {
      const line = this.start + this.editor.cursorLine();
      let at = all.findIndex((item) => item.line >= line);
      if (at < 0) at = all.length - 1;
      const from = Math.max(0, Math.min(at - ROW_LIMIT / 2, all.length - ROW_LIMIT));
      found = all.slice(from, from + ROW_LIMIT);
      note = `Zobrazeno ${found.length} z ${all.length} hodnot kolem řádku ${line}; další se ukážou po přesunu kurzoru v kódu.`;
    }
    const container = this.containerHere();
    const key = `${found.map((item) => `${item.kind}:${item.line}`).join("|")}#${container ? `${container.line}:${container.count}` : ""}`;
    // while a field is being typed into, the rows stay as they are; new facts are drawn when the field is left
    const typing = this.guideBody.contains(document.activeElement);
    if (key === this.valueKey && this.valueRows && (typing || !this.factsStale)) {
      const shown = found.filter((item) => this.shownValue(item));
      shown.forEach((item, index) => {
        const row = this.valueRows[index];
        if (!row) return;
        row.item = item;
        if (document.activeElement !== row.field && row.field.value !== item.value) {
          row.field.value = item.value;
          row.grow();
        }
      });
      return;
    }
    this.valueKey = key;
    this.valueRows = [];
    this.factsStale = false;
    const list = el("div", { class: "values" });
    let group = "";
    for (const item of found) {
      if (!this.shownValue(item)) continue;
      const fact = this.factOf(item);
      const itemGroup = fact ? fact.group : "";
      if (itemGroup !== group) {
        group = itemGroup;
        if (group) list.append(el("div", { class: "val-group", text: group }));
      }
      list.append(this.valueRow(item, fact));
    }
    if (!this.valueRows.length && !container) {
      this.guideBody.replaceChildren(el("p", { class: "muted", text: "V této části nejsou žádné texty, čísla ani přepínače ano/ne." }));
      return;
    }
    this.guideBody.replaceChildren(...[
      container ? this.containerForm(container) : null,
      el("p", { class: "guide-lead", text: "Texty a čísla zapsané v kódu. Změna v poli se hned promítne do kódu vlevo; do souboru se zapíše až tlačítkem Uložit." }),
      note ? el("p", { class: "muted", text: note }) : null,
      list].filter(Boolean));
    this.markValueRow(this.start + this.editor.cursorLine(), !!this.focusLine);
    this.focusLine = 0;
  }

  // An empty text is not something to fill in and a description is edited in the code.
  shownValue(item) {
    if (item.kind === "text" && item.value === "") return false;
    const fact = this.factOf(item);
    return !(fact && fact.doc);
  }

  valueRow(item, fact) {
    const row = { item };
    const sought = !!fact && (fact.role === "lookup" || fact.sought > 0);
    const internal = !!fact && !sought && fact.internal && fact.same > 0;
    const locked = item.kind === "text" && (sought || internal);
    let field;
    if (item.kind === "bool") {
      field = el("select", { class: "val-field" }, item.options.map((option) => el("option", { value: option, text: option })));
      field.value = item.value;
    } else if (item.kind === "number") {
      field = el("input", { class: "val-field number", type: "text", value: item.value, spellcheck: "false", inputmode: "decimal" });
    } else {
      field = el("textarea", { class: "val-field text", rows: "1", spellcheck: "false" });
      field.value = item.value;
    }
    row.field = field;
    row.grow = () => {
      if (field.tagName !== "TEXTAREA") return;
      field.style.height = "auto";
      field.style.height = `${Math.min(160, field.scrollHeight + 2)}px`;
    };
    const problem = el("p", { class: "val-problem", hidden: true });
    const apply = () => {
      const sourceText = literalSource(row.item, field.value);
      field.classList.toggle("invalid", sourceText === null);
      problem.hidden = sourceText !== null;
      if (sourceText === null) {
        problem.textContent = item.kind === "number" ? "Číslo se píše bez mezer; desetinná část za tečkou nebo čárkou. Do kódu se nic nezapsalo."
          : "Text musí být na jednom řádku. Do kódu se nic nezapsalo.";
        return;
      }
      this.editor.replaceRange(row.item.start, row.item.end, sourceText);
      row.grow();
    };
    field.addEventListener(item.kind === "bool" ? "change" : "input", apply);
    field.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && field.tagName === "TEXTAREA") event.preventDefault();
    });
    field.addEventListener("focus", () => this.editor.revealLine(row.item.line));
    field.addEventListener("blur", () => {
      // 0,005 is shown the way it is written in the code
      if (item.kind === "number" && !field.classList.contains("invalid")) field.value = row.item.value;
    });
    const role = fact && ROLE[fact.role];
    const kindText = item.kind === "text" ? "text" : item.kind === "number" ? "číslo" : "ano/ne";
    const name = fact ? fact.name : item.label;
    const label = el("span", { class: "val-label" },
      name ? el("code", { text: name }) : null,
      el("span", { class: "muted", title: role ? role[1] : "", text: role ? role[0] : kindText }));
    const notes = [];
    if (fact && fact.comment) notes.push(el("span", { class: "val-comment", title: "Poznámka z kódu", text: fact.comment }));
    if (fact && fact.note) notes.push(el("span", { class: "val-warn", text: fact.note }));
    if (item.template || (fact && fact.template)) notes.push(el("span", { class: "val-warn", text: "Části ve složených závorkách { } doplňuje program; musí zůstat." }));
    if (fact && fact.pieces > 1) notes.push(el("span", { class: "muted", text: "Text je v kódu rozdělený na víc kusů; toto je první z nich." }));
    if (fact && item.kind === "text") {
      if (sought) {
        notes.push(el("span", { class: "val-warn", title: ROLE.key[1],
          text: fact.role === "lookup" ? "Kód tento text hledá; po změně ho nenajde." : `Klíč: kód tento text hledá na ${atPlaces(fact.sought)}.` }));
      } else if (internal) {
        notes.push(el("span", { class: "val-warn", title: ROLE.key[1], text: `Vnitřní název: stejný je ještě na ${atPlaces(fact.same)}.` }));
      } else if (fact.same > 0) {
        notes.push(el("span", { class: "muted", text: `Stejný text je ještě na ${atPlaces(fact.same)}.` }));
      } else {
        notes.push(el("span", { class: "muted", text: "Jinde v kódu se nepoužívá." }));
      }
    }
    let unlock = null;
    if (locked) {
      field.readOnly = true;
      unlock = el("button", {
        class: "linkish", type: "button", text: "Odemknout",
        title: "Text je klíč nebo vnitřní název; změna na jednom místě rozbije místa, která ho hledají.",
        onclick: () => {
          field.readOnly = false;
          row.element.classList.remove("locked");
          unlock.remove();
          field.focus();
        },
      });
    }
    row.element = el("div", { class: `val-row${locked ? " locked" : ""}`, dataset: { line: item.line } },
      el("div", { class: "val-head" }, label,
        el("button", { class: "val-line", type: "button", text: `ř. ${item.line}`, title: "Ukázat řádek v kódu", onclick: () => this.editor.revealLine(row.item.line, true) })),
      field, problem,
      notes.length || unlock ? el("div", { class: "val-notes" }, notes, unlock) : null);
    this.valueRows.push(row);
    requestAnimationFrame(row.grow);
    return row.element;
  }

  // Marks the values of the line under the cursor and brings the first of them into view.
  markValueRow(fileLine, focus = false) {
    if (this.tab !== "values" || !this.valueRows) return;
    let first = null;
    for (const row of this.valueRows) {
      const here = row.item.line === fileLine;
      row.element.classList.toggle("here", here);
      if (here && !first) first = row;
    }
    if (!first || this.guideBody.contains(document.activeElement)) return;
    const body = this.guideBody;
    const top = first.element.getBoundingClientRect().top - body.getBoundingClientRect().top + body.scrollTop;
    if (top < body.scrollTop || top > body.scrollTop + body.clientHeight - 90) body.scrollTop = Math.max(0, top - 60);
    if (focus && !first.field.readOnly) first.field.focus({ preventScroll: true });
  }

  cursor(lineIndex) {
    if (!this.editor) return;
    const fileLine = this.start + lineIndex;
    if (this.tab === "values") {
      if (this.valueRows && this.valueRows.length >= ROW_LIMIT) this.refreshValues();
      this.markValueRow(fileLine);
      return;
    }
    if (this.tab !== "line") return;
    const lines = this.editor.value.split("\n");
    const text = lines[lineIndex] || "";
    const help = lineHelp(text, this.lang);
    const head = el("div", { class: "line-head" }, el("span", { class: "line-no", text: `Řádek ${fileLine}` }), el("strong", { text: help.title }));
    const general = el("p", { text: help.text });
    const whole = text.trim() ? el("pre", { class: "line-code", text: text.trim() }) : null;
    const facts = el("div", { class: "line-facts" });
    const links = el("div", {});
    if (!this.dirty) {
      const graph = this.app.graph();
      const owner = graph.nodeAtLine(this.node.path, fileLine);
      const targets = new Map();
      if (owner) {
        for (const inner of graph.subtree(owner)) {
          for (const edge of inner.out) if (edge.lines.includes(fileLine)) targets.set(edge.to, edge);
        }
      }
      if (targets.size) {
        links.append(el("div", { class: "line-links" }, el("span", { class: "muted", text: "Části kódu použité na tomto řádku:" }),
          [...targets.keys()].map((target) => el("button", {
            class: `chip k-${target.kind}`, title: `${KIND[target.kind].one} · ${graph.place(target)}`,
            onclick: () => this.app.go(target.id),
          }, el("span", { html: icon(target.kind, 14) }), target.name))));
      }
    }
    this.guideBody.replaceChildren(...[head, whole, general, facts, links].filter(Boolean));
    if (this.source.lang !== "python") return;
    clearTimeout(this.explainTimer);
    const run = (this.explainRun = (this.explainRun || 0) + 1);
    this.explainTimer = setTimeout(async () => {
      try {
        const data = await this.app.post("explain", { ...(this.dirty ? this.payload() : { path: this.node.path }), line: fileLine });
        if (run !== this.explainRun || this.tab !== "line" || !data.title) return;
        head.lastChild.textContent = data.title;
        general.textContent = data.text || help.text;
        facts.replaceChildren(...this.explainParts(data));
      } catch (error) { /* the general explanation stays */ }
    }, 160);
  }

  explainParts(data) {
    const parts = [];
    const jump = (line, text) => (line ? el("button", { class: "linkish", type: "button", text, onclick: () => this.jumpTo(line) }) : text);
    const section = (title, rows) => {
      if (rows.length) parts.push(el("section", { class: "line-part" }, el("h4", { text: title }), rows));
    };
    if (data.call) {
      const target = data.call.target;
      section(`Vstupy zápisu ${data.call.callee}(…) z ř. ${data.call.line}`, [
        ...data.call.args.map((arg) => el("p", {},
          arg.name ? el("code", { text: `${arg.name} = ` }) : null, el("code", { text: arg.value }),
          arg.comment ? el("span", { class: "muted", text: ` – ${arg.comment}` }) : null)),
        target ? el("p", {}, el("button", { class: "linkish", type: "button", text: "otevřít, kde jsou vstupy popsané",
          onclick: () => this.app.go(target.node || target.path, { line: target.line, wholeFile: !target.leaf }) })) : null,
      ].filter(Boolean));
    }
    section("Výchozí hodnoty", (data.defaults || []).map((item) => el("p", {}, el("code", { text: `${item.name} = ${item.value}` }), ` ${item.text}`)));
    section("Kde řádek leží", (data.where || []).map((item) => el("p", {}, jump(item.line, `ř. ${item.line}`), ` ${item.text}`)));
    section("Znaky a slova na řádku", (data.signs || []).map((text) => el("p", { text })));
    section("Názvy na řádku", (data.names || []).map((item) => el("p", {}, el("code", { text: item.name }), ` – ${item.origin}`,
      item.source ? el("code", { class: "line-src", text: item.source }) : null,
      item.target || item.line ? " " : null,
      item.target ? el("button", { class: "linkish", type: "button", text: "otevřít", onclick: () => this.app.go(item.target.node || item.target.path, { line: item.target.line, wholeFile: !item.target.leaf }) })
        : item.line ? jump(item.line, "ukázat") : null)));
    if ((data.helpers || []).length) {
      parts.push(el("details", { class: "line-part" },
        el("summary", { text: `Funkce načtené do tohoto souboru (${data.helpers_total || data.helpers.length})` }),
        data.helpers.map((item) => el("p", {}, el("code", { text: item.signature || item.name }), item.doc ? ` – ${item.doc}` : "",
          item.optional ? el("span", { class: "muted", text: " Může vrátit prázdnou hodnotu." }) : null))));
    }
    return parts;
  }

  jumpTo(fileLine) {
    if (fileLine >= this.start && fileLine <= this.start + this.editor.value.split("\n").length - 1) this.editor.revealLine(fileLine, true);
    else this.app.go(this.node.id, { wholeFile: true, line: fileLine });
  }

  // --- saving

  canForce(problems) {
    return problems.every((problem) => problem.severity === "warning") || !EXACT_CHECK.has(this.source.lang);
  }

  async save(force, also = []) {
    if (!this.dirty) return;
    clearTimeout(this.assessTimer);
    this.saveButton.disabled = true;
    this.state.textContent = "Ověřuje se…";
    try {
      const label = this.whole ? "Celý soubor" : `${KIND[this.node.kind].one} ${this.node.name}`;
      const result = await this.app.post("save", { ...this.payload(), force, label, also });
      if (result.conflict) {
        const reload = await dialog({
          title: "Soubor se mezitím změnil",
          body: result.message,
          actions: [{ label: "Nechat úpravy v editoru", value: false }, { label: "Načíst soubor znovu", value: true, kind: "primary" }],
        });
        if (reload) await this.app.afterSave(null, this.node, this.whole, this.view());
        return;
      }
      if (!result.ok) {
        this.refused = { problems: result.problems, twins: result.twins || [], canForce: this.canForce(result.problems) };
        this.editor.setProblems(result.problems);
        this.renderStatus();
        if (result.problems.length) this.editor.revealLine(result.problems[0].line);
        return;
      }
      await this.app.afterSave(result, this.node, this.whole, this.view());
    } catch (error) {
      toast(error.message, "error");
    } finally {
      if (this.saveButton.isConnected) {
        this.saveButton.disabled = !this.dirty;
        if (this.state.textContent === "Ověřuje se…") this.state.textContent = this.dirty ? "Neuložené úpravy" : "";
      }
    }
  }
}
