"""Zboží na skladě."""
from dataclasses import dataclass


@dataclass
class Zbozi:
    """Jedna položka skladu: název a cena za kus bez daně."""

    nazev: str
    cena: float

    def popis(self) -> str:
        """Krátký text pro účtenku."""
        return self.nazev.capitalize()


# Všechno, co obchod prodává
SKLAD = [
    Zbozi("chléb", 42.0),
    Zbozi("máslo", 59.9),
    Zbozi("káva", 189.0),
    Zbozi("čaj", 75.5),
    Zbozi("kávovar", 1290.0),
]


def najdi_zbozi(nazev: str) -> Zbozi:
    """Najde zboží podle názvu; neznámý název ohlásí chybou."""
    for zbozi in SKLAD:
        if zbozi.nazev == nazev.lower():
            return zbozi
    raise KeyError(f"Zboží „{nazev}“ na skladě není.")


def nazvy_zbozi() -> list:
    """Názvy všeho zboží podle abecedy."""
    return sorted(zbozi.nazev for zbozi in SKLAD)
