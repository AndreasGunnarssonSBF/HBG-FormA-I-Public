"""Kommunprofilen för gränssnittet: namn, logotyp och palett (paketeringen fas 1b, 2026-12-03).

Samma image ska fungera för alla kommuner, så gränssnittet läser profilen när det körs,
inte när det byggs. Källorna:

  * namn, ort och mejldomän: `FORMAI_ORG_*` i `.env`, via `adresser.py` (samma som backend)
  * logotyp: `config/profil/logotyp.svg` eller `logotyp.png` (valfri; saknas = ingen ruta)
  * palett: `config/profil/palett.json` (valfri; saknas = standardpaletten i index.css/tokens.py)

palett.json har två delar, ljust och mörkt läge, med samma rollnamn som CSS-variablerna:

    {"ljus": {"accent": "#1B365D", "band": "#1B365D"}, "mork": {"accent": "#C3D7EE"}}

Bara namn som `accent`/`ink-2` och värden som `#1B365D` godtas. Allt annat hoppas över, så
att filen aldrig kan bära in annan CSS. Kontrasten är kommunens ansvar (DOS-lagen, WCAG AA).
"""
from __future__ import annotations

import json
import logging
import os
import re

from . import adresser
from .config import settings

log = logging.getLogger("policy.profil")

_NAMN = re.compile(r"^[a-z][a-z0-9-]{0,30}$")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
LOGOTYPER = (("logotyp.svg", "image/svg+xml"), ("logotyp.png", "image/png"))


def katalog() -> str:
    return os.path.join(settings.config_dir, "profil")


def logotyp() -> tuple[str, str] | None:
    """(sökväg, mediatyp) för profilens logotyp, eller None."""
    for namn, typ in LOGOTYPER:
        p = os.path.join(katalog(), namn)
        if os.path.isfile(p):
            return p, typ
    return None


def palett() -> dict[str, dict[str, str]]:
    """Profilens palett, rensad: {"ljus": {roll: "#RRGGBB"}, "mork": {...}}."""
    p = os.path.join(katalog(), "palett.json")
    if not os.path.isfile(p):
        return {"ljus": {}, "mork": {}}
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        log.warning("palett.json kunde inte läsas: %s", e)
        return {"ljus": {}, "mork": {}}
    ut: dict[str, dict[str, str]] = {}
    for lage in ("ljus", "mork"):
        del_ = data.get(lage) if isinstance(data, dict) else None
        ut[lage] = {}
        for k, v in (del_ or {}).items() if isinstance(del_, dict) else ():
            if isinstance(k, str) and isinstance(v, str) and _NAMN.match(k) and _HEX.match(v):
                ut[lage][k] = v.upper()
            else:
                log.warning("palett.json: hoppar över %r", k)
    return ut


def _rgb(hexv: str) -> str:
    return " ".join(str(int(hexv[i:i + 2], 16)) for i in (1, 3, 5))


def palett_css_gui() -> str:
    """För forma-ui, där variablerna är RGB-tripletter (`--accent: 27 54 93;`)."""
    p = palett()
    delar = []
    for selektor, lage in ((":root", "ljus"), ("html.dark", "mork")):
        if p[lage]:
            rader = "".join(f"--{k}: {_rgb(v)};" for k, v in sorted(p[lage].items()))
            delar.append(f"{selektor}{{{rader}}}")
    return "\n".join(delar) + ("\n" if delar else "")


def palett_css_sidor() -> str:
    """För policys serverrenderade sidor, där variablerna är hex (`--accent:#1B365D`)."""
    ljus = palett()["ljus"]
    if not ljus:
        return ""
    return ":root{" + "".join(f"--{k}:{v};" for k, v in sorted(ljus.items())) + "}"


def som_json() -> dict:
    logo = logotyp()
    return {
        "namn": adresser.ORG_NAMN,
        "genitiv": adresser.ORG_GENITIV,
        "ort": adresser.ORG_ORT,
        "mejldoman": adresser.MEJLDOMAN,
        "oppen_modell": adresser.OPPEN_MODELL,   # gränssnittets förval i öppna spåret
        "logotyp": "/profil/" + os.path.basename(logo[0]) if logo else None,
    }
