"""HTTP-API för **Lyssna**. Ligger på formai-net och exponeras ALDRIG direkt.

Vägen in är policy-tjänsten (`/moten`), som sitter bakom Entra-SSO och
funktionsflaggan. Lyssna själv har ingen inloggning — den ska inte behöva någon,
för den ska inte gå att nå utifrån.
"""
from __future__ import annotations

import contextlib
import re

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import lagring, ljud, mejl, session
from .config import settings

@contextlib.asynccontextmanager
async def livscykel(app: FastAPI):
    """Skriv av moten som dog med forra processen innan nagon hinner fraga.

    Sessionerna ligger pa disk, korningarna i minnet. En omstart mitt i ett
    mote lamnade annars en fil pa "spelar_in" som granssnittet las som "ett
    mote pagar" — och som inte gick att hamta hem, eftersom ingen korning fanns
    kvar som kunde lasa stoppflaggan.
    """
    session.stada_foraldralosa()
    yield


app = FastAPI(title="Lyssna — FormA(I) mötesbot", docs_url=None, redoc_url=None,
              lifespan=livscykel)

# Bara riktiga Teams-möteslänkar. Utan den här grinden blir tjänsten en generell
# "öppna vilken URL som helst i en webbläsare på servern"-maskin.
TEAMS_LANK = re.compile(r"^https://teams\.(microsoft|live)\.com/", re.I)


class NyttMote(BaseModel):
    lank: str = Field(min_length=10, max_length=4000)
    bestallare: str = Field(min_length=1, max_length=200)
    sprak: str = Field(default="sv", max_length=10)
    # Mottagaradress for transkriptet. Sätts av POLICY ur SSO-identiteten,
    # aldrig av en klient — annars vore tjansten en oppen vidarebefordrare
    # av motesinnehall till valfri adress.
    mottagare: str | None = None


def _publik(sess: dict) -> dict:
    return {
        "id": sess["id"],
        "status": sess["status"],
        "bestallare": sess["bestallare"],
        "visningsnamn": sess["visningsnamn"],
        "skapad": sess["skapad"],
        "andrad": sess["andrad"],
        "fel": sess.get("fel"),
        "chatt_meddelad": sess.get("chatt_meddelad"),
        "antal_segment": len(sess.get("segment", [])),
        "transkript": lagring.transkript(sess),
        # Utfallet av mejlet ska synas for anvandaren, inte bara i en logg —
        # annars vet ingen om transkriptet kom fram.
        # Adressen behovs av policy for att avgora VEM som ager motet (vem som
        # far se transkriptet). Lyssna nas bara fran formai-net; policy skalar bort
        # faltet innan svaret gar till webblasaren.
        "mottagare": sess.get("mottagare"),
        "mejlat": sess.get("mejlat"),
        "mejl_forklaring": sess.get("mejl_forklaring"),
        "slutorsak": sess.get("slutorsak"),
        # Sa att en felsokning efter ett mote kan se om ensam-vakten hade nagon
        # siffra att ga pa, eller om selektorerna missade.
        "deltagare_senast": sess.get("deltagare_senast"),
    }


@app.get("/halsa")
def halsa() -> dict:
    """Kan boten över huvud taget spela in just nu? Sinken är den tysta
    felkällan — utan den spelas tystnad in och allt ser rätt ut."""
    return {
        "ok": True,
        "mejl": mejl.konfigurerad(),
        "mejl_externt_rela": mejl.externt_rela(),
        "sink": ljud.sink_finns(),
        "aktiva": session.antal_aktiva(),
        "max_samtidiga": settings.max_samtidiga,
    }



# Teams vagrar ett visningsnamn som innehaller annat an bokstaver, siffror,
# mellanslag och  - ' . _ @   — och signalerar det BARA genom att lamna
# "Anslut nu" disabled plus en liten tooltip. Botens eget standardnamn foll pa
# just det: tankstreck (–) och parenteser i "Lyssna – FormA(I) transkribering
# (Namn)". Fyra minuter av forsta e2e-forsoket gick at till att leta i fel ande.
TEAMS_EXTRA_TECKEN = set(" -'._@")


def teams_sakert_namn(namn: str, maxlen: int = 64) -> str:
    """Tvattar ett visningsnamn till det Teams faktiskt slapper igenom.
    Tankstreck och langa bindestreck blir '-', ovriga otillatna tecken blir
    mellanslag — namnet ska fortfarande ga att lasa i deltagarlistan."""
    ut = []
    for tecken in namn.replace("–", "-").replace("—", "-"):
        if tecken.isalnum() or tecken in TEAMS_EXTRA_TECKEN:
            ut.append(tecken)
        else:
            ut.append(" ")
    return " ".join("".join(ut).split())[:maxlen].strip()


@app.post("/moten", status_code=202)
# MÅSTE vara async: starta() lägger körningen på event-loopen med
# asyncio.create_task. En sync `def` kör FastAPI i en trådpool, där det
# inte finns någon loop — och då dör varje möte med "no running event
# loop" innan webbläsaren ens startat. Låst av test_starta_lagger_korningen_pa_loopen.
async def nytt_mote(inkommande: NyttMote) -> dict:
    if not TEAMS_LANK.match(inkommande.lank.strip()):
        raise HTTPException(422, "Länken ser inte ut som en Teams-möteslänk.")
    if session.antal_aktiva() >= settings.max_samtidiga:
        raise HTTPException(
            409,
            f"Boten kan bara vara med i {settings.max_samtidiga} möte åt gången — "
            "en webbläsare i ett Teams-möte tar en stor del av serverns kärnor. "
            "Vänta tills det pågående mötet är klart.",
        )
    # Namnet är inte valfritt: boten ska aldrig kunna joina under ett personnamn.
    visningsnamn = teams_sakert_namn(f"{settings.namn_prefix} - {inkommande.bestallare}")
    sess = await session.starta(inkommande.lank.strip(), inkommande.bestallare,
                                inkommande.sprak, visningsnamn,
                                (inkommande.mottagare or "").strip())
    return _publik(sess)


@app.get("/moten")
def lista() -> dict:
    return {"moten": [_publik(s) for s in lagring.alla()[:50]]}


@app.get("/moten/{sid}")
def ett_mote(sid: str) -> dict:
    sess = lagring.hamta(sid)
    if not sess:
        raise HTTPException(404, "Okänt möte.")
    return _publik(sess)


@app.post("/moten/{sid}/stopp")
def stoppa(sid: str) -> dict:
    sess = session.stoppa(sid)
    if not sess:
        raise HTTPException(404, "Okänt möte.")
    return _publik(sess)
