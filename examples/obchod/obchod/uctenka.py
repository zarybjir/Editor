"""Sestavení textu účtenky."""
import os

from . import nastaveni
from .ceny import text_ceny
from .kosik import Kosik, radky_kosiku


def hlavicka() -> list:
    """Horní část účtenky s názvem obchodu."""
    cara = "=" * nastaveni.SIRKA_UCTENKY
    return [cara, nastaveni.NAZEV_OBCHODU.center(nastaveni.SIRKA_UCTENKY), cara]


def radek_uctenky(popis: str, pocet: int, cena: float) -> str:
    """Jeden řádek: popis vlevo, cena vpravo."""
    vlevo = f"{pocet}× {popis}"
    vpravo = text_ceny(cena)
    mezery = max(1, nastaveni.SIRKA_UCTENKY - len(vlevo) - len(vpravo))
    return vlevo + " " * mezery + vpravo


def pozdrav() -> str:
    """Text na konci účtenky ze souboru; když soubor chybí, použije se výchozí."""
    cesta = os.path.join(os.path.dirname(os.path.dirname(__file__)), nastaveni.SOUBOR_POZDRAVU)
    try:
        with open(cesta, encoding="utf-8") as soubor:
            return soubor.read().strip()
    except OSError:
        return "Děkujeme za nákup."


def sestav_uctenku(kosik: Kosik) -> str:
    """Celá účtenka jako text."""
    radky = hlavicka()
    for popis, pocet, cena in radky_kosiku(kosik):
        radky.append(radek_uctenky(popis, pocet, cena))
    radky.append("-" * nastaveni.SIRKA_UCTENKY)
    if kosik.sleva() > 0:
        radky.append(radek_uctenky("Sleva", 1, -kosik.sleva()))
    radky.append(radek_uctenky("K úhradě", 1, kosik.k_uhrade()))
    radky.append("")
    radky.append(pozdrav())
    return "\n".join(radky)
