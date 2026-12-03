"""/bevakning — självbetjäningen för omvärldsbevakningen (Fas 2).

Sidan bor i den ÖPPNA delen: Traefik routar `/bevakning` bara på skapa.formai.example
(router `policy-skapa`, bakom SSO). Identiteten kommer från SSO-headern; utan den
svarar API:t 401 — ingen profil utan ägare.

Grinden sitter i endpointerna, inte i menyn (funktioner.py): med funktionen avstängd
svarar både sidan och API:t 404.

Anropen som hämtar källor eller frågar en modell är vanliga `def` — FastAPI kör dem i
en trådpool, så en långsam feed stoppar inte resten av policy.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from .. import bevakning, bevakning_analys as analys, bevakning_fraga as fraga_mod, bevakning_tjanst as tj, funktioner, funktionsgrupper, mail
from .. import bevakning_nyhetsbrev as brev_mod, bevakning_rapport as rapport_mod
from .. import bevakning_app as app_mod
from .. import bevakning_behov as behov_mod, bevakning_panel as panel_mod
from .. import bevakning_kalla as kalla_mod, bevakning_inkorg as inkorg_mod
import os
from fastapi import Request
from .._common import _user_email
from ..admins import is_admin
from ..bevakning_sida import BEVAKNING_HTML
from ..welcome import with_nav
from .. import adresser

router = APIRouter()

SIDA = f"{adresser.SKAPA}/bevakning"


def _vem(cf: str | None, sso: str | None) -> str:
    funktioner.krav_pa("bevakning")
    epost = _user_email(cf, sso)
    if not epost:
        raise HTTPException(status_code=401, detail="Ingen inloggad identitet — öppna sidan via skapa.formai.example.")
    funktionsgrupper.krav_tillgang("bevakning", epost)
    return epost.lower()


def _kor(fn, *args, **kw):
    """Samma felöversättning överallt: begripliga besked, aldrig en stacktrace."""
    try:
        return fn(*args, **kw)
    except tj.Nekad as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except KeyError as e:
        raise HTTPException(status_code=404, detail="Bevakningen finns inte.") from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.get("/bevakning", response_class=HTMLResponse)
async def bevakning_sida(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    if not funktioner.ar_pa("bevakning"):
        return HTMLResponse(funktioner.avstangd_html("bevakning"), status_code=404)
    epost = _user_email(cf_access_authenticated_user_email, x_auth_request_email)
    if not funktionsgrupper.har_tillgang("bevakning", epost):
        return HTMLResponse(with_nav(funktionsgrupper.ej_behorig_html("bevakning"), SIDA, epost), status_code=403)
    return HTMLResponse(with_nav(BEVAKNING_HTML, SIDA, epost))


@router.get("/bevakning/api/start")
def start(cf_access_authenticated_user_email: str | None = Header(default=None),
          x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return {"epost": epost, "admin": is_admin(epost), "profiler": tj.mina(epost),
            "katalog": [{"id": k["id"], "namn": k["namn"], "amne": k.get("amne", "")} for k in tj.katalog()],
            "tak": {"profiler": tj.TAK_PROFILER_PER_PERSON, "kallor": tj.TAK_KALLOR,
                    "fragor": tj.TAK_FRAGOR, "mottagare": tj.TAK_MOTTAGARE,
                    "hattar": panel_mod.MAX_HATTAR, "behov": behov_mod.MAX_BEHOV, "egna": tj.TAK_EGNA_KALLOR},
            "panel": {"mallar": panel_mod.HATTMALLAR, "modeller": panel_mod.MODELLER}}


@router.post("/bevakning/api/behov-ur-dokument")
async def behov_ur_dokument(fil: UploadFile = File(...),
                            cf_access_authenticated_user_email: str | None = Header(default=None),
                            x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Föreslå behov ur en verksamhetsplan e.d. Dokumentet läses i minnet och sparas INTE —
    bara de behov ägaren sedan väljer hamnar i profilen."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_tak, epost, "behov")
    data = await fil.read(behov_mod.MAX_FIL_BYTE + 1)
    if len(data) > behov_mod.MAX_FIL_BYTE:
        raise HTTPException(status_code=413, detail="Filen är för stor (högst 20 MB).")
    return await run_in_threadpool(_kor, behov_mod.behov_ur_dokument, data, fil.filename or "dokument")


@router.get("/bevakning/api/profiler/{pid}/projektideer")
def projektideer(pid: str, dagar: int = 180,
                 cf_access_authenticated_user_email: str | None = Header(default=None),
                 x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    return {"id": pid, "namn": p["namn"], "ideer": behov_mod.lista(pid, max(1, min(dagar, 366)))}


class Beskrivning(BaseModel):
    beskrivning: str


@router.post("/bevakning/api/forslag")
def forslag(body: Beskrivning,
            cf_access_authenticated_user_email: str | None = Header(default=None),
            x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_tak, epost, "forslag")
    return _kor(tj.forslag, body.beskrivning)


class Utkast(BaseModel):
    utkast: dict
    id: str | None = None


@router.post("/bevakning/api/provkor")
def provkor(body: Utkast,
            cf_access_authenticated_user_email: str | None = Header(default=None),
            x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    if body.id:
        _kor(tj.krav_lasratt, body.id, epost)
    _kor(tj.krav_tak, epost, "provkor")
    return _kor(tj.provkor, body.utkast, epost, body.id)


@router.post("/bevakning/api/profiler")
def skapa(body: Utkast,
          cf_access_authenticated_user_email: str | None = Header(default=None),
          x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _kor(tj.spara, body.utkast, epost)


@router.put("/bevakning/api/profiler/{pid}")
def andra(pid: str, body: Utkast,
          cf_access_authenticated_user_email: str | None = Header(default=None),
          x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _kor(tj.spara, body.utkast, epost, pid)


@router.delete("/bevakning/api/profiler/{pid}")
def ta_bort(pid: str,
            cf_access_authenticated_user_email: str | None = Header(default=None),
            x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.ta_bort, pid, epost)
    return {"ok": True}


@router.get("/bevakning/api/profiler/{pid}/traffar")
def traffar(pid: str, dagar: int = 14, format: str = "json",
            cf_access_authenticated_user_email: str | None = Header(default=None),
            x_auth_request_email: str | None = Header(default=None)):
    """Träfflistan. format=csv ger en fil; där får dagar vara upp till ett år (sidan ber om
    ett halvår), mot 90 dagar för listan på sidan."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    if format == "csv":
        return Response(content=app_mod.traffar_csv(p, dagar),
                        media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="traffar-{pid}.csv"'})
    return {"id": pid, "namn": p["namn"], "troskel": p["urval"]["troskel"],
            "rader": bevakning.las_traffar(pid, max(1, min(dagar, 90)))}


class Betyg(BaseModel):
    lank: str
    titel: str = ""
    betyg: int


@router.post("/bevakning/api/profiler/{pid}/aterkoppling")
def aterkoppling(pid: str, body: Betyg,
                 cf_access_authenticated_user_email: str | None = Header(default=None),
                 x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_lasratt, pid, epost)
    _kor(bevakning.satt_aterkoppling, pid, body.lank, body.titel, max(-1, min(body.betyg, 1)))
    return {"ok": True}


@router.post("/bevakning/api/profiler/{pid}/provmejl")
def provmejl(pid: str,
             cf_access_authenticated_user_email: str | None = Header(default=None),
             x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_lasratt, pid, epost)
    _kor(tj.krav_tak, epost, "provmejl")
    return _kor(tj.provmejl, pid, epost)


# ---- Fas 3: analyscykler och beslut ---------------------------------------------------


@router.get("/bevakning/api/profiler/{pid}/cykler")
def cykler(pid: str,
           cf_access_authenticated_user_email: str | None = Header(default=None),
           x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    return {"id": pid, "namn": p["namn"], "analys": p.get("analys") or {},
            "cykler": analys.lista_cykler(pid)}


@router.get("/bevakning/api/profiler/{pid}/cykler/{cid}")
def cykel(pid: str, cid: str,
          cf_access_authenticated_user_email: str | None = Header(default=None),
          x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    c = analys.las_cykel(pid, cid)
    if not c:
        raise HTTPException(status_code=404, detail="Analysen finns inte.")
    return {**c, "profilnamn": p["namn"], "mallnamn": analys.MALLTEXT[c["mall"]][0]}


@router.post("/bevakning/api/profiler/{pid}/cykler")
def analysera_nu(pid: str,
                 cf_access_authenticated_user_email: str | None = Header(default=None),
                 x_auth_request_email: str | None = Header(default=None)) -> dict:
    """'Gör analys nu': de senaste 7/30 dagarna. Sparas men mejlas inte — den som bad om
    den har den redan framför sig."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    if not p.get("analys"):
        raise HTTPException(status_code=422, detail="Bevakningen har ingen analys inställd. Välj en analysmall under Ändra.")
    _kor(tj.krav_tak, epost, "analys")
    cid, fran, till = analys.manuell_period(p["analys"]["cykel"], datetime.now())
    c = _kor(analys.analysera, p, cid, fran, till)
    analys.spara_cykel(pid, c)
    return {"id": c["id"], "punkter": len(c["punkter"]), "underlag": len(c["underlag"])}


class Beslut(BaseModel):
    punkt: str
    beslut: str
    motivering: str = ""
    ansvarig: str = ""
    uppfoljning: str = ""
    till_behov: bool = False
    omrade: str = ""


@router.post("/bevakning/api/profiler/{pid}/cykler/{cid}/beslut")
def besluta(pid: str, cid: str, body: Beslut,
            cf_access_authenticated_user_email: str | None = Header(default=None),
            x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_lasratt, pid, epost)
    return _kor(analys.satt_beslut, pid, cid, body.punkt, body.beslut, epost, motivering=body.motivering,
                ansvarig=body.ansvarig, uppfoljning=body.uppfoljning, till_behov=body.till_behov,
                omrade=body.omrade)


class Uppfoljning(BaseModel):
    punkt: str
    kommentar: str = ""


@router.post("/bevakning/api/profiler/{pid}/cykler/{cid}/uppfoljd")
def uppfoljd(pid: str, cid: str, body: Uppfoljning,
             cf_access_authenticated_user_email: str | None = Header(default=None),
             x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_lasratt, pid, epost)
    return _kor(analys.markera_uppfoljd, pid, cid, body.punkt, epost, body.kommentar)


@router.get("/bevakning/api/profiler/{pid}/beslutslogg")
def beslutslogg(pid: str, format: str = "json",
                cf_access_authenticated_user_email: str | None = Header(default=None),
                x_auth_request_email: str | None = Header(default=None)):
    """Alla beslut, nyast först. format=csv ger en fil för diarieföring/arkiv."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    if format == "csv":
        return Response(content=analys.beslutslogg_csv(pid), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="beslutslogg-{pid}.csv"'})
    return {"id": pid, "namn": p["namn"], "beslut": analys.alla_beslut(pid)}


class Fraga(BaseModel):
    fraga: str
    profil: str | None = None


@router.post("/bevakning/api/fraga")
def fraga_bevakningen(body: Fraga,
                      cf_access_authenticated_user_email: str | None = Header(default=None),
                      x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Fråga EN bevakning (profil angiven) eller alla man har tillgång till."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    if body.profil:
        pids = [_kor(tj.krav_lasratt, body.profil, epost)["id"]]
    else:
        pids = [p["id"] for p in tj.mina(epost)]
    _kor(tj.krav_tak, epost, "fraga")
    return _kor(fraga_mod.fraga, pids, body.fraga)


# ---- Teams, paus och förvaltning ---------------------------------------------------------------

class TeamsTest(BaseModel):
    url: str | None = None
    profil: str | None = None


@router.post("/bevakning/api/teams-test")
def teams_test(body: TeamsTest,
               cf_access_authenticated_user_email: str | None = Header(default=None),
               x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_tak, epost, "provmejl")
    return _kor(tj.teams_test, epost, body.url, body.profil)


class Aktiv(BaseModel):
    aktiv: bool


@router.post("/bevakning/api/profiler/{pid}/aktiv")
def pausa(pid: str, body: Aktiv,
          cf_access_authenticated_user_email: str | None = Header(default=None),
          x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _kor(tj.satt_aktiv, pid, body.aktiv, epost)


@router.get("/bevakning/api/forvaltning")
def forvaltning(cf_access_authenticated_user_email: str | None = Header(default=None),
                x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Förvaltningsvyn: alla bevakningar, bara för admin. Sedan 2026-11-18 också alla EGNA
    källor (per domän) och spärrlistan — egna källor är öppna, förvaltningen kan spärra."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(epost):
        raise HTTPException(status_code=403, detail="Förvaltningsvyn är bara för administratörer.")
    per_doman: dict[str, dict] = {}
    for p in bevakning.las_profiler()[0]:
        for v in p.get("kallval") or []:
            if v.get("typ") == "egen":
                dom = (kalla_mod.urlsplit(v["url"]).hostname or "").removeprefix("www.")
                rad = per_doman.setdefault(dom, {"doman": dom, "kallor": [], "bevakningar": []})
                rad["kallor"].append({"namn": v.get("namn"), "url": v["url"], "form": v.get("form")})
                rad["bevakningar"].append(p["namn"])
    egna = sorted(per_doman.values(), key=lambda r: r["doman"])
    return {**tj.forvaltning(), "egna_kallor": egna, "sparrade": kalla_mod.las_sparrade()}


class ProvaKalla(BaseModel):
    url: str
    monster: str = ""


@router.post("/bevakning/api/prova-kalla")
def prova_kalla(body: ProvaKalla,
                cf_access_authenticated_user_email: str | None = Header(default=None),
                x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Vad är adressen — RSS, en sida som pekar ut sitt flöde, eller en nyhetslista? Bara en
    källa som faktiskt svarar med poster kan läggas till. Ingen modell, inget sparas."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_tak, epost, "provkalla")
    try:
        return kalla_mod.undersok(body.url, body.monster)
    except ValueError as e:                # Spärr är en ValueError
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Exception as e:  # noqa: BLE001 — nätfel hos någon annan: säg det begripligt
        raise HTTPException(status_code=502, detail=f"Adressen gick inte att hämta ({type(e).__name__}).") from e


# ---- E-postinkorgen för nyhetsbrev (bevakning_inkorg.py) ---------------------------------

@router.get("/bevakning/api/profiler/{pid}/inkorg")
def inkorg_lista(pid: str, cf_access_authenticated_user_email: str | None = Header(default=None),
                 x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    return {"adress": inkorg_mod.adress(p["inkorg"]) if p.get("inkorg") else "", "brev": inkorg_mod.lista(pid)}


@router.post("/bevakning/api/profiler/{pid}/inkorg")
def inkorg_skapa(pid: str, cf_access_authenticated_user_email: str | None = Header(default=None),
                 x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _kor(tj.satt_inkorg, pid, epost, True)


@router.delete("/bevakning/api/profiler/{pid}/inkorg")
def inkorg_ta_bort(pid: str, cf_access_authenticated_user_email: str | None = Header(default=None),
                   x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _kor(tj.satt_inkorg, pid, epost, False)


@router.post("/bevakning/api/profiler/{pid}/inkorg/prov")
def inkorg_prov(pid: str, cf_access_authenticated_user_email: str | None = Header(default=None),
                x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Skicka ett provbrev till inkorgen — hela vägen via Cloudflare och tillbaka."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    if not p.get("inkorg"):
        raise HTTPException(status_code=422, detail="Bevakningen har ingen e-postadress än.")
    _kor(tj.krav_tak, epost, "provmejl")
    ok, notis = inkorg_mod.provbrev(inkorg_mod.adress(p["inkorg"]),
                                    lambda till, amne, text, html=None: mail.skicka(till, amne, text, kontrollera_doman=False, html=html))
    return {"ok": ok, "besked": "Provbrevet är skickat — det brukar synas här inom en minut." if ok else f"Provbrevet gick inte iväg: {notis}"}


@router.post("/inkorg/bevakning")
async def inkorg_ta_emot(request: Request, x_inkorg_nyckel: str | None = Header(default=None),
                         x_till: str | None = Header(default=None)) -> dict:
    """Cloudflare Email Worker → hit. Ligger på formaapi-värden UTAN SSO; grinden är
    Workerns hemliga nyckel (INKORG_NYCKEL — tom = avstängt). 404 = okänd adress, då
    studsar Workern brevet."""
    if not os.environ.get("INKORG_NYCKEL"):
        raise HTTPException(status_code=503, detail="Inkorgen är avstängd.")
    if not inkorg_mod.nyckel_ok(x_inkorg_nyckel):
        raise HTTPException(status_code=401, detail="Fel nyckel.")
    raw = await request.body()
    try:
        return await run_in_threadpool(inkorg_mod.ta_emot, raw, x_till or "")
    except inkorg_mod.Okand as e:
        raise HTTPException(status_code=404, detail="Adressen finns inte.") from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


class Sparr(BaseModel):
    doman: str
    skal: str = ""


@router.post("/bevakning/api/sparrade-domaner")
def lagg_sparr(body: Sparr, cf_access_authenticated_user_email: str | None = Header(default=None),
               x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(epost):
        raise HTTPException(status_code=403, detail="Bara administratörer kan spärra källor.")
    return {"sparrade": _kor(kalla_mod.sparra, body.doman, epost, body.skal)}


@router.delete("/bevakning/api/sparrade-domaner/{doman}")
def ta_bort_sparr(doman: str, cf_access_authenticated_user_email: str | None = Header(default=None),
                  x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    if not is_admin(epost):
        raise HTTPException(status_code=403, detail="Bara administratörer kan ta bort en spärr.")
    return {"sparrade": _kor(kalla_mod.ta_bort_sparr, doman)}


# ---- Nyhetsbrevsutkast -------------------------------------------------------------------------

class Brevbestallning(BaseModel):
    dagar: int = 14
    malgrupp: str = ""
    ton: str = "saklig"
    antal: int = 5
    med_beslut: bool = True


class Brev(BaseModel):
    brev: dict


@router.post("/bevakning/api/profiler/{pid}/nyhetsbrev")
def nyhetsbrev_utkast(pid: str, body: Brevbestallning,
                      cf_access_authenticated_user_email: str | None = Header(default=None),
                      x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    _kor(tj.krav_tak, epost, "nyhetsbrev")
    return _kor(brev_mod.utkast, p, body.dagar, body.malgrupp, body.ton, body.antal, body.med_beslut)


@router.get("/bevakning/api/profiler/{pid}/nyhetsbrev")
def nyhetsbrev_lista(pid: str,
                     cf_access_authenticated_user_email: str | None = Header(default=None),
                     x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    p = _kor(tj.krav_lasratt, pid, epost)
    return {"id": pid, "namn": p["namn"], "utkast": brev_mod.lista(pid)}


@router.get("/bevakning/api/profiler/{pid}/nyhetsbrev/{bid}")
def nyhetsbrev_las(pid: str, bid: str,
                   cf_access_authenticated_user_email: str | None = Header(default=None),
                   x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_lasratt, pid, epost)
    b = brev_mod.las(pid, bid)
    if not b:
        raise HTTPException(status_code=404, detail="Utkastet finns inte.")
    return b


@router.post("/bevakning/api/profiler/{pid}/nyhetsbrev/{atgard}")
def nyhetsbrev_atgard(pid: str, atgard: str, body: Brev,
                      cf_access_authenticated_user_email: str | None = Header(default=None),
                      x_auth_request_email: str | None = Header(default=None)) -> dict:
    """forhandsgranska → {amne, html, text} · spara → utkastet med id · mejla → till den som frågar.
    Utkastet valideras och escapas på nytt — det kommer från sidan och kan vara redigerat."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_lasratt, pid, epost)
    if atgard == "forhandsgranska":
        return _kor(lambda: brev_mod.rendera(brev_mod.rensa(body.brev)))
    if atgard == "spara":
        return _kor(brev_mod.spara, pid, body.brev, epost)
    if atgard == "mejla":
        _kor(tj.krav_tak, epost, "provmejl")
        r = _kor(lambda: brev_mod.rendera(brev_mod.rensa(body.brev)))
        ok, notis = mail.skicka(epost, f"Utkast: {r['amne']}", r["text"], html=r["html"])
        return {"ok": ok, "besked": f"Utkastet skickat till {epost}." if ok else f"Mejlet gick inte fram: {notis}"}
    raise HTTPException(status_code=404, detail="Okänd åtgärd.")


# ---- Ledningsrapporten (statistik, ingen modell) -------------------------------------------

def _rapport_profiler(epost: str, profil: str | None) -> list[dict]:
    """En bevakning (läsrätt krävs) eller alla man äger/är medägare i. Admin: alla."""
    if profil:
        return [_kor(tj.krav_lasratt, profil, epost)]
    ids = {p["id"] for p in tj.mina(epost)}
    return [p for p in bevakning.las_profiler()[0] if p["id"] in ids]


@router.get("/bevakning/api/rapport")
def ledningsrapport(period: str = "forra_manaden", profil: str | None = None, format: str = "json",
                    cf_access_authenticated_user_email: str | None = Header(default=None),
                    x_auth_request_email: str | None = Header(default=None)):
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    rap = rapport_mod.rapport(_rapport_profiler(epost, profil), period)
    if format == "csv":
        return Response(content=rapport_mod.csv_text(rap), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="ledningsrapport-{rap["period"]["fran"]}.csv"'})
    return {**rap, "perioder": rapport_mod.PERIODER}


class Rapportmejl(BaseModel):
    period: str = "forra_manaden"
    profil: str | None = None


@router.post("/bevakning/api/rapport/mejla")
def mejla_rapport(body: Rapportmejl,
                  cf_access_authenticated_user_email: str | None = Header(default=None),
                  x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Rapporten till den som frågar — och bara till den. Vidare går den med vanlig e-post."""
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_tak, epost, "provmejl")
    brev = rapport_mod.mejl(rapport_mod.rapport(_rapport_profiler(epost, body.profil), body.period))
    ok, notis = mail.skicka(epost, brev["amne"], brev["text"], html=brev["html"])
    return {"ok": ok, "besked": f"Rapporten skickad till {epost}." if ok else f"Mejlet gick inte fram: {notis}"}


# ---- Bevakningen som data för appar (./bevakning) + trender (B8) -----------------------------
# Anropas av app-sandbox (GET /app/<id>/bevakning/...) med besökarens identitet i headern.
# Regler och skäl: bevakning_app.py. Bara läsning; ägare/medägare, inte admin-allt.

def _app_kor(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except app_mod.Nekad as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except KeyError as e:
        raise HTTPException(status_code=404, detail="Bevakningen eller analysen finns inte.") from e
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@router.get("/bevakning/api/app")
def app_lista(cf_access_authenticated_user_email: str | None = Header(default=None),
              x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return {"bevakningar": app_mod.lista(epost)}


@router.get("/bevakning/api/app/{pid}/traffar")
def app_traffar(pid: str, dagar: int = 30, alla: bool = False,
                cf_access_authenticated_user_email: str | None = Header(default=None),
                x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _app_kor(app_mod.traffar, pid, epost, dagar, alla)


@router.get("/bevakning/api/app/{pid}/trender")
def app_trender(pid: str, dagar: int = 180, per: str = "manad",
                cf_access_authenticated_user_email: str | None = Header(default=None),
                x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _app_kor(app_mod.trender, pid, epost, dagar, per)


@router.get("/bevakning/api/app/{pid}/analyser")
def app_analyser(pid: str,
                 cf_access_authenticated_user_email: str | None = Header(default=None),
                 x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _app_kor(app_mod.analyser, pid, epost)


@router.get("/bevakning/api/app/{pid}/analyser/{cid}")
def app_analys(pid: str, cid: str,
               cf_access_authenticated_user_email: str | None = Header(default=None),
               x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _app_kor(app_mod.analys_las, pid, cid, epost)


@router.get("/bevakning/api/app/{pid}/beslut")
def app_beslut(pid: str,
               cf_access_authenticated_user_email: str | None = Header(default=None),
               x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    return _app_kor(app_mod.beslut, pid, epost)


class Rapportfraga(BaseModel):
    amne: str
    dagar: int = 30


@router.post("/bevakning/api/snabbrapport")
def snabbrapport(body: Rapportfraga,
                 cf_access_authenticated_user_email: str | None = Header(default=None),
                 x_auth_request_email: str | None = Header(default=None)) -> dict:
    epost = _vem(cf_access_authenticated_user_email, x_auth_request_email)
    _kor(tj.krav_tak, epost, "snabbrapport")
    return _kor(tj.snabbrapport, body.amne, body.dagar)
