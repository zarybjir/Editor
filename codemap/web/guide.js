// Plain-language help for someone who does not program: what the line under the cursor does
// and the few rules that keep an edit safe. Pure functions, no DOM.

import { family } from "./highlight.js";

const PYTHON_LINES = [
  [/^\s*$/, "Prázdný řádek", "Slouží jen přehlednosti, na chování programu nemá vliv."],
  [/^\s*#/, "Komentář", "Poznámka pro lidi. Program ji přeskakuje, lze ji volně upravit nebo dopsat."],
  [/^\s*[rRbBuUfF]*("""|''')/, "Popis", "Text popisující funkci nebo soubor. Na chování programu nemá vliv."],
  [/^\s*@/, "Značka nad funkcí", "Mění způsob, jakým se funkce pod ní používá. Obvykle se neupravuje."],
  [/^\s*(async\s+)?def\s+(\w+)/, "Začátek funkce", "Funkce je pojmenovaný kus kódu. Názvy v závorce jsou "
    + "vstupní hodnoty. Odsazené řádky pod tímto řádkem jsou její obsah. Změna názvu rozbije místa, která ji volají."],
  [/^\s*class\s+(\w+)/, "Začátek třídy", "Třída sdružuje funkce a hodnoty, které patří k sobě. "
    + "Odsazené řádky pod tímto řádkem jsou její obsah."],
  [/^\s*if\b/, "Podmínka", "Odsazené řádky pod ní se provedou jen tehdy, když podmínka platí. "
    + "Řádek musí končit dvojtečkou."],
  [/^\s*elif\b/, "Další podmínka", "Zkouší se, jen když předchozí podmínka neplatila."],
  [/^\s*else\b/, "Jinak", "Odsazené řádky se provedou, když žádná z předchozích podmínek neplatila."],
  [/^\s*for\b/, "Opakování pro každou položku", "Odsazené řádky se provedou postupně pro každou položku seznamu."],
  [/^\s*while\b/, "Opakování, dokud platí podmínka", "Odsazené řádky se opakují, dokud podmínka platí."],
  [/^\s*return\b/, "Výsledek funkce", "Funkce tady končí a vrací hodnotu tomu, kdo ji zavolal."],
  [/^\s*(import|from)\b/, "Načtení jiného souboru", "Zpřístupní funkce z jiného souboru nebo knihovny. "
    + "Odstranění rozbije řádky, které je používají."],
  [/^\s*try\b/, "Pokus", "Odsazené řádky se zkusí provést; případnou chybu zachytí část „except“ níže."],
  [/^\s*except\b/, "Ošetření chyby", "Provede se, když v části „try“ nastala chyba."],
  [/^\s*finally\b/, "Úklid", "Provede se vždy, ať už chyba nastala, nebo ne."],
  [/^\s*raise\b/, "Ohlášení chyby", "Zastaví běh a ohlásí chybu s uvedeným textem."],
  [/^\s*with\b/, "Práce s něčím otevřeným", "Například se souborem; po skončení odsazených řádků se samo zavře."],
  [/^\s*(pass|break|continue)\b/, "Řídicí slovo", "pass = nic nedělat, break = ukončit opakování, "
    + "continue = přejít na další položku."],
  [/^\s*[\w.\[\]"', ]+\s*(\+|-|\*|\/)?=(?!=)/, "Uložení hodnoty", "Do názvu vlevo od znaku = se uloží hodnota "
    + "vpravo. Text musí zůstat v uvozovkách, číslo bez uvozovek."],
  [/^\s*[\w.]+\(.*\)?\s*$/, "Volání funkce", "Spustí jinou funkci. Hodnoty v závorce jsou její vstupy, "
    + "oddělují se čárkou."],
  [/^\s*[)\]}],?\s*$/, "Konec závorky", "Uzavírá závorku otevřenou výše. Každá otevřená závorka musí být zavřená."],
];

const BRACE_LINES = [
  [/^\s*$/, "Prázdný řádek", "Slouží jen přehlednosti, na chování programu nemá vliv."],
  [/^\s*(\/\/|\/\*|\*)/, "Komentář", "Poznámka pro lidi. Program ji přeskakuje, lze ji volně upravit nebo dopsat."],
  [/^\s*@\w+/, "Značka", "Doplňuje informaci k funkci nebo třídě pod ní. Obvykle se neupravuje."],
  [/^\s*(import|package|using)\b/, "Načtení jiného souboru", "Zpřístupní kód z jiného souboru nebo knihovny."],
  [/\b(fun|function|func|fn)\s+[\w.<>$]+\s*\(/, "Začátek funkce", "Funkce je pojmenovaný kus kódu. Její obsah je "
    + "mezi složenými závorkami { }. Změna názvu rozbije místa, která ji volají."],
  [/\b(class|interface|object|struct|enum)\s+\w+/, "Začátek třídy", "Třída sdružuje funkce a hodnoty, které "
    + "patří k sobě. Její obsah je mezi složenými závorkami { }."],
  [/^\s*(\}\s*)?else\s+if\b/, "Další podmínka", "Zkouší se, jen když předchozí podmínka neplatila."],
  [/^\s*if\b/, "Podmínka", "Kód ve složených závorkách za ní se provede jen tehdy, když podmínka v kulatých "
    + "závorkách platí."],
  [/^\s*(\}\s*)?else\b/, "Jinak", "Provede se, když předchozí podmínka neplatila."],
  [/^\s*(for|while|do)\b/, "Opakování", "Kód ve složených závorkách se provádí opakovaně."],
  [/^\s*(when|switch)\b/, "Výběr z možností", "Podle hodnoty se provede jedna z vypsaných větví."],
  [/^\s*return\b/, "Výsledek funkce", "Funkce tady končí a vrací hodnotu tomu, kdo ji zavolal."],
  [/^\s*(try|catch|finally|throw)\b/, "Ošetření chyb", "try = zkusit, catch = co dělat při chybě, "
    + "throw = ohlásit chybu."],
  [/^\s*((private|public|internal|protected|static|final|const|export|override|lateinit)\s+)*(val|var|let|const)\s+[\w$]+/,
    "Pojmenovaná hodnota", "Zakládá název a ukládá do něj hodnotu vpravo od znaku =. Text musí zůstat "
    + "v uvozovkách, číslo bez uvozovek."],
  [/^\s*[\w$.\[\]]+\s*(\+|-|\*|\/)?=(?!=)/, "Uložení hodnoty", "Do názvu vlevo od znaku = se uloží hodnota vpravo."],
  [/^\s*[\w$.]+\(.*\)?;?\s*$/, "Volání funkce", "Spustí jinou funkci. Hodnoty v závorce jsou její vstupy, "
    + "oddělují se čárkou."],
  [/^\s*[)\]}]+[;,]?\s*$/, "Konec bloku", "Uzavírá závorku otevřenou výše. Každá otevřená závorka musí být zavřená."],
];

const OTHER_LINES = {
  json: [[/^\s*"[^"]*"\s*:/, "Položka nastavení", "Vlevo je název v uvozovkách, za dvojtečkou hodnota. "
    + "Položky se oddělují čárkou; za poslední položkou čárka být nesmí."]],
  markdown: [[/^\s*#/, "Nadpis", "Počet znaků # určuje úroveň nadpisu."],
    [/^\s*[-*]\s/, "Odrážka", "Položka seznamu."]],
  batch: [[/^\s*(rem\b|::)/i, "Komentář", "Poznámka pro lidi, příkazový řádek ji přeskakuje."]],
};

// -> {title, text} for one line of code
export function lineHelp(line, lang) {
  const kind = family(lang);
  const table = kind === "python" ? PYTHON_LINES : kind === "brace" || kind === "markup" ? BRACE_LINES
    : OTHER_LINES[lang] || [];
  for (const [pattern, title, text] of table) {
    if (pattern.test(line)) return { title, text };
  }
  if (!line.trim()) return { title: "Prázdný řádek", text: "Slouží jen přehlednosti." };
  if (kind === "plain" || kind === "hash" || kind === "batch") {
    return { title: "Řádek textu", text: "V tomto typu souboru se řádky čtou tak, jak jsou napsané." };
  }
  return { title: "Pokračování výrazu", text: "Řádek je součástí delšího zápisu, který začíná výše nebo "
    + "pokračuje níže. Při úpravě je potřeba zachovat závorky a čárky." };
}

export function rules(lang) {
  const kind = family(lang);
  const shared = [
    "Bezpečné je měnit texty v uvozovkách, čísla a komentáře. K tomu slouží záložka Hodnoty.",
    "Uvozovky a závorky jsou vždy v páru: co se otevře, musí se zavřít.",
    "Názvy funkcí a hodnot se neměňte, pokud není jasné, kde všude se používají (mapa vlevo to ukazuje).",
    "Před uložením proběhne kontrola. Uložené změny jde kdykoli vrátit přes Historii.",
  ];
  if (kind === "python") {
    return [
      "Odsazení (mezery na začátku řádku) je v Pythonu součástí kódu: řádky stejného bloku musí začínat "
        + "stejným počtem mezer.",
      "Řádek s if, for, def a podobně končí dvojtečkou a další řádek je odsazený o 4 mezery víc.",
      ...shared,
    ];
  }
  if (kind === "brace" || kind === "markup") {
    return [
      "Bloky kódu jsou ve složených závorkách { }. Odsazení je jen pro přehlednost.",
      "Položky v závorkách se oddělují čárkou.",
      ...shared,
    ];
  }
  if (lang === "json") {
    return ["Názvy i texty jsou v dvojitých uvozovkách.", "Položky odděluje čárka; za poslední položkou být nesmí.",
      ...shared.slice(1)];
  }
  return shared.slice(1);
}

// Unit of indentation used in the text ("    ", "  " or a tab).
export function indentUnit(text) {
  let smallest = 0;
  for (const line of text.split("\n")) {
    const found = /^(\s+)\S/.exec(line);
    if (!found) continue;
    if (found[1].includes("\t")) return "\t";
    if (!smallest || found[1].length < smallest) smallest = found[1].length;
  }
  return smallest === 2 ? "  " : "    ";
}
