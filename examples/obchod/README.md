# Ukázkový projekt „obchod“

Malý program na vyzkoušení aplikace Mapa kódu: spočítá nákup a vypíše účtenku.
Úpravy tady nic nerozbijí – projekt slouží jen ke zkoušení.

- `spustit.py` – spuštění programu: `python spustit.py`
- `obchod/nastaveni.py` – hodnoty, které se dají měnit: měna, daň, sleva, texty na účtence
- `obchod/zbozi.py` – seznam zboží na skladě a jeho hledání
- `obchod/kosik.py` – košík: přidávání zboží a součet
- `obchod/ceny.py` – výpočty cen: daň, sleva, zaokrouhlení
- `obchod/uctenka.py` – sestavení textu účtenky
- `obchod/aplikace.py` – průběh nákupu od začátku do konce
- `data/pozdrav.txt` – text vypsaný na konci účtenky
- `tests/test_ceny.py` – testy výpočtů: `python -m unittest discover -s tests`

Co zkusit:

- Vyhledat `Obchod U Mapy` a text změnit v poli záložky Hodnoty. Po uložení aplikace řekne, co se změnilo
  a že se program načte.
- V `obchod/nastaveni.py` změnit `SLEVA_PROCENT` a spustit testy: test, který hlídal původní slevu, ohlásí
  jiný výsledek.
- V hodnotě `DOPRAVA` přejmenovat klíč `poštou`: aplikace ukáže, že stejný text hledá `obchod/aplikace.py`,
  a nabídne změnit obě místa najednou.
- V hodnotě `ZPUSOBY_PLATBY` přidat položku tlačítkem Přidat položku.
- Ve funkci `sleva_pro` smazat dvojtečku na konci řádku s `if` a zkusit uložit: soubor se neuloží
  a aplikace ukáže řádek s chybou.
