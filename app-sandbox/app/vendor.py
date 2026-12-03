"""Delade tredjepartsbibliotek som appar får ladda LOKALT (`/app/_vendor/...`).

Varför det här finns
--------------------
`script-src` är `'self'` i BÅDA lanerna, med flit: ett skript som körs i appens origin
ser appens DOM, dess `./data`, dess `./files` och dess identitet. Att lägga en domän på
egress-allowlistan öppnar bara `frame-src` — alltså iframe, inte JS-API:er.

GeoGebra distribuerar hela sin webbapp som ett paket man får hosta själv. Ligger paketet
HÄR blir `deployggb.js` en lokal fil på appens egen origin, och hela deras JS-API
fungerar utan att `script-src` behöver luckras upp. Skyddet är alltså oförändrat — vi
flyttade filen i stället för att öppna gränsen.

Varför under `/app/` och inte `/vendor/`
----------------------------------------
Traefik routar `PathPrefix(/app/)` till app-sandbox; allt annat går till forma-ui, som
ligger bakom SSO. En **publik** app (en lärarsida spridd till organisationens lärare) serveras
utan inloggning — hade biblioteket legat bakom SSO hade den appen blivit trasig för
precis den publik den är till för. Sökvägen måste därför dela routing med apparna.

Innehållet är läsbart för alla och skrivbart för ingen: katalogen monteras read-only och
fylls av `scripts/hamta_geogebra.py`, som körs på SERVERN (app-sandbox har med flit ingen
egress).
"""
from __future__ import annotations

import os

# Reserverat "projekt-id". Ligger som ett appnamn i sökvägen men är ingen app: grinden
# släpper igenom det utan inloggning och registret känner inte till det.
VENDOR_ID = "_vendor"

# Monteras read-only i containern. Egen env-variabel så tester kan peka någon annanstans.
VENDOR_DIR = os.environ.get("VENDOR_DIR", "/vendor")

# Bibliotek vi känner till. Nyckeln är första katalogen under VENDOR_DIR.
# `prov` är en fil som MÅSTE finnas för att biblioteket ska räknas som installerat —
# att katalogen finns bevisar ingenting (en halv uppackning ser likadan ut).
BIBLIOTEK: dict[str, dict[str, str]] = {
    "geogebra": {
        "prov": "deployggb.js",
        "kalla": "https://download.geogebra.org/package/geogebra-math-apps-bundle",
        "licens": "GeoGebra: gratis för icke-kommersiell användning. Se LICENSE i paketet.",
    },
}


def sok_fil(rel: str) -> str | None:
    """Absolut sökväg till en fil under VENDOR_DIR, eller None.

    Returnerar None för allt som inte är en vanlig fil INUTI katalogen — sökvägen
    kontrolleras med realpath, så varken `..` eller en symlänk som pekar ut ur trädet
    kan användas för att läsa något annat på disken.
    """
    if not rel:
        return None
    bas = os.path.realpath(VENDOR_DIR)
    full = os.path.realpath(os.path.join(bas, rel.lstrip("/")))
    if full != bas and not full.startswith(bas + os.sep):
        return None
    return full if os.path.isfile(full) else None


def installerade() -> dict[str, bool]:
    """{bibliotek: finns på disk} — för /health och för att felsöka en tom katalog."""
    return {
        namn: bool(sok_fil(os.path.join(namn, spec["prov"])))
        for namn, spec in BIBLIOTEK.items()
    }
