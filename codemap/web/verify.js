// What the editor can check by running the project: its tests. One block that starts a run, follows it and
// says the result in words; used after a save, in the dialog of changes and on the first screen.

import * as api from "./api.js";
import { plural } from "./graph.js";
import { el, formatTime } from "./ui.js";

const TEST_TERM = "Test – malý kus kódu, který pustí část programu na vzorových datech a porovná výsledek s očekávaným.";
const LIMIT_NOTE = "Prošlé testy znamenají, že se nerozbilo nic z toho, co hlídají. Neříkají, že změna dělá, co má.";

let poll = 0;
const listeners = new Set();
let last = null;      // last state from the server

function notify(state) {
  last = state;
  for (const listener of [...listeners]) {
    if (!listener.element.isConnected && listener.seen) listeners.delete(listener);
    else listener.update(state);
  }
}

async function follow() {
  clearTimeout(poll);
  try {
    const state = await api.get("tests/state");
    notify(state);
    if (state.state === "running") poll = setTimeout(follow, 700);
  } catch (error) {
    notify({ state: "error", message: error.message });
  }
}

async function start(scope, id) {
  try {
    notify({ state: "running", seconds: 0, scope, starting: true });
    await api.post("tests/start", { scope, id: id || "" });
    follow();
  } catch (error) {
    notify({ state: "error", message: error.message });
  }
}

function failureRows(state, go) {
  const rows = [];
  for (const group of state.groups || []) {
    const where = group.place ? `${group.place.path} ř. ${group.place.line}` : "";
    const tests = group.tests.slice(0, 4).join(", ") + (group.tests.length > 4 ? ` a ${group.tests.length - 4} dalších` : "");
    rows.push(el("p", { class: "fact warn" },
      group.kind === "expectation" ? "" : group.kind === "load" ? "Testy nešly načíst: " : "Chyba při běhu testu: ",
      group.text, where ? " " : "",
      where && group.place.node ? el("button", { class: "linkish", type: "button", text: where, onclick: () => go(group.place.node, { line: group.place.line, wholeFile: !group.place.leaf }) }) : where,
      el("small", { text: tests })));
  }
  if ((state.groups || []).some((group) => group.kind === "expectation")) {
    rows.push(el("p", { class: "fact", text: "Test, který čekal jiný výsledek, hlídal původní chování. Je-li změna záměrná, musí se upravit i test; to je práce pro asistenta nebo programátora." }));
  }
  return rows;
}

// id: the part whose tests are offered first ("" = only all tests); go(id, options) opens a place
export function testsBlock({ id = "", go, compact = false }) {
  const body = el("div", { class: "tests-body" });
  let related = 0;      // files of tests that reach the part
  const element = el("div", { class: "tests" }, body);
  const buttons = (state) => {
    const info = state && state.info ? state.info : {};
    if (info.runner === "") return [el("span", { class: "muted", text: info.reason || "V projektu nejsou testy." })];
    return [
      related ? el("button", { class: "btn", type: "button", text: `Spustit testy této části (${plural(related, "file")})`, title: TEST_TERM, onclick: () => start("part", id) }) : null,
      el("button", { class: "btn", type: "button", text: info.count ? `Spustit všechny testy (${plural(info.count, "file")})` : "Spustit všechny testy", title: TEST_TERM, onclick: () => start("all", "") }),
    ];
  };
  const listener = {
    element,
    seen: false,
    update(state) {
      listener.seen = listener.seen || element.isConnected;
      const rows = [];
      if (state.state === "running") {
        rows.push(el("p", { class: "fact" }, `Testy běží (${Math.round(state.seconds || 0)} s)… `,
          el("button", { class: "linkish", type: "button", text: "zastavit", onclick: async () => { await api.post("tests/cancel", {}); follow(); } })));
      } else if (state.state === "done" && state.stale) {
        // a run from before the last save says nothing about the code as it is now
        rows.push(el("p", { class: "fact muted", text: `Testy naposledy běžely ${formatTime(state.finished)}, před poslední uloženou změnou: ${state.summary}` }));
        rows.push(el("div", { class: "note-actions" }, buttons(state)));
      } else if (state.state === "done") {
        rows.push(el("p", { class: `fact${state.failed ? " warn" : " good"}` },
          el("strong", { text: state.summary }), ` ${formatTime(state.finished)}${state.scope === "part" ? " · jen testy jedné části" : ""}`));
        rows.push(...failureRows(state, go));
        if (!compact) rows.push(el("p", { class: "muted", text: state.failed ? TEST_TERM : LIMIT_NOTE }));
        rows.push(el("div", { class: "note-actions" }, buttons(state)));
      } else if (state.state === "error" || state.state === "cancelled") {
        rows.push(el("p", { class: "fact muted", text: state.state === "cancelled" ? "Běh testů byl zastaven." : state.message || "Testy se nepodařilo spustit." }));
        rows.push(el("div", { class: "note-actions" }, buttons(state)));
      } else {
        rows.push(el("div", { class: "note-actions" }, buttons(state)));
      }
      body.replaceChildren(...rows);
    },
  };
  listeners.add(listener);
  if (last) listener.update(last);
  follow();
  if (id) {
    api.get("tests/related", { id }).then((data) => {
      related = data.count;
      if (last) listener.update(last);
    }).catch(() => {});
  }
  return element;
}

// The lines about the state of the project on its first screen.
export function projectStatus({ openChanges, go }) {
  const changes = el("p", { class: "fact" });
  const box = el("section", { class: "lv-box lv-status" },
    el("header", { class: "lv-head" }, el("h3", { text: "Stav projektu" })),
    el("div", { class: "lv-status-body" }, changes, testsBlock({ go, compact: true }),
      el("details", { class: "contract" },
        el("summary", { text: "Co aplikace u změny ověří" }),
        el("table", {}, el("tbody", {}, [
          ["Text, který program zobrazuje", "že se změnil jen text · kde je tentýž text ještě · že se program načte"],
          ["Číslo, přepínač ano/ne", "že se změnila jen hodnota · že se program načte · testy projektu"],
          ["Položka seznamu nebo slovníku", "zápis udělá aplikace · počet položek před a po"],
          ["Podmínka, výpočet, nové chování", "jen zápis, načtení a testy; správnost ne. K tomu slouží Zadání pro asistenta."],
        ].map(([what, checked]) => el("tr", {}, el("th", { text: what }), el("td", { text: checked })))))))); 
  (async () => {
    try {
      const status = await api.get("git/status");
      if (!status.repo) {
        changes.textContent = "Složka není repozitář Git: změny se ukládají jen sem a jdou vrátit v Historii.";
        return;
      }
      const count = status.files.length;
      changes.replaceChildren(
        count || status.ahead ? `Uložené změny, které kolegové ještě nemají: ${count ? `${count} ${count === 1 ? "soubor" : count < 5 ? "soubory" : "souborů"}` : "připravené k odeslání"}. `
          : "Soubory odpovídají poslední odeslané verzi. ",
        el("button", { class: "linkish", type: "button", text: "Změny a odeslání", onclick: openChanges }));
    } catch (error) {
      changes.textContent = "";
    }
  })();
  return box;
}
