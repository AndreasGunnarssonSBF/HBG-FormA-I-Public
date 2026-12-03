"""Publika sidor (välkomst/hjälp/bakom kulisserna/bild/transkribering),
lokal transkribering samt samtyckesgrinden (F-25)."""
from __future__ import annotations

import json

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel

# SSE-headers: förhindra proxy-buffring så tokens når webbläsaren löpande.
_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def _sse(events) -> str:
    """Formatera en ström av händelse-dictar som Server-Sent Events."""
    for ev in events:
        yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

from .. import chatt, consent, funktioner, funktionsgrupper, ingest, intranat, moten, sharepoint, transkript
from .._common import _FORBIDDEN_HTML, _require_admin, _require_data_admin, _user_email
from ..behind import BEHIND_HTML
from ..dataadmins import is_data_admin
from ..lyssnagrupp import far_anvanda_moteverktyg
from ..moten import MOTEN_HTML
from ..transkript import TRANSKRIPT_HTML
from ..welcome import (
    BILD_HTML,
    CHATT_HTML,
    HELP_HTML,
    INTRANAT_HTML,
    SHAREPOINT_ADMIN_HTML,
    SHAREPOINT_HTML,
    TRANSKRIBERING_HTML,
    WELCOME_HTML,
    with_nav,
)

router = APIRouter()


def _sida(fid: str, html: str, current: str = "", epost: str | None = None) -> Response:
    """Servera en funktions sida — eller en "avstängd"-sida med 404 om flaggan är av,
    och en förklaring med 403 om funktionen inte är öppnad för den här personen.

    Grinden hör hemma HÄR och inte bara i menyn: en dold länk är ingen åtkomstkontroll,
    och adressen är gissningsbar. Se funktioner.py och funktionsgrupper.py."""
    if not funktioner.ar_pa(fid):
        return HTMLResponse(funktioner.avstangd_html(fid), status_code=404)
    if not funktionsgrupper.har_tillgang(fid, epost):
        return HTMLResponse(with_nav(funktionsgrupper.ej_behorig_html(fid), current, epost), status_code=403)
    return HTMLResponse(with_nav(html, current, epost))


@router.get("/welcome", response_class=HTMLResponse)
async def welcome_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> str:
    """Hjälpsidan: vad man kan göra + samtycke (auto-klassning, endast testdata).

    Har medvetet ingen funktionsgrind: Hjälp ska alltid gå att nå — se funktioner.py."""
    return with_nav(WELCOME_HTML, "/welcome", _user_email(cf_access_authenticated_user_email, x_auth_request_email))


@router.get("/help", response_class=HTMLResponse)
async def help_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> str:
    """Hjälpsida som förklarar hur FormA(I) fungerar, i klarspråk och i detalj."""
    return with_nav(HELP_HTML, "", _user_email(cf_access_authenticated_user_email, x_auth_request_email))


@router.get("/bakom-kulisserna", response_class=HTMLResponse)
async def behind_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Publik sida: så bygger och driftar vi FormA(I) (teknik + klarspråk). Länkad i
    forma-ui:s huvudmeny (Header.tsx); saneras (inga IP/nycklar/serverinterna detaljer)."""
    return _sida("bakom-kulisserna", BEHIND_HTML, "/bakom-kulisserna",
                 _user_email(cf_access_authenticated_user_email, x_auth_request_email))


@router.get("/bild", response_class=HTMLResponse)
async def bild_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Bildskapar-sida: beskriv en bild -> POST /images (innehållssäkerhet + AI-märkning)."""
    return _sida("bild", BILD_HTML, "/bild",
                 _user_email(cf_access_authenticated_user_email, x_auth_request_email))


@router.get("/transkribering", response_class=HTMLResponse)
async def transkribering_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Mötestranskribering: ladda upp ljud/video -> POST /transcribe (lokal KB-Whisper).

    Sedan 2026-11-02 öppnas den per grupp (funktionsgrupper.py). Var öppen för alla
    inloggade 2026-10-06–11-01 och låg bakom mötesgruppen dessförinnan. Ljudet stannar
    på organisationens server (lokal KB-Whisper). Lyssna (/moten) har en egen grupp: boten sitter
    med i mötet och står med beställarens namn i deltagarlistan — en annan sorts handling."""
    funktioner.krav_pa("transkribering")
    return _sida("transkribering", TRANSKRIBERING_HTML, "/transkribering",
                 _user_email(cf_access_authenticated_user_email, x_auth_request_email))


@router.get("/transkript", response_class=HTMLResponse)
async def transkript_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """FormA(I) — Transkript: spelar in mötet i webbläsaren (mikrofon + mötesljud
    via skärmdelning) och transkriberar löpande via POST /transcribe.
    Samma grupp som /transkribering — se den."""
    funktioner.krav_pa("transkript")
    return _sida("transkript", TRANSKRIPT_HTML, "",
                 _user_email(cf_access_authenticated_user_email, x_auth_request_email))


_EJ_I_MOTESGRUPPEN_HTML = """<!DOCTYPE html><html lang="sv"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lyssna &mdash; beh&ouml;righet saknas</title>
<style>body{margin:0;font-family:'Segoe UI',Roboto,Arial,sans-serif;color:var(--ink);padding:48px 28px;max-width:640px}
h1{font-size:22px}p{line-height:1.6}a{color:var(--ink-2)}</style></head><body>
<h1>Du har inte beh&ouml;righet till m&ouml;tesboten Lyssna</h1>
<p>Lyssna &auml;r begr&auml;nsad till en avgr&auml;nsad grupp. Boten sitter med i
m&ouml;tet bland m&auml;nniskor som inte sj&auml;lva klickade i FormA(I), och den
st&aring;r med ditt namn i deltagarlistan.</p>
<p>Beh&ouml;ver du Lyssna? <b>Be en administrat&ouml;r l&auml;gga till dig i
m&ouml;tesgruppen.</b></p>
<p><a href="/welcome">&larr; Tillbaka</a></p></body></html>"""

# Gammalt namn — /moten refererar det. Samma sida, en sanningskälla.
_EJ_I_LYSSNAGRUPPEN_HTML = _EJ_I_MOTESGRUPPEN_HTML


@router.get("/moten", response_class=HTMLResponse)
async def moten_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Lyssna — organisationens egen mötesbot. Sidan är människo-ytan; boten är en egen
    container på formai-net som bara nås härifrån.

    Grinden sitter i BÅDE sidan och endpointen. Sidan för att ingen ska mötas av
    ett formulär som ändå inte fungerar; endpointen för att det är där den håller
    — en dold meny är ingen behörighetskontroll.

    Ordningen spelar roll: funktionsflaggan FÖRST. Är funktionen avstängd ska den
    se avstängd ut för alla (404), inte "avstängd för dig" (403) — annars läcker
    behörighetssvaret information om en funktion som inte ens är i drift."""
    funktioner.krav_pa("moten")
    if not far_anvanda_moteverktyg(_user_email(cf_access_authenticated_user_email,
                                          x_auth_request_email)):
        return HTMLResponse(_EJ_I_LYSSNAGRUPPEN_HTML, status_code=403)
    return _sida("moten", MOTEN_HTML, "/moten",
                 _user_email(cf_access_authenticated_user_email, x_auth_request_email))


class NyttMote(BaseModel):
    lank: str
    sprak: str = "sv"


@router.post("/moten/starta")
async def moten_starta(
    inkommande: NyttMote,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Skicka in boten i ett möte. Beställaren tas från SSO-identiteten och blir
    en del av botens namn i deltagarlistan — ingen skickar in den anonymt."""
    funktioner.krav_pa("moten")
    epost = _user_email(cf_access_authenticated_user_email, x_auth_request_email) or "okänd"
    # Den grind som faktiskt håller. Sidgrinden ovan är bara artighet.
    if not far_anvanda_moteverktyg(epost):
        raise HTTPException(
            status_code=403,
            detail="Du har inte behörighet att skicka in mötesboten. Be en "
                   "administratör lägga till dig i Lyssna-gruppen.")
    bestallare = epost.split("@")[0].replace(".", " ").title()
    try:
        # Transkriptet mejlas till SSO-adressen nar motet ar slut. Sidan far
        # inte valja adress — se moten.starta.
        mejladress = epost if "@" in epost else ""
        return await moten.starta(inkommande.lank, inkommande.sprak, bestallare,
                                  mejladress)
    except moten.LyssnaNere as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


def _ager_motet(sess: dict, epost: str) -> bool:
    """Äger den inloggade det här mötet? Transkriptet är mötesinnehåll och ska
    bara gå till den som skickade in boten (eller en admin). Att vara med i
    Lyssna-gruppen räcker för att STOPPA en bot, men inte för att LÄSA någon
    annans möte."""
    from ..admins import is_admin
    mottagare = (sess.get("mottagare") or "").strip().lower()
    return bool(epost) and (mottagare == epost.strip().lower() or is_admin(epost))


@router.get("/moten/aktivt")
async def moten_aktivt(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Pågår ett möte just nu, och i så fall vems?

    Finns för att `sid` tidigare bara levde i den flik som startade mötet. Laddade
    man om sidan blev "Hämta hem den" död och boten gick inte att kalla hem alls —
    den satt kvar tills tystnadsvakten eller mötestaket löste ut (rapporterat
    2026-09-08). Nu kan sidan hitta tillbaka till ett pågående möte.

    Svaret innehåller ALDRIG transkriptet: en bot som någon annan skickat in ska
    gå att hämta hem, men mötet ska inte gå att läsa.
    """
    funktioner.krav_pa("moten")
    epost = _user_email(cf_access_authenticated_user_email, x_auth_request_email) or ""
    if not far_anvanda_moteverktyg(epost):
        raise HTTPException(status_code=403, detail="Du har inte behörighet till Lyssna.")
    try:
        alla = (await moten.lista()).get("moten", [])
    except moten.LyssnaNere as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    for sess in alla:
        if sess.get("status") in ("startar", "vantar_i_lobby", "spelar_in", "stoppar"):
            return {"aktivt": {"id": sess["id"], "status": sess["status"],
                               "bestallare": sess.get("bestallare"),
                               "ar_mitt": _ager_motet(sess, epost)}}
    return {"aktivt": None}


@router.get("/moten/mina")
async def moten_mina(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Mina tidigare möten — utan transkript, bara tillräckligt för att hitta tillbaka.

    Fanns inte förr, och det var hela problemet: texten låg kvar på servern men gick
    bara att nå via mejlet. Kom mejlet inte fram — eller hamnade det i skräpposten, vilket
    är en högst rimlig sak för ett relä som ännu är ett gmail-konto — var mötet i praktiken
    borta för användaren. Rapporterat 2026-09-18 av beställaren, som hade ett komplett
    transkript på servern utan att kunna se det.

    Transkriptet följer INTE med här; det hämtas per möte via /moten/status/{sid}, som
    har sin egen ägarkontroll. Listan visar bara möten som är mina.
    """
    funktioner.krav_pa("moten")
    epost = _user_email(cf_access_authenticated_user_email, x_auth_request_email) or ""
    if not far_anvanda_moteverktyg(epost):
        raise HTTPException(status_code=403, detail="Du har inte behörighet till Lyssna.")
    try:
        alla = (await moten.lista()).get("moten", [])
    except moten.LyssnaNere as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    # Strikt på mottagaren, INTE _ager_motet: den senare släpper igenom admins, och
    # "Mina tidigare möten" ska vara mina. Att vara administratör är ett mandat att
    # sköta plattformen, inte att bläddra i andras möten. En admin som behöver ett
    # visst möte når det fortfarande via /moten/status/{sid}.
    mig = epost.strip().lower()
    mina = []
    for sess in alla:
        if (sess.get("mottagare") or "").strip().lower() != mig:
            continue
        mina.append({
            "id": sess["id"],
            "skapad": sess.get("skapad"),
            "andrad": sess.get("andrad"),
            "status": sess.get("status"),
            # Antal tecken, inte texten: listan ska säga OM det finns något att hämta,
            # inte innehålla mötet.
            "tecken": len(sess.get("transkript") or ""),
            "slutorsak": sess.get("slutorsak"),
            "mejlat": sess.get("mejlat"),
            "fel": sess.get("fel"),
        })
    return {"moten": mina[:20]}


@router.get("/moten/status/{sid}")
async def moten_status(
    sid: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Grindad: svaret innehåller transkriptet, alltså mötesinnehåll."""
    funktioner.krav_pa("moten")
    epost = _user_email(cf_access_authenticated_user_email, x_auth_request_email) or ""
    if not far_anvanda_moteverktyg(epost):
        raise HTTPException(status_code=403, detail="Du har inte behörighet till Lyssna.")
    try:
        sess = await moten.status(sid)
        # Transkriptet är mötesinnehåll. Gruppmedlemskap räcker för att se ATT
        # ett möte pågår och för att hämta hem boten — inte för att läsa mötet.
        if not _ager_motet(sess, epost):
            sess = dict(sess)
            sess["transkript"] = ""
            sess["ej_mitt_mote"] = True
        sess.pop("mottagare", None)     # adressen ska aldrig ut i webbläsaren
        return sess
    except moten.LyssnaNere as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.post("/moten/{sid}/stopp")
async def moten_stopp(
    sid: str,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Hämta hem boten. Går alltid att göra — även om funktionen stängts av
    under tiden, annars hade en avstängning lämnat boten kvar i ett möte.

    Kräver Lyssna-behörighet (kodgenomgången 2026-11-21, F-SAK-10): tidigare kunde
    vilken inloggad användare som helst stoppa någon annans inspelning. Samma regel
    som moten_status: gruppmedlemskap räcker för att hämta hem boten."""
    epost = _user_email(cf_access_authenticated_user_email, x_auth_request_email) or ""
    if not far_anvanda_moteverktyg(epost):
        raise HTTPException(status_code=403, detail="Du har inte behörighet till Lyssna.")
    try:
        return await moten.stoppa(sid)
    except moten.LyssnaNere as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.get("/intranet", response_class=HTMLResponse)
async def intranet_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Fråga intranätet: människo-yta för intranät-agenten. Samma motor
    som MCP-verktyget sok_intranat. Bakom SSO (forma-hosten) → bara inloggad personal."""
    return _sida("intranat", INTRANAT_HTML, "/intranet",
                 _user_email(cf_access_authenticated_user_email, x_auth_request_email))


class IntranetFraga(BaseModel):
    fraga: str
    k: int = 6


@router.post("/intranet/fraga")
async def intranet_fraga(
    body: IntranetFraga,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Sök i intranätet och svara med käll-URL:er. Grundas ENBART på intranätets sidor;
    embeddings + svar körs lokalt (formai-coder). Tom fråga → vänligt fel utan modellanrop."""
    funktionsgrupper.krav_tillgang("intranat", _user_email(cf_access_authenticated_user_email, x_auth_request_email))
    q = (body.fraga or "").strip()
    if not q:
        return {"ok": False, "reason": "Skriv en fråga först."}
    # Klamra k till ett rimligt intervall (skydd mot orimliga anrop).
    k = max(1, min(int(body.k or 6), 10))
    try:
        return intranat.answer(q, k=k)
    except Exception as e:  # noqa: BLE001 — visa vänligt fel, aldrig stacktrace mot användaren
        return {"ok": False, "reason": f"Kunde inte söka just nu ({type(e).__name__})."}


@router.get("/chatt", response_class=HTMLResponse)
async def chatt_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Enkel chatt — för den som bara vill prata med en AI utan att bygga en app.
    Bakom SSO. Ingen historik sparas på servern (se `chatt.py`)."""
    return _sida("chatt", CHATT_HTML, "/chatt",
                 _user_email(cf_access_authenticated_user_email, x_auth_request_email))


class ChattFraga(BaseModel):
    fraga: str
    historik: list[dict] = []
    oppet_lage: bool = False


@router.post("/chatt/stream")
async def chatt_stream(
    body: ChattFraga,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> StreamingResponse:
    """Strömmande chattsvar. Modellvalet (lokal/moln) görs av `chatt.valj_modell` och
    skickas som första händelse, så att användaren ser vilken AI som svarar.

    Grinden gäller strömmen och inte bara sidan: chattläget i forma-ui:s promptruta
    anropar den här endpointen direkt, utan att gå via /chatt-sidan.

    Identiteten används BARA av omvärldsbevakningens verktyg (öppet läge) — de läser och
    föreslår ändringar i den inloggades egna bevakningar."""
    funktioner.krav_pa("chatt")
    epost = (_user_email(cf_access_authenticated_user_email, x_auth_request_email) or "").lower() or None

    def events():
        try:
            yield from chatt.stream(
                (body.fraga or "").strip(),
                historik=body.historik,
                oppet_lage=bool(body.oppet_lage),
                epost=epost,
            )
        except Exception as e:  # noqa: BLE001
            yield {"type": "error", "reason": f"Kunde inte svara just nu ({type(e).__name__})."}

    return StreamingResponse(_sse(events()), media_type="text/event-stream", headers=_SSE_HEADERS)


class ChattBekraftelse(BaseModel):
    id: str
    bekrafta: bool = True


@router.post("/chatt/bekrafta")
def chatt_bekrafta(
    body: ChattBekraftelse,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Människans knapptryck på ett förslag från chattens bevakningsverktyg. Det ENDA
    sättet en ändring från chatten genomförs — modellen kan inte anropa den här."""
    from .. import bevakning_tjanst, bevakning_verktyg
    funktioner.krav_pa("bevakning")
    epost = (_user_email(cf_access_authenticated_user_email, x_auth_request_email) or "").lower()
    if not epost:
        raise HTTPException(status_code=401, detail="Ingen inloggad identitet.")
    funktionsgrupper.krav_tillgang("bevakning", epost)
    if not body.bekrafta:
        bevakning_verktyg.avbryt(epost, body.id)
        return {"ok": True, "text": "Avbrutet — inget ändrades."}
    try:
        return bevakning_verktyg.bekrafta(epost, body.id)
    except bevakning_tjanst.Nekad as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except (ValueError, KeyError) as e:
        raise HTTPException(status_code=422, detail=str(e) or "Förslaget gick inte att genomföra.") from e


def _stream_events(agent_stream, q: str, k: int, **kwargs):
    """Delad SSE-generator för fråge-strömning: tom fråga → felhändelse, annars
    yield:a agentens händelser; oväntat fel → vänlig felhändelse (aldrig stacktrace)."""
    if not q:
        yield {"type": "error", "reason": "Skriv en fråga först."}
        return
    try:
        yield from agent_stream(q, k=k, **kwargs)
    except Exception as e:  # noqa: BLE001
        yield {"type": "error", "reason": f"Kunde inte söka just nu ({type(e).__name__})."}


@router.post("/intranet/fraga/stream")
async def intranet_fraga_stream(
    body: IntranetFraga,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> StreamingResponse:
    """Strömmande svar (SSE) för intranät-frågan — tokens visas löpande i stället
    för att användaren väntar på hela svaret. Samma motor som /intranet/fraga."""
    funktionsgrupper.krav_tillgang("intranat", _user_email(cf_access_authenticated_user_email, x_auth_request_email))
    q = (body.fraga or "").strip()
    k = max(1, min(int(body.k or 5), 10))
    return StreamingResponse(
        _sse(_stream_events(intranat.stream, q, k)),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


# --- SharePoint-agenten (kurerade stadsdokument) -----------------------------

@router.get("/sharepoint", response_class=HTMLResponse)
async def sharepoint_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Fråga SharePoint: människo-yta för SharePoint-agenten. Samma motor som
    MCP-verktyget sok_sharepoint. Bakom SSO (forma-hosten) → bara inloggad personal."""
    return _sida("sharepoint", SHAREPOINT_HTML, "/sharepoint",
                 _user_email(cf_access_authenticated_user_email, x_auth_request_email))


class SharepointFraga(BaseModel):
    fraga: str
    k: int = 6


@router.post("/sharepoint/fraga")
async def sharepoint_fraga(
    body: SharepointFraga,
    x_auth_request_access_token: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Sök i SharePoint-dokument och svara med källor. Grundas ENBART på dokumenten;
    embeddings + svar körs lokalt (formai-coder). Tom fråga → vänligt fel.

    I direktläsningsläget (väg B) skickas användarens delegerade Graph-token vidare så
    att träffarna trimmas till det just hen får läsa i SharePoint."""
    funktionsgrupper.krav_tillgang("sharepoint", _user_email(cf_access_authenticated_user_email, x_auth_request_email))
    q = (body.fraga or "").strip()
    if not q:
        return {"ok": False, "reason": "Skriv en fråga först."}
    k = max(1, min(int(body.k or 6), 10))
    try:
        return sharepoint.answer(q, k=k, user_token=x_auth_request_access_token or "")
    except Exception as e:  # noqa: BLE001 — visa vänligt fel, aldrig stacktrace mot användaren
        return {"ok": False, "reason": f"Kunde inte söka just nu ({type(e).__name__})."}


@router.post("/sharepoint/fraga/stream")
async def sharepoint_fraga_stream(
    body: SharepointFraga,
    x_auth_request_access_token: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> StreamingResponse:
    """Strömmande svar (SSE) för SharePoint-frågan — tokens löpande. Körs lokalt."""
    funktionsgrupper.krav_tillgang("sharepoint", _user_email(cf_access_authenticated_user_email, x_auth_request_email))
    q = (body.fraga or "").strip()
    k = max(1, min(int(body.k or 5), 10))
    return StreamingResponse(
        _sse(_stream_events(sharepoint.stream, q, k, user_token=x_auth_request_access_token or "")),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


@router.get("/sharepoint/docs")
async def sharepoint_docs() -> dict:
    """Statistik över indexerade SharePoint-dokument (för admin-uppladdningssidan)."""
    try:
        return sharepoint.documents()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"Kunde inte läsa dokumentstatus ({type(e).__name__})."}


@router.get("/kunskap/sharepoint", response_class=HTMLResponse)
async def sharepoint_admin_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """Admin-uppladdning (dra-släpp) av SharePoint-dokument. Endast DS-admin: visar
    en vänlig 403-sida för övriga (samma mönster som andra DS-admin-sidor).

    Medvetet UTAN funktionsgrind: den som stängt av Fråga SharePoint för användarna
    ska fortfarande kunna fylla på och rätta indexet innan funktionen slås på igen."""
    if not is_data_admin(_user_email(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(_FORBIDDEN_HTML, status_code=403)
    return HTMLResponse(with_nav(SHAREPOINT_ADMIN_HTML, "/sharepoint", "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.post("/sharepoint/upload")
async def sharepoint_upload(
    file: UploadFile = File(...),
    url: str = Form(default=""),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Läs ett uppladdat dokument LOKALT (OCR/Word) och indexera det med känslig-klass
    (stannar alltid lokalt). Endast DS-admin. `url` = dokumentets SharePoint-adress."""
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail="Tom fil.")
    try:
        return sharepoint.ingest_doc(data, file.filename or "dokument", url=url)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


class SummarizeReq(BaseModel):
    text: str


@router.post("/transkript/summarize")
async def transkript_summarize(
    body: SummarizeReq,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Mötesanteckningar ur en transkribering — LOKAL modell (aldrig moln).

    Delas med Lyssna: mötessidan och boten anropar samma väg, så medlemskap i Lyssna-gruppen
    räcker också. Annars hade en mötesbotsanvändare utan transkriberingsgrupp fått transkript
    men inga anteckningar."""
    funktioner.krav_pa("transkript")
    user = _user_email(cf_access_authenticated_user_email, x_auth_request_email)
    if not funktionsgrupper.har_tillgang("moten", user):
        funktionsgrupper.krav_tillgang("transkript", user)
    text =(body.text or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="Ingen text att sammanfatta.")
    try:
        summary = await transkript.summarize(text, user)
    except Exception as e:  # noqa: BLE001 — lokal modell nere/överlastad
        raise HTTPException(status_code=502, detail=f"Kunde inte skriva anteckningar: {e}") from e
    if not summary:
        raise HTTPException(status_code=502, detail="Modellen svarade utan innehåll — försök igen.")
    return {"ok": True, "summary": summary, "model": "lokal"}


# Filändelser som INTE är ljud/video: de ska LÄSAS (textextraktion), inte skickas
# till taligenkänningen — Whisper svarar annars med ett obegripligt fel.
_DOC_EXTS = ingest.TEXT_EXTS | ingest.DOC_EXTS | ingest.LEGACY_DOC_EXTS | ingest.IMAGE_EXTS | {"pdf"}


@router.post("/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    language: str = "sv",
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Transkribera ljud/video LOKALT via KB-Whisper (svensk-tränad). Inget ljud
    lämnar servern. Proxar till faster-whisper-server (OpenAI-kompatibelt API).

    Dokument (Word/PDF/text/bild) har ingen TAL att känna igen — de läses i stället
    lokalt (pypdfium2/zip+XML/OCR) och texten returneras i samma format, så att både
    /transkribering och /transkript kan ta emot vilken av filtyperna som helst.

    Endpointen delas av TVÅ funktioner, så den stängs först när båda är avstängda —
    annars hade en avstängd /transkript tagit ned uppladdningen på /transkribering."""
    if not (funktioner.ar_pa("transkribering") or funktioner.ar_pa("transkript")):
        raise HTTPException(status_code=404, detail="Transkribering är avstängd.")
    # Båda lägena ligger i samma grupp, så en prövning räcker — se transkribering_page.
    if not funktionsgrupper.har_tillgang(
            "transkribering", _user_email(cf_access_authenticated_user_email, x_auth_request_email)):
        raise HTTPException(status_code=403, detail="Transkribering är inte öppnad för dig. "
                                                    "Be en administratör lägga till dig i gruppen.")

    ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else ""
    if ext in _DOC_EXTS:
        data = await file.read()
        try:
            result = ingest.extract_text(data, file.filename or "")
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        except RuntimeError as e:
            raise HTTPException(status_code=503, detail=str(e)) from e
        if not result["text"].strip():
            raise HTTPException(status_code=422, detail="Ingen läsbar text hittades i filen.")
        return {"ok": True, "text": result["text"], "segments": None, "method": result["method"]}

    out = await _whisper(await file.read(), file.filename or "audio", file.content_type, language)
    return {"ok": True, "text": out.get("text", ""), "segments": out.get("segments")}


async def _whisper(data: bytes, filnamn: str, content_type: str | None, language: str) -> dict:
    """Ljud till text på organisationens egen server (KB-Whisper). Inget ljud sparas."""
    import os

    import httpx

    whisper_url = os.environ.get("WHISPER_URL", "http://whisper:9000").rstrip("/")
    # CTranslate2-varianten av KB-Whisper large (formatet faster-whisper/speaches kräver).
    # Måste matcha WHISPER__MODEL i compose — annars 404 "Model ... is not supported".
    model = os.environ.get("WHISPER_MODEL", "PierreMesure/kb-whisper-large-ct2")
    files = {"file": (filnamn, data, content_type or "application/octet-stream")}
    form = {"model": model, "response_format": "json"}
    if language:
        form["language"] = language
    try:
        async with httpx.AsyncClient(timeout=600.0) as client:
            r = await client.post(f"{whisper_url}/v1/audio/transcriptions", files=files, data=form)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Kunde inte nå transkriberingstjänsten: {e}") from e
    if r.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"Transkriberingstjänsten svarade {r.status_code}.")
    try:
        return r.json()
    except Exception:  # noqa: BLE001
        return {"text": r.text}


# Två minuter tal i webbläsarens format (webm/opus) är långt under detta.
DIKTERING_MAX_BYTES = 8 * 1024 * 1024


@router.post("/diktera")
async def diktera(
    file: UploadFile = File(...),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Diktering i byggvyns skrivfält (utvecklarpaketet 2026-11-09). Samma lokala modell
    som transkriberingen, men en del av Bygg och därför inte grindad per grupp: texten
    hamnar i rutan, där klassningen läser den som allt annat man skriver. Inget sparas."""
    if not _user_email(cf_access_authenticated_user_email, x_auth_request_email):
        raise HTTPException(status_code=401, detail="Du måste vara inloggad.")
    data = await file.read()
    if len(data) > DIKTERING_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Inspelningen är för lång. Dela upp den i kortare delar.")
    out = await _whisper(data, file.filename or "diktering.webm", file.content_type, "sv")
    return {"ok": True, "text": (out.get("text") or "").strip()}


@router.post("/consent")
async def post_consent(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Spara användarens godkännande (identitet från Cloudflare Access). Loggas för spårbarhet."""
    rec = consent.record(_user_email(cf_access_authenticated_user_email, x_auth_request_email) or "okänd")
    return {"ok": True, **rec}


@router.get("/consent/status")
async def consent_status(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    user = _user_email(cf_access_authenticated_user_email, x_auth_request_email)
    return {"user": user, "consented": consent.has_consented(user), "version": consent.CONSENT_VERSION}


@router.get("/consents")
async def list_consents(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Lista alla godkännanden (för plattformsteamet/dataskydd). Endast admins: det är en lista över
    namngivna medarbetare, och den stod öppen för alla inloggade fram till 2026-11-02."""
    _require_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"version": consent.CONSENT_VERSION, "consents": consent.list_consents()}
