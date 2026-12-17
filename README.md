# Mapa kódu

Aplikace pro čtení a úpravu kódu bez znalosti programování. Projekt ukazuje jako mapu: od složek přes
soubory a třídy až k jednotlivým funkcím. Šipky mezi částmi ukazují, co na co navazuje. Na nejnižší
úrovni je vidět samotný kód, který jde upravit a bezpečně uložit.

Běží na vlastním počítači, nic neposílá na internet (kromě odeslání změn na GitHub, pokud o ně požádáte).

## Spuštění

Potřeba je jen Python 3.9 nebo novější (https://www.python.org/downloads/, při instalaci zaškrtnout
„Add python.exe to PATH“). Žádné další balíčky se neinstalují.

- **Windows:** dvojklik na `run_editor.bat`. Složku projektu lze na soubor i přetáhnout.
- **macOS / Linux:** `./run_editor.sh [složka projektu]`
- Odkudkoli: `python -m codemap [složka projektu]`

Aplikace se otevře ve vlastním okně (využije Edge nebo Chrome, které v počítači už jsou; bez nich se
otevře jako karta ve výchozím prohlížeči). Zavřením okna se ukončí. Při prvním spuštění nabídne
ukázkový projekt `examples/obchod`, na kterém jde všechno vyzkoušet.

Projekt je složka s kódem – typicky složka stažená z GitHubu (`git clone …`).

## Jak se s mapou pracuje

1. **Mapa ukazuje vždy jednu úroveň.** Nejdřív složky, v nich soubory, v souboru třídy a funkce.
2. **Kliknutí část vybere** – vpravo se ukáže popis a seznam „používá“ / „je používáno z“.
   **Druhé kliknutí (nebo dvojklik) část otevře** a mapa sestoupí o úroveň níž.
3. **Šipka vede od části, která používá, k části, která je používána.** Kliknutí na šipku vypíše
   konkrétní řádky, kde k použití dochází. Čárkovaná šipka je odhad podle názvu.
4. **Okolí** (přepínač vpravo nahoře) přidá části mimo zobrazenou úroveň, se kterými je propojená.
   U husté mapy se šipky, které jen zkracují cestu přes jinou část, ukážou až po výběru části
   (nebo přepínačem **Všechny šipky**).
5. **Zpět** vede řádek s cestou nahoře, tlačítko „O úroveň výš“, klávesa Esc i tlačítko Zpět.
6. **Hledání** (klávesa `/`) najde části podle názvu i podle textu v kódu. Kdo chce změnit nápis,
   který vidí v programu, napíše ho do hledání a dostane se přímo na místo, odkud se bere.

Mapou se pohybuje tažením myší, kolečko přibližuje.

## Jak se upravuje kód

Otevřená funkce (nebo hodnota) ukáže vlevo své okolí – kdo ji používá a co používá ona – a vpravo kód.

- Záložka **Hodnoty** vypíše texty, čísla a přepínače ano/ne z kódu jako políčka formuláře.
  Změna hodnoty v políčku je nejbezpečnější úprava.
- Záložka **Řádek** vysvětluje řádek, na kterém je kurzor, a odkazuje na části, které řádek používá.
- Záložka **Pravidla** shrnuje, na co si v daném jazyce dát pozor (odsazení, závorky, uvozovky).
- **Zkontrolovat** ověří zápis bez uložení. **Uložit** (Ctrl+S) ukládá jen po úspěšné kontrole:
  při chybě v zápisu se neuloží nic a chybný řádek se označí. Když úprava odstraní název, který
  používá jiný kód, aplikace na to upozorní a uložení chce potvrdit.
- **Historie** obsahuje každé uložení a umí soubor vrátit do stavu před ním.
- **Změny** ukazují rozdíl proti poslední verzi odeslané na GitHub, umí soubor vrátit, změny
  odeslat (`commit` + `push`) a stáhnout novinky (`pull`).
- **Poznámka** k libovolné části se ukládá do `.mapa-kodu.json` ve složce projektu, zobrazuje se
  na mapě a prohledává se.

## Co mapa umí přečíst

| Jazyk | Přesnost |
| --- | --- |
| Python | přesná stavba souboru (`ast`), vazby včetně metod přes `self` a jednoduchého odvození typů |
| Kotlin, Java, JavaScript, TypeScript, HTML se skripty, C#, Go, Rust, Swift | stavba podle složených závorek a klíčových slov, vazby podle názvů (nejisté jsou čárkované) |
| ostatní textové soubory | soubor jako celek, odkazy na jiné soubory podle jejich názvu |

Popisy částí se berou z komentářů a dokumentačních řetězců v kódu, popisy souborů také z řádků
tvaru ``- `cesta/soubor.py` – popis`` v `README.md` a `CLAUDE.md` projektu.

Velký soubor se na mapě dělí na oddíly podle komentářů typu `# ---- název ----` nebo
`/* ---------- název ---------- */`.

## Vzhled

Výchozí vzhled je „vesmír“: části kódu jako svítící neurony, vazby jako spoje mezi nimi; po vybrané
vazbě běží signál ve směru od používající části k používané. Tlačítko s měsícem přepíná na světlý vzhled.

## Kde jsou data

- Uložené verze (Historie) a seznam naposledy otevřených projektů: `~/.mapa-kodu`
  (jinou složku určí proměnná `MAPA_KODU_HOME`). Do projektu se nezapisují.
- Poznámky: `.mapa-kodu.json` ve složce projektu (patří do repozitáře).

## Pro vývoj

- Testy: `python -m unittest discover -s tests` a `node --test`
- Kontrola rozhraní se snímky obrazovky: `node tests/ui_check.js` (viz hlavička souboru)
- Pokyny pro práci v repozitáři: `CLAUDE.md`
