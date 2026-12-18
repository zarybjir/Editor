// Dialogs: choosing a project, changes against the last sent version, saved versions, the glossary,
// a prepared request for an assistant.

import * as api from "./api.js";
import { KIND } from "./graph.js";
import { confirmDialog, dialog, diffView, el, formatTime, icon, toast } from "./ui.js";
import { testsBlock } from "./verify.js";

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
  const news = el("p", { class: "muted" });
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
    const parts = [status.files.length ? `Změněné soubory: ${status.files.length}` : "Žádné neodeslané úpravy souborů"];
    if (status.ahead) parts.push(`připraveno k odeslání: ${status.ahead}`);
    summary.replaceChildren(`${parts.join(" · ")}. Uložené změny jsou zatím jen v tomto počítači; kolegové je dostanou po odeslání a po stažení novinek u sebe. `,
      el("span", { class: "term", title: "Větev – pojmenovaná řada verzí projektu na GitHubu. Odesílá se do té, která je právě otevřená.", text: `Větev ${status.branch || "?"}.` }));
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
  pullButton.addEventListener("click", async () => {
    await run(pullButton, "git/pull", {});
    news.textContent = "";
  });
  fill();
  api.get("git/incoming").then((incoming) => {
    if (incoming.error || !incoming.count) return;
    const who = [...new Set(incoming.commits.map((item) => item.author))].slice(0, 3).join(", ");
    const first = incoming.commits[0];
    let text = `Na GitHubu čekají změny kolegů: ${incoming.count} (${who}). Poslední: ${first.subject} · ${formatTime(first.time)}.`;
    const clash = incoming.conflicts || [];
    const overlap = (incoming.overlap || []).filter((path) => !clash.includes(path));
    if (clash.length) text += ` Stejné místo jako místní změna mění: ${clash.join(", ")}; takové úpravy aplikace sama nespojí.`;
    if (overlap.length) text += ` Stejný soubor, jiné místo: ${overlap.join(", ")}.`;
    news.textContent = text;
  }).catch(() => {});
  await dialog({
    title: "Změny oproti poslední odeslané verzi",
    wide: true,
    body: el("div", { class: "split-dlg" }, summary, news, el("div", { class: "split" }, files, detail),
      testsBlock({ go: () => {}, compact: true }),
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
        entry.label ? el("p", { text: entry.label }) : null,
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
      el("p", { class: "muted", text: "Každé uložení v této aplikaci. Zeleně přidané řádky, červeně odebrané; změněná část řádku je zvýrazněná." }),
      el("div", { class: "split" }, list, detail)),
  });
}

const TERMS = [
  ["Text v uvozovkách", "Buď znění, které program zobrazuje, nebo klíč, podle kterého se místa v kódu poznají. U každého textu je v záložce Hodnoty uvedeno, kde je v kódu ještě."],
  ["Klíč", "Text, podle kterého kód něco hledá nebo páruje dvě místa. Na všech místech musí být stejný; změna jen na jednom ho rozbije."],
  ["Výchozí hodnota", "Hodnota, která platí, dokud ji jiné místo (například nastavení programu) nenahradí vlastní."],
  ["Seznam a slovník", "Seznam jsou položky v zapsaném pořadí. Slovník jsou dvojice klíč → hodnota; na pořadí nezáleží."],
  ["Podmínka", "Řádek začínající slovem if. Odsazené řádky pod ním se provedou, jen když podmínka platí."],
  ["Odsazení", "Mezery na začátku řádku. V Pythonu určují, ke které podmínce nebo funkci řádek patří."],
  ["Komentář a popis", "Poznámka pro lidi (za znakem # nebo v trojitých uvozovkách). Program ji přeskakuje."],
  ["Kontrola zápisu", "Před uložením se ověří, že kód je zapsaný podle pravidel jazyka. Neříká nic o tom, jestli kód dělá, co má."],
  ["Načtení programu", "Před uložením aplikace zkusí kód programu načíst tak, jako při jeho spuštění. Zachytí chybu, kvůli které by se program vůbec nespustil."],
  ["Test", "Malý kus kódu, který pustí část programu na vzorových datech a porovná výsledek s očekávaným. Prošlé testy znamenají, že se nerozbilo nic z toho, co hlídají."],
  ["Historie", "Každé uložení v této aplikaci, s možností vrátit soubor do stavu před ním."],
  ["Změny a odeslání", "Uložená změna je jen v tomto počítači. Odesláním se dostane na GitHub; kolegové ji získají stažením novinek."],
  ["Větev", "Pojmenovaná řada verzí projektu na GitHubu."],
  ["Zadání pro asistenta", "Připravený text, který popisuje místo v kódu a požadovanou změnu pro AI asistenta nebo programátora. Hodí se pro podmínky, výpočty a nové chování."],
];

export function helpDialog() {
  return dialog({
    title: "Pojmy",
    wide: true,
    body: el("div", { class: "help" },
      el("h3", { text: "Části kódu" }),
      el("dl", { class: "terms" },
        ["folder", "file", "section", "class", "function", "value", "code"].flatMap((kind) => [
          el("dt", { class: `k-${kind}` }, el("span", { class: "kind-icon", html: icon(kind) }), KIND[kind].one),
          el("dd", { text: KIND[kind].plain })])),
      el("h3", { text: "Pojmy při úpravě" }),
      el("dl", { class: "terms" }, TERMS.flatMap(([term, text]) => [el("dt", { text: term }), el("dd", { text })])),
      el("p", { class: "muted", text: "Štítek „pravděpodobně“ u vazby znamená, že ji aplikace odhadla podle názvu a nemusí platit." })),
    actions: [{ label: "Zavřít", value: null, kind: "primary" }],
  });
}

// A text for an AI assistant or a programmer: the place, its surroundings and the wish in the user's words.
// context: {id, line, payload (unsaved edit or null), sentence}
export function briefDialog(context) {
  const wish = el("textarea", { class: "field", rows: "3", id: "brief-wish",
    placeholder: "Popis tak, jak se to projeví v programu: kde, kdy, co je teď a jak to má být." });
  const output = el("textarea", { class: "field brief-text", rows: "16", readonly: true, spellcheck: "false", "aria-label": "Připravené zadání" });
  const copy = el("button", { class: "btn primary", type: "button", text: "Zkopírovat" });
  let timer = 0;
  const build = async () => {
    try {
      const data = await api.post("brief", { id: context.id, line: context.line, wish: wish.value, sentence: context.sentence || "", ...(context.payload || {}) });
      output.value = data.text;
    } catch (error) {
      output.value = error.message;
    }
  };
  wish.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(build, 300);
  });
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(output.value);
      toast("Zadání je zkopírované do schránky.");
    } catch (error) {
      output.focus();
      output.select();
      toast("Text je označený; zkopíruje se klávesami Ctrl+C.");
    }
  });
  build();
  return dialog({
    title: "Zadání pro asistenta nebo programátora",
    wide: true,
    body: el("div", { class: "brief" },
      el("label", { for: "brief-wish" }, "Co má program dělat jinak"), wish,
      el("label", {}, "Připravený text"), output,
      el("p", { class: "muted", text: "Text obsahuje popis místa a části kódu projektu, žádná data z programu. Vkládá se do rozhovoru s asistentem; hotovou změnu pak ukáže okno Změny." }),
      el("div", { class: "row end" }, copy)),
    onOpen: () => wish.focus(),
  });
}
