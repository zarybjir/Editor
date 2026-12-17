// Dialogs: choosing a project, changes against the last sent version, saved versions, help.

import * as api from "./api.js";
import { confirmDialog, dialog, diffView, el, formatTime, icon, toast } from "./ui.js";

// -> path of the chosen folder or null
export function projectDialog(state) {
  let chosen = "";
  const pathField = el("input", { class: "field grow", type: "text", spellcheck: "false", "aria-label": "Cesta ke složce" });
  const list = el("div", { class: "folder-list" });
  const openButton = el("button", { class: "btn primary", text: "Otevřít tuto složku" });
  const load = async (path) => {
    try {
      const data = await api.get("dirs", { path });
      chosen = data.path;
      pathField.value = data.path;
      const rows = [];
      if (data.parent) {
        rows.push(el("button", { class: "folder-row up", onclick: () => load(data.parent) }, el("span", { html: icon("up") }), "O složku výš"));
      }
      for (const root of data.roots) {
        if (!data.parent) rows.push(el("button", { class: "folder-row", onclick: () => load(root) }, el("span", { html: icon("folder") }), root));
      }
      for (const folder of data.dirs) {
        rows.push(el("button", { class: "folder-row", onclick: () => load(folder.path) },
          el("span", { html: icon("folder") }), el("span", { class: "grow", text: folder.name }),
          folder.repo ? el("span", { class: "tag", text: "projekt" }) : null));
      }
      if (!data.dirs.length) rows.push(el("p", { class: "muted pad", text: "Složka neobsahuje žádné podsložky." }));
      list.replaceChildren(...rows);
      list.scrollTop = 0;
    } catch (error) {
      toast(error.message, "error");
    }
  };
  const recent = state.recent.map((item) => el("button", {
    class: "folder-row", title: item.path, dataset: { path: item.path },
  }, el("span", { html: icon("project") }), el("span", { class: "grow" }, item.name, el("small", { text: item.path }))));
  const example = state.example ? el("button", { class: "folder-row", dataset: { path: state.example } },
    el("span", { html: icon("project") }),
    el("span", { class: "grow" }, "Ukázkový projekt „obchod“", el("small", { text: "Malý program na vyzkoušení mapy a úprav" }))) : null;
  const body = el("div", { class: "project-dlg" },
    el("section", {},
      el("h3", { text: "Naposledy otevřené" }),
      recent.length ? recent : el("p", { class: "muted", text: "Zatím nic." }),
      example ? el("h3", { text: "Na vyzkoušení" }) : null, example),
    el("section", {},
      el("h3", { text: "Složka v počítači" }),
      el("p", { class: "muted", text: "Projekt je složka s kódem, typicky složka stažená z GitHubu." }),
      el("div", { class: "row" }, pathField, el("button", { class: "btn", text: "Přejít", onclick: () => load(pathField.value) })),
      list,
      el("div", { class: "row end" }, openButton)));
  return dialog({
    title: "Otevřít projekt",
    body,
    wide: true,
    onOpen: ({ close }) => {
      openButton.addEventListener("click", () => close(chosen));
      pathField.addEventListener("keydown", (event) => { if (event.key === "Enter") load(pathField.value); });
      for (const button of body.querySelectorAll("[data-path]")) button.addEventListener("click", () => close(button.dataset.path));
      load(state.project ? state.project.root : "");
    },
  });
}

// app: {applyGraph(graph), refreshStatus()}
export async function changesDialog(app) {
  let status;
  try {
    status = await api.get("git/status");
  } catch (error) {
    toast(error.message, "error");
    return;
  }
  if (!status.available || !status.repo) {
    await dialog({
      title: "Změny",
      body: status.available
        ? "Složka projektu není repozitář Git, proto nejde porovnat změny ani je odeslat na GitHub. Uložené verze souborů jsou v Historii."
        : "V počítači není nainstalovaný Git, proto nejde porovnat změny ani je odeslat na GitHub. Uložené verze souborů jsou v Historii.",
      actions: [{ label: "Zavřít", value: null, kind: "primary" }],
    });
    return;
  }
  const summary = el("p", { class: "muted" });
  const files = el("div", { class: "side-list" });
  const detail = el("div", { class: "detail" });
  const message = el("input", { class: "field grow", type: "text", placeholder: "Stručný popis změn (například: úprava textu tlačítka)", "aria-label": "Popis změn" });
  const sendButton = el("button", { class: "btn primary", text: "Odeslat na GitHub" });
  const pullButton = el("button", { class: "btn", text: "Stáhnout novinky" });
  let selected = "";

  const show = async (path) => {
    selected = path;
    for (const row of files.children) row.classList.toggle("active", row.dataset.path === path);
    detail.replaceChildren(el("p", { class: "muted", text: "Načítá se…" }));
    try {
      const data = await api.get("git/diff", { path });
      const item = status.files.find((file) => file.path === path);
      detail.replaceChildren(
        el("div", { class: "row" }, el("strong", { class: "grow", text: path }),
          item && !item.untracked ? el("button", { class: "btn danger", text: "Vrátit soubor do poslední odeslané verze", onclick: () => revert(path) }) : null),
        diffView(data.rows));
    } catch (error) {
      detail.replaceChildren(el("p", { class: "muted", text: error.message }));
    }
  };
  const fill = () => {
    const parts = [`Větev ${status.branch || "?"}`];
    parts.push(status.files.length ? `změněné soubory: ${status.files.length}` : "žádné neodeslané úpravy souborů");
    if (status.ahead) parts.push(`připraveno k odeslání: ${status.ahead}`);
    if (status.behind) parts.push(`na GitHubu čekají novinky: ${status.behind}`);
    summary.textContent = `${parts.join(" · ")}.`;
    files.replaceChildren(...status.files.map((file) => el("button", {
      class: "side-row", dataset: { path: file.path }, onclick: () => show(file.path),
    }, el("span", { class: "grow", text: `\u200e${file.path}`, title: file.path }), el("span", { class: `tag s-${file.code}`, text: file.status }))));
    sendButton.disabled = !status.files.length && !status.ahead;
    if (status.files.length) show(status.files.some((file) => file.path === selected) ? selected : status.files[0].path);
    else detail.replaceChildren(el("p", { class: "muted", text: "Soubory odpovídají poslední odeslané verzi." }));
  };
  const revert = async (path) => {
    const sure = await confirmDialog("Vrátit soubor", `Soubor ${path} se vrátí do poslední odeslané verze. Neodeslané úpravy v něm zmizí (zůstanou dohledatelné v Historii).`, "Vrátit soubor", "danger");
    if (!sure) return;
    try {
      const data = await api.post("git/revert", { path });
      status = data.status;
      app.applyGraph(data.graph);
      fill();
      toast("Soubor je vrácený do poslední odeslané verze.");
    } catch (error) {
      toast(error.message, "error");
    }
  };
  const run = async (button, route, payload) => {
    button.disabled = true;
    const label = button.textContent;
    button.textContent = "Pracuje se…";
    try {
      const data = await api.post(route, payload);
      status = data.status;
      if (data.graph) app.applyGraph(data.graph);
      fill();
      message.value = "";
      toast(data.message);
    } catch (error) {
      await dialog({ title: "Nepodařilo se", body: el("pre", { class: "plain", text: error.message }), actions: [{ label: "Zavřít", value: null, kind: "primary" }] });
    } finally {
      button.textContent = label;
      button.disabled = false;
      fill();
    }
  };
  sendButton.addEventListener("click", () => run(sendButton, "git/send", { message: message.value }));
  pullButton.addEventListener("click", () => run(pullButton, "git/pull", {}));
  fill();
  await dialog({
    title: "Změny oproti poslední odeslané verzi",
    wide: true,
    body: el("div", { class: "split-dlg" }, summary, el("div", { class: "split" }, files, detail),
      el("div", { class: "row" }, message, sendButton, pullButton)),
  });
  app.refreshStatus();
}

// app: {applyGraph(graph)}
export async function historyDialog(app, path = "") {
  let entries = [];
  const list = el("div", { class: "side-list" });
  const detail = el("div", { class: "detail" });
  const show = async (entry) => {
    for (const row of list.children) row.classList.toggle("active", row.dataset.id === entry.id);
    detail.replaceChildren(el("p", { class: "muted", text: "Načítá se…" }));
    try {
      const data = await api.get("history/diff", { id: entry.id });
      detail.replaceChildren(
        el("div", { class: "row" }, el("strong", { class: "grow", text: `${entry.path} · ${formatTime(entry.time)}` }),
          el("button", { class: "btn danger", text: "Vrátit soubor do stavu před touto změnou", onclick: () => restore(entry) })),
        diffView(data.rows));
    } catch (error) {
      detail.replaceChildren(el("p", { class: "muted", text: error.message }));
    }
  };
  const restore = async (entry) => {
    const sure = await confirmDialog("Vrátit změnu", `Soubor ${entry.path} se vrátí do stavu před uložením z ${formatTime(entry.time)}. Pozdější úpravy téhož souboru tím zmizí; i tento návrat se zapíše do Historie.`, "Vrátit soubor", "danger");
    if (!sure) return;
    try {
      const data = await api.post("history/restore", { id: entry.id });
      app.applyGraph(data.graph);
      app.refreshStatus();
      toast("Soubor je vrácený do dřívějšího stavu.");
      await load();
    } catch (error) {
      toast(error.message, "error");
    }
  };
  const load = async () => {
    const data = await api.get("history", path ? { path } : {});
    entries = data.entries;
    list.replaceChildren(...entries.map((entry) => el("button", {
      class: "side-row col", dataset: { id: entry.id }, onclick: () => show(entry),
    }, el("span", { text: formatTime(entry.time) }), el("small", { text: `${entry.path.split("/").pop()} · ${entry.label || "úprava"}` }))));
    if (entries.length) show(entries[0]);
    else detail.replaceChildren(el("p", { class: "muted", text: "Zatím nebyla uložena žádná změna. Každé uložení se sem zapíše a jde vrátit." }));
  };
  try {
    await load();
  } catch (error) {
    toast(error.message, "error");
    return;
  }
  await dialog({
    title: path ? `Historie souboru ${path.split("/").pop()}` : "Historie uložených změn",
    wide: true,
    body: el("div", { class: "split-dlg" },
      el("p", { class: "muted", text: "Každé uložení v této aplikaci. Zeleně přidané řádky, červeně odebrané." }),
      el("div", { class: "split" }, list, detail)),
  });
}

export function helpDialog() {
  const step = (title, text) => el("li", {}, el("strong", { text: title }), el("span", { text: ` ${text}` }));
  return dialog({
    title: "Jak aplikaci používat",
    wide: true,
    body: el("div", { class: "help" },
      el("h3", { text: "Cesta mapou" }),
      el("ol", {},
        step("Mapa se čte zleva doprava.", "Vlevo je vybraná část, napravo od ní to, na co se rozpadá. Každý bod uvnitř je skutečný kus kódu; barva říká, o jaký druh části jde."),
        step("Kliknutí na část na ni mapu přesune.", "Část se posune doleva a vpravo se objeví její části; u funkce se otevře kód. Kolečko myši přibližuje, tažením se mapa posouvá."),
        step("Nahoře vpravo je, kdo vybranou část používá, dole, co používá ona.", "Kliknutím se dá přejít i tam. Přepínač Okolí tyto skupiny skryje."),
        step("Paprsek vede od části, která používá, k části, která je používána.", "Světlo po něm běží stejným směrem. Kliknutí na paprsek vypíše konkrétní místa v kódu."),
        step("Zpět o úroveň výš", "vede oblouk u levého okraje mapy, řádek s cestou nahoře, tlačítko O úroveň výš nebo klávesa Esc. Funguje i tlačítko Zpět v prohlížeči."),
        step("Hledání nahoře", "najde části podle názvu i podle textu v kódu – například nápis, který je vidět v programu.")),
      el("h3", { text: "Úprava kódu" }),
      el("ol", {},
        step("Otevřená funkce ukazuje svůj kód.", "Vlevo je vidět, kdo ji používá a co používá ona."),
        step("Záložka Hodnoty", "vypíše texty a čísla z kódu jako políčka. Jejich změna je nejbezpečnější úprava."),
        step("Záložka Řádek", "vysvětluje řádek, na kterém je kurzor."),
        step("Uložit", "nejdřív zkontroluje zápis. Při chybě se nic neuloží a chybný řádek se označí."),
        step("Každé uložení jde vrátit", "v Historii. Tlačítko Změny ukazuje rozdíl proti poslední odeslané verzi a umí změny odeslat na GitHub.")),
      el("h3", { text: "Značky na mapě" }),
      el("ul", { class: "legend" },
        ...[["folder", "Složka"], ["file", "Soubor"], ["section", "Oddíl velkého souboru"], ["class", "Třída – skupina funkcí"],
          ["function", "Funkce – pojmenovaný kus kódu"], ["value", "Hodnota – pojmenované číslo, text nebo seznam"],
          ["code", "Volný kód – příkazy mimo funkce"]].map(([kind, text]) => el("li", { class: `k-${kind}` },
          el("span", { class: "kind-icon", html: icon(kind) }), text)),
        el("li", {}, el("span", { class: "legend-line" }), "plný paprsek: jistá vazba"),
        el("li", {}, el("span", { class: "legend-line dashed" }), "čárkovaný paprsek: pravděpodobná vazba (odhad podle názvu)"))),
    actions: [{ label: "Zavřít", value: null, kind: "primary" }],
  });
}
