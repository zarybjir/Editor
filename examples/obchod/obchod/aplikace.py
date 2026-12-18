"""Průběh nákupu od začátku do konce."""
from . import nastaveni
from .ceny import cena_dopravy, text_ceny
from .kosik import Kosik
from .uctenka import sestav_uctenku
from .zbozi import nazvy_zbozi

# Nákup, který program předvede po spuštění
UKAZKOVY_NAKUP = [("chléb", 2), ("káva", 1), ("kávovar", 1)]


def nakup(polozky: list) -> Kosik:
    """Naplní košík podle seznamu (název, počet)."""
    kosik = Kosik()
    for nazev, pocet in polozky:
        kosik.pridej(nazev, pocet)
    return kosik


def main() -> None:
    """Vypíše nabídku, provede ukázkový nákup a vytiskne účtenku."""
    print("V nabídce:", ", ".join(nazvy_zbozi()))
    kosik = nakup(UKAZKOVY_NAKUP)
    print(sestav_uctenku(kosik))
    print("Doprava poštou:", text_ceny(cena_dopravy("poštou")))
    print("Platba:", ", ".join(nastaveni.ZPUSOBY_PLATBY))
