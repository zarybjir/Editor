# CLAUDE.md

Pokyny pro práci v tomto repozitáři.

## Projekt

Mapa kódu: místní aplikace, ve které uživatel bez znalosti programování prochází kód jako mapu
(projekt → složka → soubor → třída → funkce → kód) a kód sám upravuje. Uživatel aplikace je zároveň
vlastník repozitáře; kód mu píše Claude a on v něm dělá drobné úpravy (texty, čísla, podmínky).
Hlavní požadavky: návodnost, viditelné návaznosti mezi částmi, bezpečné ukládání.
Popis pro uživatele: `README.md`.

Server je čistý Python (jen standardní knihovna, Python 3.9+), rozhraní je stránka v čistém
JavaScriptu (moduly ES, bez sestavování a bez balíčků). Zobrazuje se ve vlastním okně (Edge/Chrome
v režimu `--app`), záložně v prohlížeči.

## Příkazy

- Spuštění: `python -m codemap [složka]`; na Windows `run_editor.bat`, jinde `./run_editor.sh`.
  `--port N`, `--browser` (karta ve výchozím prohlížeči), `--no-browser` (jen server, pro testy).
- Testy: `python -m unittest discover -s tests` (běží i přes `pytest`) a `node --test`.
- Kontrola vzhledu: `python -m codemap examples/obchod --no-browser --port 8765`, potom
  `node tests/ui_check.js http://127.0.0.1:8765/ <složka pro snímky> [měřítko]` (Playwright).
  Snímky po každé změně rozhraní prohlédnout, ne jen ověřit, že skript doběhl.
- `MAPA_KODU_HOME` = jiná složka pro historii a nastavení (testy ji vždy přesměrují),
  `MAPA_KODU_BROWSER` = prohlížeč pro vlastní okno.

## Struktura

- `codemap/__main__.py` – start: otevře projekt, spustí server, otevře okno; zavření okna ukončí server.
- `codemap/window.py` – vlastní okno: hledání Edge/Chrome, příkaz `--app` s vlastním profilem.
- `codemap/server.py` – `ThreadingHTTPServer` na `127.0.0.1`, `App` (cesty `/api/...` → metody), statické
  soubory z `codemap/web`. Kontrola hlavičky `Host` a přístupového kódu `X-Mapa-Token`.
- `codemap/project.py` – `Project`: seznam souborů (`git ls-files`, jinak procházení složek), mezipaměť
  rozborů, `graph()` (uzly a vazby pro stránku), oddíly velkých souborů, odkazy na soubory podle
  názvu, hledání, `save()` (kontrola → varování → historie → zápis), `restore()`, poznámky.
- `codemap/pyanalysis.py` – Python přes `ast`: části souboru (`Symbol`), odkazy (`Ref`), `PyResolver`
  (importy, `self.metoda`, typy atributů a parametrů).
- `codemap/braces.py` – jazyky se složenými závorkami (`SPECS`): zamaskování řetězců a komentářů,
  bloky, deklarace podle klíčových slov a hlaviček, `BraceResolver`. HTML = JavaScript uvnitř `<script>`.
- `codemap/checks.py` – kontrola zápisu před uložením (Python `ast`, JSON, XML, párování závorek),
  české texty chyb.
- `codemap/history.py` – uložené verze (před/po) mimo projekt, porovnání řádků.
- `codemap/gittools.py` – stav, rozdíl, vrácení souboru, odeslání, stažení; `explain` překládá chyby gitu.
- `codemap/textio.py` – čtení a zápis textu se zachováním kódování, BOM a konců řádků; atomický zápis.
- `codemap/model.py`, `languages.py`, `settings.py` – datové typy, tabulky přípon, nastavení aplikace.
- `codemap/web/graph.js` – mapa jako data: strom uzlů, `level()` (co je na úrovni vidět), `relations()`.
- `codemap/web/levelview.js` – úroveň projektu jako jeden sloupec: vybraná část, její obsah, rozbalovací seznamy vazeb. Jen DOM.
- `codemap/web/layout.js`, `mapview.js` – okolí otevřeného kódu (kdo ho používá / co používá) jako
  destičky v řadách s rovnými šipkami; zobrazuje se jen vedle editoru.
- `codemap/web/editor.js`, `highlight.js`, `guide.js`, `codepanel.js` – editor (textarea nad obarveným
  textem), obarvení a hodnoty z kódu, vysvětlení řádku a pravidla jazyka, panel s kódem a ukládáním.
- `codemap/web/app.js` – stav stránky, adresa `#/<id>?file=1&line=N`, vazby a okolí vybrané části pro mapu, hledání.
- `codemap/web/panels.js`, `ui.js`, `api.js` – dialogy (projekt, změny, historie, nápověda), prvky, volání serveru.
- `codemap/web/style.css` – vzhled panelů; barvy jen jako proměnné nahoře (výchozí je světlý vzhled, `data-theme="dark"` tmavý).
- `examples/obchod` – ukázkový projekt; používají ho testy i kontrola vzhledu.
- `tests/` – `test_analysis.py`, `test_project.py`, `web.test.mjs`, `ui_check.js`.

## Pravidla a rozhodnutí

- **Žádné závislosti.** Server jen standardní knihovna, stránka bez balíčků a bez sestavování.
  Spouštěč nepoužívá virtuální prostředí. Důvod: uživatel aplikaci spouští dvojklikem a nic neinstaluje.
- **Uložení nesmí rozbít soubor.** `Project.save` vždy: kontrola otisku souboru (změnil se mezitím na
  disku?) → kontrola zápisu → varování na odstraněné názvy → záznam do historie → atomický zápis.
  Chybu v zápisu nejde vynutit ani s `force`; `force` potvrzuje jen varování.
  Kódování, BOM a konce řádků souboru se zachovávají.
- **Bezpečnost serveru.** Jen `127.0.0.1`, hlavička `Host` musí být místní adresa, každé volání `/api/`
  nese kód zapsaný do stránky. Cesty jdou přes `Project.absolute` (nic mimo složku projektu).
  Nová cesta rozhraní musí tato pravidla dodržet.
- **Mapa nesmí lhát.** Vazba, kterou rozbor jen odhaduje podle názvu, má příznak `guess` (čárkovaná,
  štítek „pravděpodobně“). Seznamy vazeb se nezkracují potichu: co se nevejde, je uvedeno počtem.
- **Identifikátory uzlů** jsou součást adresy stránky i souboru poznámek: `/` projekt, `dir:cesta`
  složka, `cesta` soubor, `cesta::§N` oddíl, `cesta::Třída.metoda` část kódu. Neměnit bez převodu poznámek.
- **Historie je mimo projekt** (`~/.mapa-kodu`), poznámky v projektu (`.mapa-kodu.json`).
- **Uživatel je dospělý, který nerozumí kódu.** Vysvětlují se pojmy z kódu (v `KIND[...].plain`, jako
  nápověda po najetí myší a v legendě), ne ovládání aplikace. Žádné očíslované návody, žádné poučování,
  žádné věty typu „klikněte sem“. Jedna věc na obrazovce, jeden sloupec, stručné popisky.
- **Přidávání kódu jde přes server** (`Project.create_file`, `Project.add_part`): název se ověřuje, kostra
  prochází stejnou kontrolou a historií jako uložení. Rozhraní název předem upraví (bez háčků a mezer).
- Vedle editoru se okolí kódu kreslí schematicky (nahoře kdo používá, dole co je používáno).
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

- `run_editor.bat` a vlastní okno přes Edge nebyly vyzkoušeny na skutečných Windows.
- Odeslání a stažení přes git (`git/send`, `git/pull`) je vyzkoušené jen proti místnímu repozitáři bez
  vzdáleného protějšku; přihlášení ke GitHubu řeší git uživatele.
- Jazyky se složenými závorkami čte heuristika: vnořené funkce v JavaScriptu, generika a makra mohou
  dát neúplné vazby.
- Editor je `textarea` nad obarveným textem: pro soubory nad několik tisíc řádků je pomalejší.
- Nové části kódu (nový soubor, nová funkce) zatím aplikace nezakládá průvodcem; jde to jen ručně v editoru.
