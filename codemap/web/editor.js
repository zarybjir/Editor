// Code editor: a plain text field with coloured text drawn under it, line numbers and marks.

import { render, tokenize } from "./highlight.js";
import { indentUnit } from "./guide.js";
import { el } from "./ui.js";

const LINE = 20;   // height of one line in pixels (the same value is in style.css)
const PADDING = 14;   // space left of the code (the same value is in style.css)

// Where the code has to be scrolled sideways so that a cursor at x pixels of the text is not hidden under
// the line numbers; a cursor near the start of a line shows the line from its beginning.
export function scrollForCursor(x, scrollLeft) {
  if (x >= scrollLeft + 4) return scrollLeft;
  return Math.max(0, Math.floor(x - 120));
}

export class CodeEditor {
  // options: {lang, firstLine, text, onChange(), onCursor(lineIndex), onSave()}
  constructor(host, options) {
    this.options = options;
    this.lang = options.lang;
    this.firstLine = options.firstLine || 1;
    this.original = options.text;
    this.problems = [];
    this.tokens = [];
    this.gutter = el("div", { class: "ce-gutter" });
    this.current = el("div", { class: "ce-current" });
    this.code = el("pre", { class: "ce-code", "aria-hidden": "true" });
    this.input = el("textarea", {
      class: "ce-input", spellcheck: "false", autocapitalize: "off", autocomplete: "off", autocorrect: "off",
      wrap: "off", "aria-label": "Kód",
    });
    this.root = el("div", { class: "ce" },
      el("div", { class: "ce-body" }, this.gutter, el("div", { class: "ce-stack" }, this.current, this.code, this.input)));
    host.replaceChildren(this.root);
    this.input.value = options.text;
    this.unit = indentUnit(options.text);
    this.input.addEventListener("input", () => this.changed());
    this.input.addEventListener("keydown", (event) => this.key(event));
    for (const name of ["keyup", "click", "focus", "select"]) {
      this.input.addEventListener(name, () => this.cursorMoved());
    }
    this.refresh();
  }

  get value() {
    return this.input.value;
  }

  get dirty() {
    return this.input.value !== this.original;
  }

  setText(text, asOriginal = false) {
    this.input.value = text;
    if (asOriginal) this.original = text;
    this.changed();
  }

  // Replaces a part of the text (used by the Values form); the cursor stays where it was.
  replaceRange(start, end, text) {
    this.input.setRangeText(text, start, end, "preserve");
    this.changed();
  }

  changed() {
    this.problems = [];
    this.refresh();
    if (this.options.onChange) this.options.onChange();
  }

  setProblems(problems) {
    this.problems = problems;
    this.refresh();
  }

  refresh() {
    const text = this.input.value;
    this.tokens = tokenize(text, this.lang);
    this.code.innerHTML = `${render(text, this.tokens)}\n`;
    const lines = text.split("\n");
    const before = this.original.split("\n");
    let same = 0;
    while (same < lines.length && same < before.length && lines[same] === before[same]) same += 1;
    let tail = 0;
    while (tail < lines.length - same && tail < before.length - same
      && lines[lines.length - 1 - tail] === before[before.length - 1 - tail]) tail += 1;
    const errors = new Map();
    for (const problem of this.problems) errors.set(problem.line - this.firstLine, problem);
    const rows = [];
    for (let index = 0; index < lines.length; index += 1) {
      const changed = index >= same && index < lines.length - tail;
      const problem = errors.get(index);
      const cls = `ce-no${changed ? " changed" : ""}${problem ? ` ${problem.severity === "warning" ? "warn" : "error"}` : ""}`;
      rows.push(`<div class="${cls}"${problem ? ` title="${problem.message.replace(/"/g, "&quot;")}"` : ""}>${this.firstLine + index}</div>`);
    }
    this.gutter.innerHTML = rows.join("");
    this.removedLines = lines.length < before.length && same + tail >= lines.length;
    this.cursorMoved();
  }

  cursorLine() {
    return this.input.value.slice(0, this.input.selectionStart).split("\n").length - 1;
  }

  // The line numbers stay in place over the code, and the browser does not know it: after Home or a click
  // the cursor may end up under them. The code is then moved so that the cursor and the text before it show.
  keepCursorVisible() {
    if (!this.root.scrollLeft) return;
    if (!this.charWidth) {
      const context = document.createElement("canvas").getContext("2d");
      context.font = getComputedStyle(this.input).font;
      this.charWidth = context.measureText("0").width || 7.8;
    }
    const before = this.input.value.slice(0, this.input.selectionStart);
    const column = before.slice(before.lastIndexOf("\n") + 1).replace(/\t/g, "    ").length;
    const left = scrollForCursor(PADDING + column * this.charWidth, this.root.scrollLeft);
    if (left !== this.root.scrollLeft) this.root.scrollLeft = left;
  }

  cursorMoved() {
    const line = this.cursorLine();
    this.keepCursorVisible();
    this.current.style.transform = `translateY(${line * LINE}px)`;
    if (line !== this.lastLine || this.input.value !== this.lastText) {
      this.lastLine = line;
      this.lastText = this.input.value;
      if (this.options.onCursor) this.options.onCursor(line);
    }
  }

  // Scrolls to a line of the file and puts the cursor there.
  revealLine(fileLine, focus = false) {
    const index = Math.max(0, fileLine - this.firstLine);
    const lines = this.input.value.split("\n");
    let position = 0;
    for (let at = 0; at < Math.min(index, lines.length); at += 1) position += lines[at].length + 1;
    this.input.setSelectionRange(position, position);
    this.root.scrollTop = Math.max(0, index * LINE - this.root.clientHeight / 3);
    this.root.scrollLeft = 0;
    if (focus) this.input.focus({ preventScroll: true });
    this.cursorMoved();
    this.current.classList.remove("flash");
    void this.current.offsetWidth;
    this.current.classList.add("flash");
  }

  key(event) {
    const input = this.input;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      if (this.options.onSave) this.options.onSave();
      return;
    }
    if (event.key === "Tab") {
      event.preventDefault();
      const { selectionStart: start, selectionEnd: end, value } = input;
      const lineStart = value.lastIndexOf("\n", start - 1) + 1;
      if (start === end && !event.shiftKey) {
        this.insert(this.unit);
        return;
      }
      const block = value.slice(lineStart, end);
      const changed = block.split("\n").map((line) => {
        if (!event.shiftKey) return line ? this.unit + line : line;
        if (line.startsWith(this.unit)) return line.slice(this.unit.length);
        return line.replace(/^[ \t]{1,4}/, "");
      }).join("\n");
      input.setSelectionRange(lineStart, end);
      this.insert(changed);
      input.setSelectionRange(lineStart, lineStart + changed.length);
      return;
    }
    if (event.key === "Backspace" && !event.ctrlKey && !event.metaKey && !event.altKey && input.selectionStart === input.selectionEnd) {
      // in the leading spaces of a line one press removes one level of indentation
      const start = input.selectionStart;
      const lineStart = input.value.lastIndexOf("\n", start - 1) + 1;
      const before = input.value.slice(lineStart, start);
      const step = backspaceStep(before, this.unit);
      if (step > 1) {
        event.preventDefault();
        input.setSelectionRange(start - step, start);
        this.insert("");
      }
      return;
    }
    if (event.key === "Enter" && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      const { selectionStart: start, value } = input;
      const lineStart = value.lastIndexOf("\n", start - 1) + 1;
      const before = value.slice(lineStart, start);
      let indent = /^[ \t]*/.exec(before)[0];
      if (/[:{(\[]\s*$/.test(before)) indent += this.unit;
      this.insert(`\n${indent}`);
    }
  }

  // Typing done by the program; keeps the browser's own undo (Ctrl+Z) working where possible.
  insert(text) {
    this.input.focus();
    let done = false;
    try {
      done = text === "" ? document.execCommand("delete", false) : document.execCommand("insertText", false, text);
    } catch (error) {
      done = false;
    }
    if (!done) {
      this.input.setRangeText(text, this.input.selectionStart, this.input.selectionEnd, "end");
      this.changed();
    }
  }
}

// How many characters Backspace removes when only spaces are before the cursor on its line: back to the
// previous level of indentation. 1 = the usual single character.
export function backspaceStep(before, unit) {
  if (!before || /[^ ]/.test(before) || !unit || /[^ ]/.test(unit)) return 1;
  const rest = before.length % unit.length;
  return rest || unit.length;
}
