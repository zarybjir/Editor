"""Hodnoty, které určují chování obchodu. Měnit se dají bez zásahu do ostatního kódu."""

# Měna vypisovaná za každou cenou
MENA = "Kč"

# Daň z přidané hodnoty v procentech
DPH_PROCENT = 21

# Od jaké ceny nákupu (bez daně) se počítá sleva
SLEVA_OD = 1000

# Výše slevy v procentech
SLEVA_PROCENT = 5

# Název obchodu v hlavičce účtenky
NAZEV_OBCHODU = "Obchod U Mapy"

# Soubor s textem na konci účtenky
SOUBOR_POZDRAVU = "data/pozdrav.txt"

# Šířka účtenky ve znacích
SIRKA_UCTENKY = 40

# Způsoby platby vypsané pod účtenkou
ZPUSOBY_PLATBY = ["hotově", "kartou"]

# Cena dopravy v korunách podle způsobu doručení
DOPRAVA = {
    "osobně": 0,
    "poštou": 89,
    "kurýrem": 129,
}
