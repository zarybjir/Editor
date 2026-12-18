// Colouring of code and finding the values in it (texts, numbers, yes/no). Pure functions, no DOM.

const PYTHON_WORDS = new Set(("and as assert async await break class continue def del elif else except finally for from "
  + "global if import in is lambda nonlocal not or pass raise return try while with yield match case").split(" "));
const BRACE_WORDS = new Set(("abstract as async await break by case catch class companion const constructor continue "
  + "data default delete do else enum export extends final finally for from fun func function fn get if implements "
  + "import in init inline instanceof interface internal is lateinit let new object of open operator override "
  + "package private protected public return sealed set static struct super suspend switch this throw throws try "
  + "typeof val var void when where while yield impl trait pub mut use mod match self").split(" "));
const CONSTANTS = new Set(["True", "False", "None", "true", "false", "null", "undefined", "nil"]);
const BOOL_PAIRS = { True: "False", False: "True", true: "false", false: "true" };
const DEFINERS = new Set(["def", "class", "fun", "function", "func", "fn", "interface", "object", "struct", "enum"]);

const PYTHON = /(#[^\n]*)|((?:[rRbBuUfF]{1,2})?(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?))|((?:\b0[xXoObB][\da-fA-F_]+|\b\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d+)?j?)(?![\w.]))|([A-Za-z_]\w*)/g;
const BRACE = /(\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|("""[\s\S]*?(?:"""|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|`(?:\\.|[^`\\])*`?)|((?:\b0[xX][\da-fA-F_]+|\b\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?[fFlLuU]?)(?![\w.]))|([A-Za-z_$][\w$]*)/g;
const MARKUP = /(<!--[\s\S]*?(?:-->|$)|\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|("(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|`(?:\\.|[^`\\])*`?)|((?:\b\d[\d_]*(?:\.\d[\d_]*)?)(?![\w.]))|([A-Za-z_$][\w$]*)/g;
const HASH = /(#[^\n]*)|("(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)|((?:\b\d[\d_]*(?:\.\d[\d_]*)?)(?![\w.]))|([A-Za-z_][\w-]*)/g;
const BATCH = /(^[ \t]*(?:rem\b|::)[^\n]*)|("(?:[^"\n])*"?)|((?:\b\d+)(?![\w.]))|([A-Za-z_]\w*)/gim;

const FAMILY = {
  python: "python",
  kotlin: "brace", java: "brace", javascript: "brace", typescript: "brace", csharp: "brace", go: "brace",
  rust: "brace", swift: "brace", json: "brace", css: "brace",
  html: "markup", xml: "markup",
  yaml: "hash", toml: "hash", ini: "hash", shell: "hash",
  batch: "batch",
};

export function family(lang) {
  return FAMILY[lang] || "plain";
}

// -> [{type: "com" | "str" | "num" | "kw" | "bool" | "def" | "call" | "name", start, end}]
export function tokenize(text, lang) {
  const kind = family(lang);
  if (kind === "plain") return [];
  const pattern = { python: PYTHON, brace: BRACE, markup: MARKUP, hash: HASH, batch: BATCH }[kind];
  const words = kind === "python" ? PYTHON_WORDS : kind === "hash" || kind === "batch" ? new Set() : BRACE_WORDS;
  const tokens = [];
  pattern.lastIndex = 0;
  let found;
  let definer = false;
  while ((found = pattern.exec(text)) !== null) {
    if (found[0] === "") {
      pattern.lastIndex += 1;
      continue;
    }
    const start = found.index;
    const end = start + found[0].length;
    let type = "name";
    if (found[1] !== undefined) type = "com";
    else if (found[2] !== undefined) type = "str";
    else if (found[3] !== undefined) type = "num";
    else {
      const word = found[4];
      if (CONSTANTS.has(word) && kind !== "batch") type = "bool";
      else if (words.has(word)) type = "kw";
      else if (definer) type = "def";
      else if (text[end] === "(") type = "call";
      definer = DEFINERS.has(word) && kind !== "hash" && kind !== "batch";
      if (type === "name") continue;
    }
    if (type !== "kw") definer = false;
    tokens.push({ type, start, end });
  }
  return tokens;
}

export function escapeHtml(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// HTML of the coloured text; `marks` = [{start, end, cls}] extra spans (they must not overlap tokens partially).
export function render(text, tokens) {
  let html = "";
  let at = 0;
  for (const token of tokens) {
    if (token.start > at) html += escapeHtml(text.slice(at, token.start));
    html += `<span class="t-${token.type}">${escapeHtml(text.slice(token.start, token.end))}</span>`;
    at = token.end;
  }
  return html + escapeHtml(text.slice(at));
}

// Values a person can change without knowing the language: texts, numbers and yes/no.
// -> [{kind: "text" | "number" | "bool", start, end, line, label, value, quote, template, options}]
export function literals(text, tokens, firstLine = 1) {
  const found = [];
  const lineStarts = [0];
  for (let index = 0; index < text.length; index += 1) if (text[index] === "\n") lineStarts.push(index + 1);
  const lineOf = (position) => {
    let low = 0;
    let high = lineStarts.length - 1;
    while (low < high) {
      const middle = (low + high + 1) >> 1;
      if (lineStarts[middle] <= position) low = middle;
      else high = middle - 1;
    }
    return low;
  };
  for (const token of tokens) {
    if (token.type !== "str" && token.type !== "num" && token.type !== "bool") continue;
    const raw = text.slice(token.start, token.end);
    const row = lineOf(token.start);
    const before = text.slice(lineStarts[row], token.start);
    const item = { start: token.start, end: token.end, line: firstLine + row, label: labelFor(before), raw };
    if (token.type === "num") {
      // "-1" after a bracket, a comma or "=" is one negative number; "a - 1" is a subtraction
      const sign = /(^|[(\[{,=:<>+\-*/%]|\breturn|\bin|\band|\bor|\bnot|\bif|\belse)\s*-\s*$/.exec(before);
      if (sign) {
        const minus = lineStarts[row] + before.lastIndexOf("-");
        found.push({ ...item, start: minus, raw: text.slice(minus, token.end), label: labelFor(text.slice(lineStarts[row], minus)), kind: "number", value: `-${raw}` });
      } else {
        found.push({ ...item, kind: "number", value: raw });
      }
    } else if (token.type === "bool") {
      if (BOOL_PAIRS[raw]) found.push({ ...item, kind: "bool", value: raw, options: [raw, BOOL_PAIRS[raw]] });
    } else {
      const parsed = /^([rRbBuUfF]{0,2})("""|'''|"|'|`)([\s\S]*?)\2$/.exec(raw);
      if (!parsed || parsed[2].length === 3 || parsed[2] === "`" || /[rRbB]/.test(parsed[1])) continue;
      const inner = parsed[3];
      if (inner.includes("\n")) continue;
      const quote = parsed[2];
      found.push({
        ...item,
        kind: "text",
        quote,
        prefix: parsed[1],
        value: inner.replace(quote === '"' ? /\\"/g : /\\'/g, quote),
        template: /[fF]/.test(parsed[1]) ? /\{/.test(inner) : /\$\{|\$[A-Za-z_]/.test(inner),
      });
    }
  }
  return found;
}

function labelFor(before) {
  let found = /([A-Za-z_$][\w$.]*)\s*(?:[-+*/]?=|:)\s*(?:[-+(\[]\s*)*$/.exec(before);
  if (found) return found[1];
  found = /["']([^"']{1,40})["']\s*:\s*(?:[-+(\[]\s*)*$/.exec(before);
  if (found) return found[1];
  found = /([A-Za-z_$][\w$.]*)\s*\((?:[^()]*,)?\s*$/.exec(before);
  if (found) return `${found[1]}(…)`;
  return "";
}

// The source text of a value after the user changed it; null = the new value is not valid.
export function literalSource(item, value) {
  if (item.kind === "number") {
    const cleaned = value.trim().replace(",", ".").replace(/^[\u2212\u2013]/, "-").replace(/^-\s+/, "-");
    return /^-?\d[\d_]*(\.\d+)?$/.test(cleaned) || /^0[xX][\da-fA-F]+$/.test(cleaned) ? cleaned : null;
  }
  if (item.kind === "bool") return item.options.includes(value) ? value : null;
  if (/[\n\r]/.test(value)) return null;
  const quote = item.quote;
  let inner = "";
  for (let index = 0; index < value.length; index += 1) {
    const char = value[index];
    if (char === "\\" && index + 1 < value.length) {
      inner += char + value[index + 1];
      index += 1;
    } else if (char === quote) {
      inner += `\\${quote}`;
    } else {
      inner += char;
    }
  }
  if (inner.endsWith("\\") && !inner.endsWith("\\\\")) inner += "\\";
  return `${item.prefix}${quote}${inner}${quote}`;
}
