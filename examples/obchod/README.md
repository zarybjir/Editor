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

Co zkusit:

1. Otevřít `obchod/nastaveni.py`, hodnotu `SLEVA_PROCENT` a změnit číslo. Mapa ukáže, která funkce ji používá.
2. Vyhledat text `Děkujeme` – hledání ukáže, kde se nápis bere.
3. Ve funkci `sleva_pro` smazat dvojtečku na konci řádku s `if` a zkusit uložit – kontrola změnu neuloží a ukáže řádek.
