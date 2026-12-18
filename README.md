# Mapa kódu

Aplikace pro čtení a úpravu kódu bez znalosti programování. Kód projektu ukazuje po částech – složky,
soubory, třídy, funkce a hodnoty – a u každé části, kde se používá a co používá ona. Texty a čísla
zapsané v kódu se upravují jako pole formuláře. Před uložením aplikace změnu zkontroluje, řekne běžnou
větou, co se změnilo, a každé uložení jde vrátit.

Běží na vlastním počítači, nic neposílá na internet (kromě odeslání změn na GitHub na vyžádání).

## Co jde změnit a co aplikace ověří

| Změna | Jak se dělá | Co aplikace ověří |
| --- | --- | --- |
| Text, který program zobrazuje | hledání podle znění → pole v záložce Hodnoty | že se změnil jen text; kde je tentýž text ještě; že se program načte |
| Číslo, přepínač ano/ne | pole v záložce Hodnoty | že se změnila jen hodnota; že se program načte; testy projektu |
| Položka seznamu nebo slovníku | tlačítko Přidat položku | zápis (uvozovky, čárky) udělá aplikace |
| Text, který je zároveň klíč | pole je zamčené; po odemknutí aplikace nabídne změnu na všech místech | vypíše místa, kde kód stejný text hledá |
| Podmínka, výpočet, nové chování | ručně v kódu, nebo přes Zadání pro asistenta | jen zápis, načtení programu a testy – ne to, jestli kód dělá, co má |

Aplikace nikdy netvrdí, že změna „funguje“. Říká jen to, co ověřila: zápis, načtení programu a výsledek
testů. Prošlé testy znamenají, že se nerozbilo nic z toho, co hlídají.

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

## Procházení projektu

- Nahoře je vybraná část (složka, soubor, třída) s popisem, pod ní seznam **Obsah**. Řádek seznamu vede
  dovnitř; u funkce nebo hodnoty se otevře její kód.
- **Kde se používá / Co sama používá** jsou dva rozbalovací seznamy. Číslo u řádku vypíše konkrétní
  řádky kódu. Štítek „pravděpodobně“ znamená vazbu odhadnutou podle názvu.
- **Hledání** (klávesa `/`) rozlišuje, co nález je: text nebo číslo zapsané v programu (s rolí – hodnota,
  klíč, výchozí hodnota), část kódu podle názvu, ostatní řádky kódu, dokumentace a testy. Číslo se najde
  s čárkou i s tečkou. U každé skupiny je celkový počet nálezů.
- První obrazovka projektu má oddíl **Stav projektu**: neodeslané změny, testy projektu a přehled toho,
  co aplikace u změny ověří.
- **Nový soubor / Nová funkce nebo hodnota** – tlačítko u vybrané části. Název se převede do podoby,
  kterou kód snese, a na konec souboru se vloží připravená kostra (Python a JavaScript).
- Zpět vede řádek s cestou nahoře, tlačítko „O úroveň výš“ a klávesa Esc. Pojmy z kódu vysvětluje
  okno **Pojmy** a nápověda po najetí myší.

## Úprava kódu

Otevřená část ukáže vlevo kód a vpravo tři záložky.

- **Hodnoty** – texty, čísla a přepínače ano/ne z kódu jako pole formuláře, s názvem, rolí a poznámkou
  z kódu. U textu je uvedeno, kde je v kódu ještě. Text, který kód jinde hledá (klíč), je zamčený.
  U čísla, jehož změna by se v programu neprojevila (je jen výchozí hodnotou, kterou každé použití
  přepisuje), je to uvedeno. U seznamu a slovníku je formulář **Přidat položku**.
- **Řádek** – co je řádek, na kterém stojí kurzor: kde leží, co znamenají jeho znaky, odkud se berou
  názvy, které používá.
- **Okolí** – kde se část používá a co sama používá.

Pod tlačítky aplikace průběžně říká, co rozpracovaná úprava je („Změněn text … na …“), a upozorní,
když zasahuje do něčeho, na co navazuje jiný kód. U nových řádků uvede, pod kterou podmínku nebo
opakování jsou odsazené.

Když se mění text, který je v kódu i jinde, uložení vypíše ostatní místa s okolními řádky. U místa,
které s upravovaným podle kódu souvisí, je uveden důvod (kód text hledá, stejný vstup, stejný seznam).
Zaškrtnutá místa se změní zároveň. Texty v testech aplikace nepřepisuje: test, který čeká starý text,
potom neprojde a jeho úprava je práce pro asistenta.

**Uložit** (Ctrl+S) postupně: ověří, že se soubor mezitím nezměnil → zkontroluje zápis (chyba se nikdy
neuloží) → upozorní na odstraněný název, na text, který kód hledá jinde, a na další pasti → zkusí, jestli
se program s touto změnou načte → zapíše soubor a uloží verzi do Historie. Po uložení zůstane na obrazovce
potvrzení: co se změnilo, co bylo ověřeno, tlačítko pro spuštění testů a **Vrátit toto uložení**.

- **Zadání pro asistenta** připraví text s popisem místa, kódem části, jejím okolím a testy. Vkládá se
  do rozhovoru s AI asistentem nebo se pošle programátorovi. Nic se neodesílá samo.
- **Historie** obsahuje každé uložení s větou o tom, co se změnilo, a umí soubor vrátit.
- **Změny** ukazují rozdíl proti poslední verzi odeslané na GitHub, umí soubor vrátit, změny odeslat
  a stáhnout novinky kolegů. Uložená změna je do odeslání jen v tomto počítači. Odeslání i stažení
  spojí místní změny se změnami kolegů. Když oba změnili stejné místo, aplikace nic nespojuje: místní
  změny zůstanou, jak byly, a spojení je práce pro programátora nebo asistenta.
- **Poznámka** k libovolné části se ukládá do `.mapa-kodu.json` ve složce projektu.

### Kontrola načtení a testy

Obojí spouští Python, ve kterém běží aplikace, v samostatném procesu a s časovým limitem. Projekt, který
potřebuje další balíčky, je musí mít v tomto Pythonu nainstalované; jinak aplikace uvede, že kontrolu
nešlo provést. Testy se spouštějí přes `pytest`, je-li nainstalovaný, jinak přes `unittest`.
Kontrolu načtení jde pro projekt vypnout v `.mapa-kodu.json`: `{"overeni": {"nacteni": false}}`.

Kontrola načtení zjistí, že se soubory programu dají načíst; kód uvnitř funkcí neprovádí. Testy
ověří jen to, co autor projektu testy pokryl. Varování před uložením znají několik častých chyb
(porovnání s hodnotou, která může chybět, posun měsíce v datu, ztracená vložená hodnota v textu,
číslo zapsané s čárkou). Správnost nové podmínky nebo výpočtu aplikace neposoudí.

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

Výchozí vzhled je světlý. Tlačítko s měsícem přepíná mezi světlým a tmavým vzhledem.

## Kde jsou data

- Uložené verze (Historie) a seznam naposledy otevřených projektů: `~/.mapa-kodu`
  (jinou složku určí proměnná `MAPA_KODU_HOME`). Do projektu se nezapisují.
- Poznámky a nastavení ověřování: `.mapa-kodu.json` ve složce projektu (patří do repozitáře).

## Pro vývoj

- Testy: `python -m unittest discover -s tests` a `node --test`
- Kontrola rozhraní se snímky obrazovky: `node tests/ui_check.js` (viz hlavička souboru)
- Pokyny pro práci v repozitáři: `CLAUDE.md`
