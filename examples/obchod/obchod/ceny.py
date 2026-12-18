"""Výpočty cen: daň, sleva a zaokrouhlení."""
from . import nastaveni


def zaokrouhli(castka: float) -> float:
    """Zaokrouhlí částku na dvě desetinná místa."""
    return round(castka + 0.0000001, 2)


def cena_s_dph(cena: float) -> float:
    """K ceně bez daně přičte daň podle nastavení."""
    return zaokrouhli(cena * (1 + nastaveni.DPH_PROCENT / 100))


def sleva_pro(soucet: float) -> float:
    """Sleva v korunách pro nákup v dané hodnotě (bez daně)."""
    if soucet >= nastaveni.SLEVA_OD:
        return zaokrouhli(soucet * nastaveni.SLEVA_PROCENT / 100)
    return 0.0


def cena_dopravy(zpusob: str) -> float:
    """Cena dopravy s daní pro daný způsob doručení."""
    return cena_s_dph(nastaveni.DOPRAVA[zpusob])


def text_ceny(castka: float) -> str:
    """Částka jako text s měnou, například „42,00 Kč“."""
    return f"{castka:.2f}".replace(".", ",") + " " + nastaveni.MENA
