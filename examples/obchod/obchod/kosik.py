"""Košík: co si zákazník vybral a kolik to stojí."""
from . import ceny
from .zbozi import Zbozi, najdi_zbozi


class Kosik:
    """Položky nákupu a jejich počty."""

    def __init__(self):
        self.polozky = []

    def pridej(self, nazev: str, pocet: int = 1) -> None:
        """Přidá do košíku zboží daného názvu."""
        if pocet < 1:
            raise ValueError("Počet kusů musí být aspoň 1.")
        self.polozky.append((najdi_zbozi(nazev), pocet))

    def odeber(self, nazev: str) -> None:
        """Odebere z košíku všechny kusy zboží daného názvu."""
        self.polozky = [(zbozi, pocet) for zbozi, pocet in self.polozky if zbozi.nazev != nazev]

    def soucet(self) -> float:
        """Cena všech položek bez daně a bez slevy."""
        return ceny.zaokrouhli(sum(zbozi.cena * pocet for zbozi, pocet in self.polozky))

    def sleva(self) -> float:
        """Sleva v korunách podle hodnoty nákupu."""
        return ceny.sleva_pro(self.soucet())

    def k_uhrade(self) -> float:
        """Konečná cena: součet po slevě a s daní."""
        return ceny.cena_s_dph(self.soucet() - self.sleva())

    def je_prazdny(self) -> bool:
        return not self.polozky


def radky_kosiku(kosik: Kosik) -> list:
    """Položky košíku jako trojice (popis, počet, cena s daní)."""
    radky = []
    for zbozi, pocet in kosik.polozky:
        radky.append((popis_polozky(zbozi), pocet, ceny.cena_s_dph(zbozi.cena * pocet)))
    return radky


def popis_polozky(zbozi: Zbozi) -> str:
    return zbozi.popis()
