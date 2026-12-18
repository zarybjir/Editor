# CLAUDE.md

Pokyny pro práci v tomto repozitáři.

## Projekt

Mapa kódu: místní aplikace, ve které uživatel bez znalosti programování prochází kód po částech
(projekt → složka → soubor → třída → funkce → kód) a kód sám upravuje. Uživatelé jsou vlastník
repozitáře a jeho kolegové: kód jim píše Claude, oni v něm dělají úpravy (texty, čísla, položky
seznamů) a upravovaný program nemusí dobře znát. Skutečný případ užití je desktopová aplikace v Pythonu
(repozitář `biometan`); na ní se nové chování zkouší.
Hlavní požadavky: přehlednost, viditelné návaznosti, uložení, které nic nerozbije, a poctivé sdělení
toho, co aplikace ověřila a co ne. Popis pro uživatele: `README.md`.

Tři druhy úprav, ke kterým se aplikace chová různě:

1. Hodnota (text, číslo, ano/ne, položka seznamu) – pole formuláře; zápis dělá aplikace a ověří ho.
2. Text, který je zároveň klíč – pole je zamčené, uložení varuje a nabídne změnu všech míst najednou.
3. Logika (podmínka, výpočet, nové chování) – aplikace ověří jen zápis, načtení a testy, řekne to
   a připraví Zadání pro asistenta.

Server je čistý Python (jen standardní knihovna, Python 3.9+), rozhraní je stránka v čistém
JavaScriptu (moduly ES, bez sestavování a bez balíčků). Zobrazuje se ve vlastním okně (Edge/Chrome
v režimu `--app`), záložně v prohlížeči.

## Příkazy

- Spuštění: `python -m codemap [složka]`; na Windows `run_editor.bat`, jinde `./run_editor.sh`.
  `--port N`, `--browser` (karta ve výchozím prohlížeči), `--no-browser` (jen server, pro testy).
- Testy: `python -m unittest discover -s tests` (běží i přes `pytest`) a `node --test`.
- Kontrola rozhraní: server nad **kopií** `examples/obchod` (skript ukládá změny), potom
  `node tests/ui_check.js http://127.0.0.1:8765/ <složka pro snímky> [měřítko] [kroky]` (Playwright).
  Skript končí chybou při chybě v konzoli nebo nesplněném očekávání. Snímky po každé změně rozhraní
  prohlédnout, ne jen ověřit, že skript doběhl.
- `MAPA_KODU_HOME` = jiná složka pro historii a nastavení (testy ji vždy přesměrují),
  `MAPA_KODU_BROWSER` = prohlížeč pro vlastní okno.

## Struktura

- `codemap/__main__.py` – start: otevře projekt, spustí server, otevře okno; zavření okna ukončí server.
- `codemap/window.py` – vlastní okno: hledání Edge/Chrome, příkaz `--app` s vlastním profilem.
- `codemap/server.py` – `ThreadingHTTPServer` na `127.0.0.1`, `App` (cesty `/api/...` → metody), statické
  soubory z `codemap/web`. Kontrola hlavičky `Host` a přístupového kódu `X-Mapa-Token`.
- `codemap/project.py` – `Project`: seznam souborů (`git ls-files`, jinak procházení složek), mezipaměť
  rozborů, `graph()` (uzly a vazby pro stránku), oddíly velkých souborů, odkazy na soubory podle
  názvu, přidání souboru a části, `restore()`, poznámky a nastavení projektu (`options()`).
- `codemap/assist.py` – `Assist` (jeden na projekt, `project.assist`): spojuje fakta o kódu, běhy
  Pythonu projektu a mapu. `save()` (celý postup uložení), `assess()` (co rozpracovaná úprava je),
  `values()` (hodnoty části s rolemi), `twins()` (stejný text jinde), `load_gate()` (načte se program?),
  testy (`tests_*`), `search()` (nálezy podle druhu), `brief()` (zadání pro asistenta).
- `codemap/pyfacts.py` – fakta o Pythonu přes `ast`: `literals()` (každý text, číslo a přepínač s rolí
  a názvem), `signatures()`, `TextIndex` (kde je tentýž text), `containers()`, `add_item()`.
- `codemap/changes.py` – `describe()` (věta o změně a seznam změněných hodnot), `traps()` (pasti, které
  zápis nepozná), označení změněných znaků pro porovnání.
- `codemap/pyexplain.py` – `explain()`: co je řádek, kde leží, odkud se berou jeho názvy, vstupy zápisu,
  jehož je řádek součástí, a kde platí výchozí hodnoty; `unused_defaults()`: čísla, jejichž změna se
  v programu neprojeví (jsou jen výchozí hodnotou vstupu, kterou každé volání přepíše).
- `codemap/runner.py` – běhy v samostatném procesu s časovým limitem: `load_check()` (import všech modulů
  projektu, i s navrženým textem místo souboru), `TestRun` (pytest nebo unittest), věty o výsledku.
- `codemap/pyanalysis.py` – Python přes `ast`: části souboru (`Symbol`), odkazy (`Ref`), `PyResolver`
  (importy, `self.metoda`, typy atributů a parametrů).
- `codemap/braces.py` – jazyky se složenými závorkami (`SPECS`): zamaskování řetězců a komentářů,
  bloky, deklarace podle klíčových slov a hlaviček, `BraceResolver`. HTML = JavaScript uvnitř `<script>`.
- `codemap/checks.py` – kontrola zápisu před uložením (Python `ast`, JSON, XML, párování závorek),
  české věty pro časté překlepy (číslo s mezerou nebo čárkou, chybějící čárka, dvojtečka, závorka),
  `edit_warnings()`: platný zápis, který kód čte jinak, než je napsaný (`20,000`, dva texty za sebou,
  liché odsazení).
- `codemap/history.py` – uložené verze (před/po) mimo projekt, porovnání řádků.
- `codemap/gittools.py` – stav, rozdíl, vrácení souboru, čekající změny kolegů (`incoming()` včetně
  odhadu, zda mění stejné místo). `send()` a `pull()` spojí místní změny se změnami kolegů; když to
  nejde, vrátí vše do stavu před pokusem (v souborech nikdy nezůstanou značky konfliktu) a řeknou to
  jednou větou. `explain` překládá chyby gitu.
- `codemap/textio.py` – čtení a zápis textu se zachováním kódování, BOM a konců řádků; atomický zápis.
- `codemap/model.py`, `languages.py`, `settings.py` – datové typy, tabulky přípon, nastavení aplikace.
- `codemap/web/graph.js` – mapa jako data: strom uzlů, `level()` (co je na úrovni vidět), `relations()`.
- `codemap/web/levelview.js` – úroveň projektu jako jeden sloupec: vybraná část, její obsah, rozbalovací seznamy vazeb. Jen DOM.
- `codemap/web/codepanel.js` – obrazovka s kódem: vlevo kód, pod tlačítky stav úpravy (věta o změně,
  varování, potvrzení po uložení), vpravo záložky Hodnoty / Řádek / Okolí.
- `codemap/web/editor.js`, `highlight.js`, `guide.js` – editor (textarea nad obarveným textem), obarvení
  a hodnoty z kódu, obecné vysvětlení řádku.
- `codemap/web/search.js`, `verify.js` – výsledky hledání po skupinách; blok s testy a Stav projektu.
- `codemap/web/app.js` – stav stránky, adresa `#/<id>?file=1&line=N`, přechody mezi částmi, po uložení
  návrat na stejné místo s potvrzením.
- `codemap/web/panels.js`, `ui.js`, `api.js` – dialogy (projekt, změny, historie, pojmy, zadání pro
  asistenta), prvky, volání serveru.
- `codemap/web/style.css` – vzhled panelů; barvy jen jako proměnné nahoře (výchozí je světlý vzhled, `data-theme="dark"` tmavý).
- `examples/obchod` – ukázkový projekt s vlastními testy; používají ho testy i kontrola rozhraní.
- `tests/` – jeden soubor testů na modul serveru (`test_<modul>.py`), `web.test.mjs`, `ui_check.js`.

## Pravidla a rozhodnutí

- **Žádné závislosti.** Server jen standardní knihovna, stránka bez balíčků a bez sestavování.
  Spouštěč nepoužívá virtuální prostředí. Důvod: uživatel aplikaci spouští dvojklikem a nic neinstaluje.
- **Uložení nesmí rozbít soubor.** `Assist.save` vždy: kontrola otisku souboru (změnil se mezitím na
  disku?) → kontrola zápisu → varování (odstraněný název, text hledaný jinde, pasti, program by se
  nenačetl) → záznam do historie → atomický zápis. Chybu v zápisu nejde vynutit ani s `force`;
  `force` potvrzuje jen varování. Změna na více místech se zapíše celá, nebo vůbec.
  Kódování, BOM a konce řádků souboru se zachovávají.
- **Aplikace neslibuje, co neověřila.** Nikdy netvrdí, že změna „funguje“, je „bezpečná“ nebo „bez
  chyb“. Říká, co se změnilo (věta z `changes.describe`) a co bylo ověřeno: zápis, načtení programu,
  výsledek testů. U logiky výslovně uvádí, že správnost neověřila.
- **Kód projektu běží jen v samostatném procesu** (`runner`), s časovým limitem, nikdy v procesu
  aplikace. Kontrola načtení nic nezapisuje do projektu. Běh, který nešel provést, se hlásí jako
  neprovedený, ne jako úspěch.
- **Fakta o kódu se nehádají.** Role hodnoty (klíč, hledaný text, výchozí hodnota…) je jen to, co plyne
  ze zápisu; kde zápis nic neříká, role je prázdná.
- **Bezpečnost serveru.** Jen `127.0.0.1`, hlavička `Host` musí být místní adresa, každé volání `/api/`
  nese kód zapsaný do stránky. Cesty jdou přes `Project.absolute` (nic mimo složku projektu).
  Nová cesta rozhraní musí tato pravidla dodržet.
- **Mapa nesmí lhát.** Vazba, kterou rozbor jen odhaduje podle názvu, má příznak `guess` (štítek
  „pravděpodobně“). Seznamy (vazby, nálezy hledání, hodnoty) se nezkracují potichu: co se nevejde,
  je uvedeno počtem.
- **Identifikátory uzlů** jsou součást adresy stránky i souboru poznámek: `/` projekt, `dir:cesta`
  složka, `cesta` soubor, `cesta::§N` oddíl, `cesta::Třída.metoda` část kódu. Neměnit bez převodu poznámek.
- **Historie je mimo projekt** (`~/.mapa-kodu`), poznámky v projektu (`.mapa-kodu.json`).
- **Uživatel je dospělý, který nerozumí kódu.** Vysvětlují se pojmy z kódu (`KIND[...].plain`, `ROLE`,
  okno Pojmy, nápověda po najetí myší), ne ovládání aplikace. Žádné očíslované návody, žádné poučování,
  žádné věty typu „klikněte sem“. Stručné popisky.
- **Přidávání kódu jde přes server** (`Project.create_file`, `Project.add_part`): název se ověřuje, kostra
  prochází stejnou kontrolou a historií jako uložení. Rozhraní název předem upraví (bez háčků a mezer).
- Nakreslená mapa (destičky a šipky) byla odstraněna: uživatelé hledají podle textu a pracují ve
  formuláři hodnot. Okolí části je seznam v záložce Okolí.
- Rozbor souboru nesmí vyhodit výjimku kvůli obsahu souboru: chyba se uloží do `FileInfo.problem`
  a soubor se ukáže jako celek.
- Nový jazyk se složenými závorkami = záznam v `braces.SPECS` + přípona v `languages.py` + test.
- Verze v `codemap/__init__.py` (`__version__`, `__released__`) se zvyšuje s každou změnou chování.

## Styl

- Texty aplikace česky, neutrálním tónem, bez oslovování a bez vykřičníků. Odborné slovo jen
  s vysvětlením (uživatel neprogramuje): „funkce – pojmenovaný kus kódu“.
- Názvy v kódu a komentáře anglicky. Komentář říká proč, ne co.
- Python: typové anotace u veřejných funkcí, řádky do 120 znaků, žádné globální stavy mimo `App`.
- JavaScript: moduly ES, `const`/`let`, žádné knihovny; DOM se staví pomocí `ui.el`.
  Text od uživatele a z kódu nikdy přes `innerHTML` (jen `text` nebo `highlight.render`, který escapuje).
- CSS: barvy jen přes proměnné v `:root`.
- Každá oprava chyby má test, který by chybu zachytil.

## Otevřené body

- `run_editor.bat` a vlastní okno přes Edge nebyly vyzkoušeny na skutečných Windows; stejně tak běhy
  `runner` (ukončení stromu procesů) jsou vyzkoušené jen na Linuxu.
- Odeslání a stažení přes git je vyzkoušené jen proti místnímu repozitáři; přihlášení ke GitHubu řeší
  git uživatele.
- Kontrola načtení a testy používají Python, ve kterém běží aplikace. Projekt s vlastním virtuálním
  prostředím zatím nejde nastavit.
- Kontrola načtení jen importuje moduly: kód uvnitř funkcí neprovádí a skripty v kořeni projektu,
  `__main__` a testy nenačítá (potvrzení po uložení to u změněného souboru uvede). Změnu textu, který se
  páruje s daty mimo kód (název sloupce v tabulce, klíč v souboru), nezachytí načtení ani testy; chrání
  před ní jen zámek klíčů a seznam stejných textů.
- `unittest` nenajde testy ve více samostatných složkách, které nejsou balíčky; `pytest` ano.
- Souvislost míst se stejným textem (`Assist.linked()`) se odvozuje jen z toho, co je v kódu napsané:
  hledání podle textu, stejný pojmenovaný vstup, stejný seznam, seznam jmenovaný v poznámce u vstupu.
  Místa bez důvodu může spojovat význam, který aplikace nepozná; proto nic nezaškrtává předem.
- Pasti v `changes.traps()` jsou vyjmenované tvary (porovnání s výsledkem, který může být prázdný, posun
  měsíce v datu, ztracená vložená hodnota v textu, číslo s čárkou). Jiné logické chyby aplikace nepozná.
- Role hodnot, stejné texty, přidání položky a vysvětlení řádku umí jen Python. Ostatní jazyky mají
  obecný seznam hodnot a obecné vysvětlení.
- Jazyky se složenými závorkami čte heuristika: vnořené funkce v JavaScriptu, generika a makra mohou
  dát neúplné vazby.
- Editor je `textarea` nad obarveným textem: pro soubory nad několik tisíc řádků je pomalejší.
- Aplikace neukazuje, kde se hodnota projeví na obrazovce upravovaného programu (vyžadovalo by to
  znalost jeho knihovny rozhraní).
