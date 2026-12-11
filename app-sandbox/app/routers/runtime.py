"""Runtime för byggda appar (allt under /app/<id>/): app-till-app-proxy, data-
proxy (nyckeln stannar serverside), fil-lagring, identitet (./me), AI-proxy och
den STATISKA serveringen av SPA:n.

KRITISKT: catch-all `serve` (/app/{project_id}/{path:path}) definieras SIST i
denna fil och routern inkluderas SIST i main.py — annars skuggar den de
specifika /app/-routerna (data/files/me/ai) och delning (/app/{id}/shares)."""
from __future__ import annotations

import os
import re
from urllib.parse import quote

import httpx
from fastapi import APIRouter, File, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from .. import adresser
from .. import ursprung
from .. import ai_client as ai
from .. import behorighet
from .. import egress
from .. import formaidata_client as hd
from .. import larm
from .. import obslog
from .. import paminnelser
from .. import pii
from .. import policy_client
from .. import ratelimit
from .. import vendor
from .._common import (
    _app_root,
    _dataklass,
    _DATAKLASS_RE,
    _identitet,
    _norm_email,
    reg,
    safe_name,
    settings,
)

router = APIRouter()


# ---- Säker servering av uppladdade filer (kodgenomgången 2026-11-21, F-SAK-05) ----------
# Filer sparas med den Content-Type klienten angav och serverades tidigare med samma typ,
# utan CSP/nosniff, från plattformens ursprung – en uppladdad `text/html` blev lagrad XSS
# med den drabbades SSO-cookie. Nu: bara bilder (kontrollerade med magic bytes) och PDF
# visas inline; allt annat laddas ned (attachment). Farliga typer skrivs om till
# octet-stream, och svaret får en CSP som stänger av skript även om något slinker igenom.
_SAKRA_FILHEADERS = {
    "Cache-Control": "private, max-age=300",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox",
    "Cross-Origin-Resource-Policy": "same-origin",
}
_MAGI = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/webp": (b"RIFF",),
    "application/pdf": (b"%PDF-",),
}
_FARLIGA_TYPER = ("html", "svg", "xml", "javascript", "ecmascript", "xhtml")


def _bastyp(ct: str | None) -> str:
    return (ct or "").split(";")[0].strip().lower()


def _ar_saker_bild(ct: str | None, content: bytes) -> bool:
    """Får visas inline: bara bildtyper och PDF vars första byte stämmer med typen."""
    typ = _bastyp(ct)
    magi = _MAGI.get(typ)
    if not magi or not content:
        return False
    if typ == "image/webp":
        return content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    return any(content.startswith(m) for m in magi)


def _sakert_filsvar_typ(ct: str | None, content: bytes) -> str:
    typ = _bastyp(ct) or "application/octet-stream"
    if any(f in typ for f in _FARLIGA_TYPER):
        return "application/octet-stream"
    if typ in _MAGI and not _ar_saker_bild(typ, content):
        return "application/octet-stream"   # utger sig för att vara bild/PDF men är det inte
    return typ


# ---- Djupförsvar: åtkomstkoll i handlern (säkerhetsgranskning 2026-08-28, fynd #3) ----
# data/files/ai-rutterna litade tidigare ENBART på Traefik-edge-grinden /access/gate.
# forma-ui:s nginx (location /app/) proxar dock rakt till app-sandbox UTAN den grinden, och
# grinden är dessutom "degraderat öppen" när identitet saknas. Vi lägger därför en explicit
# has_access-koll i varje data-/fil-/AI-handler (samma regel som peer_proxy): ägarlösa appar
# är öppna för alla inloggade (bakåtkompat), ägda kräver ägare/godkänd delning (fail-closed).
async def _caller_email(request: Request) -> str:
    """Vem anropar? ⚠️ Headern X-Auth-Request-Email sätts ALDRIG under /app/ — routern där
    har bara app-access (grinden), som inte skickar vidare några headers. Utan uppslaget
    i SSO-sessionen såg varje data-/fil-/AI-anrop användaren som anonym och fick 403 så
    fort appen hade en ägare (rapporterat 2026-10-14: skolskjutskartan kunde inte spara).
    Samma väg som /me och grinden: headern om den finns, annars SSO-cookien."""
    return await _identitet(request.headers.get("X-Auth-Request-Email"),
                            request.headers.get("Cf-Access-Authenticated-User-Email"),
                            request.headers.get("cookie"))


async def _har_atkomst(project_id: str, email: str | None) -> bool:
    """Ägare, godkänd delning — eller ADMIN (beslut 2026-10-13: admins kommer alltid in,
    även i publicerade appar de inte fått delade till sig). Admin-frågan går till policy
    och ställs bara när den vanliga regeln sagt nej."""
    mail = _norm_email(email)
    if reg.has_access(project_id, mail):
        return True
    return bool(mail) and await policy_client.is_admin(mail)


async def _require_access(project_id: str, email: str | None) -> None:
    if not await _har_atkomst(project_id, email):
        raise HTTPException(status_code=403, detail="Ingen åtkomst till appen.")


# ---- Behörighet per post (2026-11-20) -----------------------------------------
# Samma väg för data-proxyn och peer-proxyn, så att peer-proxyn aldrig blir en väg runt
# reglerna. Regeln och rättigheterna gäller den app vars data som läses (målappen).
async def _rattigheter(project_id: str, mail: str) -> dict:
    r = reg.rattigheter(project_id, mail)
    if not (r["se_alla"] and r["hantera"]) and mail and await policy_client.is_admin(mail):
        # Admins kommer in i alla appar (beslut 2026-10-13) och ser då allt.
        r = {"roller": r["roller"] + ["admin"], "se_alla": True, "hantera": True}
    return r


async def _data_anrop(a: dict, path: str, method: str, params: dict, body,
                      email: str | None) -> tuple[int, object]:
    """Ett dataanrop mot appen `a`:s datalager, med samlingens regel. Returnerar
    (status, payload) som formai-data, eller ett svar som ser ut som "finns inte"."""
    mail = _norm_email(email)
    delar = [d for d in path.split("/") if d]
    samling = delar[0] if delar else ""
    huvuden = {"X-Forma-Skapare": mail} if mail else {}

    if samling == "_collections":
        status, payload = await hd.proxy(method, a["project_id"], path, a["project_key"],
                                         params=params, json_body=body)
        regler = reg.regler(a["project_id"])
        dolda = [s for s, r in regler.items() if r not in behorighet.REGLER or r in behorighet.DOLJER_ANDRAS]
        if status == 200 and dolda and isinstance(payload, dict) and                 not (await _rattigheter(a["project_id"], mail))["se_alla"]:
            payload = {**payload, "collections": [
                c for c in payload.get("collections", []) if c.get("collection") not in dolda]}
        return status, payload

    if samling == "_batch":
        return await _batch(a, method, body, mail)

    # Del C2 (2026-11-20): relationer. `expand` görs HÄR, med ett andra anrop genom samma
    # regelkontroll, så att en skyddad samling aldrig läcker via en annan samlings expand.
    params = dict(params or {})
    expand = params.pop("expand", None)
    status, payload = await _ett_anrop(a, path, delar, samling, method, params, body, mail, huvuden)
    if expand and method.upper() == "GET" and status == 200:
        payload = await _expandera(a, payload, expand, mail)
    return status, payload


_SAMLINGSNAMN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
_FALTNAMN = re.compile(r"^[A-Za-z0-9_]{1,64}$")


async def _expandera(a: dict, payload, expand: str, mail: str) -> object:
    """`?expand=handlaggare_id:personal[,…]` (högst tre): varje post får
    `expanderat.handlaggare_id` = posten i `personal` med det id:t, eller null om den inte
    finns ELLER besökaren inte får se den (samma svar — det man inte får se finns inte)."""
    if isinstance(payload, dict) and isinstance(payload.get("records"), list):
        poster = payload["records"]
    elif isinstance(payload, dict) and "data" in payload:
        poster = [payload]
    else:
        return payload
    for spec in str(expand).split(",")[:3]:
        falt, _, mal = spec.strip().partition(":")
        if not (_FALTNAMN.match(falt) and _SAMLINGSNAMN.match(mal)):
            continue
        varden = {str(p["data"][falt]) for p in poster
                  if isinstance(p.get("data"), dict) and p["data"].get(falt) not in (None, "")}
        ids = sorted(v for v in varden if "," not in v)[:200]
        hittade: dict = {}
        if ids:
            st, svar = await _data_anrop(a, mal, "GET", {"id__in": ",".join(ids), "limit": "1000"},
                                         None, mail)
            if st == 200 and isinstance(svar, dict):
                hittade = {x.get("id"): x for x in svar.get("records") or []}
        for p in poster:
            v = p.get("data", {}).get(falt) if isinstance(p.get("data"), dict) else None
            p.setdefault("expanderat", {})[falt] = hittade.get(str(v)) if v not in (None, "") else None
    return payload


async def _batch(a: dict, method: str, body, mail: str) -> tuple[int, object]:
    """Del C6: `POST ./data/_batch` — upp till 100 ändringar, allt eller inget. Varje
    operation får sin samlings regel här; formai-data får bara de ombyggda operationerna
    (appen kan inte skicka med egna behörighetsfält)."""
    if method.upper() != "POST":
        raise HTTPException(status_code=405, detail="Använd POST för _batch.")
    ops = body.get("operationer") if isinstance(body, dict) else None
    if not isinstance(ops, list) or not 1 <= len(ops) <= 100:
        raise HTTPException(status_code=400, detail="Skicka { operationer: [...] } med 1–100 operationer.")
    pid, r, ny = a["project_id"], None, []
    metoder = {"skapa": "POST", "andra": "PUT", "radera": "DELETE"}
    for i, o in enumerate(ops, 1):
        op = o.get("op") if isinstance(o, dict) else None
        samling = str(o.get("samling") or "") if isinstance(o, dict) else ""
        if op not in metoder or not _SAMLINGSNAMN.match(samling):
            raise HTTPException(status_code=400,
                                detail=f"Operation {i}: op ska vara skapa, andra eller radera, med en samling.")
        kraver = None
        regel = reg.regel_for(pid, samling)
        if regel != behorighet.DELAD:
            r = r or await _rattigheter(pid, mail)
            b = behorighet.beslut(regel, metoder[op], op != "skapa", r["se_alla"], r["hantera"])
            if b.utfall == "nekad":
                raise HTTPException(status_code=403, detail=f"Operation {i}: {b.meddelande}")
            if b.utfall in ("finns_inte", "tom"):
                return 404, {"detail": f"Operation {i}: posten finns inte."}
            if b.utfall == "filtrera":
                kraver = mail
        post: dict = {"op": op, "samling": samling}
        if op != "skapa":
            post["id"] = str(o.get("id") or "")
        if op != "radera":
            post["data"] = o.get("data") if isinstance(o.get("data"), dict) else {}
        if kraver is not None:
            post["kraver_skapad_av"] = kraver
        ny.append(post)
    huvuden = {"X-Forma-Skapare": mail} if mail else {}
    return await hd.proxy("POST", pid, "_batch", a["project_key"],
                          json_body={"operationer": ny}, extra_headers=huvuden)


async def _ett_anrop(a: dict, path: str, delar: list[str], samling: str, method: str,
                     params: dict, body, mail: str, huvuden: dict) -> tuple[int, object]:
    regel = reg.regel_for(a["project_id"], samling) if samling and not samling.startswith("_")         else behorighet.DELAD
    if regel == behorighet.DELAD:
        return await hd.proxy(method, a["project_id"], path, a["project_key"],
                              params=params, json_body=body, extra_headers=huvuden)

    r = await _rattigheter(a["project_id"], mail)
    # `<samling>/_sammanstall` är en fråga över samlingen, inte en enskild post.
    har_post_id = len(delar) > 1 and not delar[1].startswith("_")
    b = behorighet.beslut(regel, method, har_post_id, r["se_alla"], r["hantera"])
    if b.utfall == "nekad":
        raise HTTPException(status_code=403, detail=b.meddelande)
    if b.utfall == "tom":
        if len(delar) > 1 and delar[1] == "_sammanstall":
            return 200, {"grupper": [], "totalt": 0}
        return 200, {"records": []}
    if b.utfall == "finns_inte":
        return 404, {"detail": "Posten finns inte."}
    huvuden["X-Forma-Egen-Vy"] = "1"
    if b.utfall == "filtrera":
        huvuden["X-Forma-Filter-Skapare"] = mail
    return await hd.proxy(method, a["project_id"], path, a["project_key"],
                          params=params, json_body=body, extra_headers=huvuden)


# ---- F-44: App-till-app-anrop (peer-proxy) -----------------------------------

@router.api_route("/app/{project_id}/peer/{target_id}/data/{path:path}",
                  methods=["GET", "POST", "PUT", "DELETE"])
async def peer_proxy(project_id: str, target_id: str, path: str, request: Request) -> JSONResponse:
    """Låter app A anropa app B:s datalager — men ENDAST om den inloggade
    användaren har åtkomst till BÅDA apparna (ägare eller godkänd delning).
    Nycklarna stannar serverside; webbläsaren ser aldrig B:s projektnyckel."""
    email = await _caller_email(request)
    src, tgt = reg.get(project_id), reg.get(target_id)
    if not src or not tgt:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    if not tgt.get("project_key"):
        raise HTTPException(status_code=404, detail="Målappen saknar datalager.")
    if not (await _har_atkomst(project_id, email) and await _har_atkomst(target_id, email)):
        raise HTTPException(
            status_code=403,
            detail="Åtkomst nekad: du måste ha åtkomst till både den anropande "
                   "och den anropade appen (delning kräver admin-godkännande).",
        )
    reg.touch(project_id)
    reg.touch(target_id)
    body = None
    if request.method in ("POST", "PUT"):
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = None
    status, payload = await _data_anrop(tgt, path, request.method, dict(request.query_params),
                                        body, email)
    # F-52: samma förstagångs-robusthet som i data_proxy — en GET mot en ännu
    # icke-seedad nyckel är "tomt", inte ett fel.
    if request.method == "GET" and status == 404:
        return JSONResponse(None, status_code=200)
    if not isinstance(payload, (dict, list)):
        payload = {"data": payload}
    return JSONResponse(payload, status_code=status)


# ---- Data-proxy: nyckeln stannar serverside (deklareras FÖRE statisk catch-all)

@router.api_route("/app/{project_id}/data/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def data_proxy(project_id: str, path: str, request: Request) -> JSONResponse:
    a = reg.get(project_id)
    if not a or not a.get("project_key"):
        raise HTTPException(status_code=404, detail="Appen finns inte / saknar datalager.")
    email = await _caller_email(request)
    await _require_access(project_id, email)  # fynd #3: IDOR-skydd i handlern
    reg.touch(project_id)
    body = None
    if request.method in ("POST", "PUT"):
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 — tomt/icke-JSON body är ok
            body = None
    status, payload = await _data_anrop(a, path, request.method, dict(request.query_params),
                                        body, email)
    # F-52: förstagångs-robusthet. En GET mot en nyckel som ännu inte seedats ger
    # 404 från formai-data. För en app som läser sin data vid start är det inte ett fel
    # utan "tomt/förstagång" — normalisera till 200 + null så appen kan rendera
    # tomt tillstånd i stället för att krascha. (Appen finns/har datalager: det
    # kontrolleras redan ovan, så ett 404 härifrån är alltid nyckel-saknas.)
    if request.method == "GET" and status == 404:
        return JSONResponse(None, status_code=200)
    if not isinstance(payload, (dict, list)):
        payload = {"data": payload}
    return JSONResponse(payload, status_code=status)


# ---- Fas 3: fil-proxy för byggda appar (./files) ----------------------------
# Same-origin lagring för bilder/dokument. Registreras FÖRE serve-catch-allen.
# Isolering + nyckel injiceras serverside precis som data-proxyn; <img src="./files/<id>">
# funkar under CSP img-src 'self' i BÅDA lanes.
async def _app_with_key(project_id: str, email: str | None = None) -> dict:
    a = reg.get(project_id)
    if not a or not a.get("project_key"):
        raise HTTPException(status_code=404, detail="Appen finns inte / saknar datalager.")
    await _require_access(project_id, email)  # fynd #3: IDOR-skydd i handlern
    reg.touch(project_id)
    return a


@router.post("/app/{project_id}/files")
async def files_upload(project_id: str, request: Request) -> JSONResponse:
    a = await _app_with_key(project_id, await _caller_email(request))
    body = await request.body()
    ct = request.headers.get("content-type") or "application/octet-stream"
    fn = request.headers.get("x-filename") or "fil"
    status, payload = await hd.upload_file(a["project_id"], a["project_key"], body, ct, fn)
    if not isinstance(payload, (dict, list)):
        payload = {"data": payload}
    return JSONResponse(payload, status_code=status)


@router.get("/app/{project_id}/files")
async def files_list(project_id: str, request: Request) -> JSONResponse:
    a = await _app_with_key(project_id, await _caller_email(request))
    status, payload = await hd.proxy("GET", a["project_id"], "_files", a["project_key"])
    if not isinstance(payload, (dict, list)):
        payload = {"files": []}
    return JSONResponse(payload, status_code=status)


@router.get("/app/{project_id}/files/{file_id}")
async def files_download(project_id: str, file_id: str, request: Request):
    a = await _app_with_key(project_id, await _caller_email(request))
    status, content, ct = await hd.download_file(a["project_id"], a["project_key"], file_id)
    if status != 200:
        raise HTTPException(status_code=404, detail="Filen finns inte.")
    return Response(content=content, media_type=_sakert_filsvar_typ(ct, content),
                     headers=_SAKRA_FILHEADERS | {
                         "Content-Disposition": "inline" if _ar_saker_bild(ct, content) else "attachment"})


@router.delete("/app/{project_id}/files/{file_id}")
async def files_delete(project_id: str, file_id: str, request: Request) -> JSONResponse:
    a = await _app_with_key(project_id, await _caller_email(request))
    status, payload = await hd.proxy("DELETE", a["project_id"], f"_files/{file_id}", a["project_key"])
    if not isinstance(payload, (dict, list)):
        payload = {"deleted": status == 200}
    return JSONResponse(payload, status_code=status)


# ---- Fas 3: identitet för byggda appar (./me) -------------------------------
# INGEN inloggning — bara läsa den REDAN autentiserade identiteten (Cloudflare Zero Trust;
# e-posten sätts oförfalskbart vid edgen och vidarebefordras som X-Auth-Request-Email).
# Låter en app hälsa ("Hej Anna") och scope:a data per användare (filtrera ./data på email).
def _display_name_from_email(email: str | None) -> str | None:
    """'anna.berg@exempelby.se' -> 'Anna Berg'. None om e-post saknas."""
    if not email:
        return None
    local = email.split("@")[0]
    parts = [p for p in re.split(r"[._-]+", local) if p]
    name = " ".join(p[:1].upper() + p[1:] for p in parts)
    return name or None


@router.get("/app/{project_id}/me")
async def whoami(
    project_id: str,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    cookie: str | None = Header(default=None),
) -> dict:
    """Vem är inloggad? Identiteten hämtas via _identitet: headern om routern har
    sso-middlewaren, annars uppslag mot SSO-sessionen. Under /app/ finns headern ALDRIG
    (routern `apps` har bara app-access) — utan uppslaget svarade den här alltid null,
    och varje app som hälsar på användaren vid namn såg en anonym besökare.
    email/name = null om ingen är inloggad (t.ex. publik app)."""
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    reg.touch(project_id)
    email = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie) or None
    # Behörighet per post, steg 2: appen får veta vilka roller besökaren har, så att den
    # kan visa rätt vy (till exempel handläggarvyn). Det styr BARA gränssnittet — låsen
    # sitter i data-proxyn, och appen kan inte ge sig själv mer genom att ändra här.
    r = await _rattigheter(project_id, email) if email else \
        {"roller": [], "se_alla": False, "hantera": False}
    return {"email": email, "name": _display_name_from_email(email),
            "roller": r["roller"], "se_alla": r["se_alla"], "hantera": r["hantera"]}


# ---- Påminnelser: appen ber plattformen meddela någon, senare ---------------
# En app kör bara när någon har den öppen. Men "meddela ansvarig när det är dags" är
# ett av de vanligaste kraven verksamheterna har, och att svara "det där är ett n8n-
# flöde" lägger plattformens arkitektur i knät på en människa som vill lösa sitt jobb.
# Appen lägger påminnelsen här; plattformen skickar den. Se paminnelser.py.


class PaminnelseReq(BaseModel):
    till: str
    amne: str
    text: str = ""
    nar: str                      # "2026-10-01" eller "2026-10-01T08:00"
    upprepning: str = "en gång"   # en gång | veckovis | månadsvis | kvartalsvis | årligen …


async def _paminnelse_vem(project_id: str, request: Request) -> str:
    """Påminnelser kräver en inloggad medarbetare med åtkomst till appen — också i en
    PUBLIK app (kodgenomgången 2026-11-21, R-1).

    Grinden släpper publika appar utan inloggning, och de här routerna kollade bara att
    appen fanns. Vem som helst på internet kunde då läsa en publik apps påminnelser
    (mottagarnas e-post), stänga av dem och lägga nya som mejlar organisationens adresser från
    plattformens avsändare — och fylla mejltaket för hela plattformen. Samma regel som
    appens data-, fil- och AI-anrop: medarbetare har SSO-cookien och märker ingenting.
    """
    if not reg.get(project_id):
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    mail = _norm_email(await _caller_email(request))
    if not mail:
        raise HTTPException(status_code=401,
                            detail="Logga in med ditt stadskonto för att använda påminnelser.")
    await _require_access(project_id, mail)
    return mail


@router.post("/app/{project_id}/paminnelser")
async def paminnelse_lagg(project_id: str, body: PaminnelseReq, request: Request) -> dict:
    """Lägg en påminnelse som skickas med e-post när tiden är inne."""
    av = await _paminnelse_vem(project_id, request)
    try:
        rad = paminnelser.lagg(project_id, body.till, body.amne, body.text,
                               body.nar, body.upprepning, av)
    except ValueError as e:
        # Texten är skriven för att visas för användaren i appen, inte för en logg.
        raise HTTPException(status_code=422, detail=str(e)) from e
    obslog.log_event("paminnelse", app_id=project_id, user=av,
                     message=f"lagd till {rad['till']} ({rad['upprepning']})")
    return {"paminnelse": rad}


@router.get("/app/{project_id}/paminnelser")
async def paminnelse_lista(project_id: str, request: Request, alla: bool = False) -> dict:
    await _paminnelse_vem(project_id, request)
    return {"paminnelser": paminnelser.lista(project_id, alla)}


@router.delete("/app/{project_id}/paminnelser/{paminnelse_id}")
async def paminnelse_ta_bort(project_id: str, paminnelse_id: str, request: Request) -> dict:
    av = await _paminnelse_vem(project_id, request)
    if not paminnelser.ta_bort(project_id, paminnelse_id):
        raise HTTPException(status_code=404, detail="Påminnelsen finns inte.")
    obslog.log_event("paminnelse", app_id=project_id, user=av,
                     message=f"avstängd {paminnelse_id}")
    return {"ok": True}


# ---- Omvärldsbevakningen som data (./bevakning) -------------------------------
# En app kan rita besökarens EGNA bevakningar: träffar, trender per tema (bevakningsfråga),
# analyser och beslut. Policy äger datan och reglerna (policy/app/bevakning_app.py): bara
# läsning, bara bevakningar besökaren äger eller är medägare i, inga e-postadresser.
# Här kontrolleras bara att besökaren får öppna appen och att sökvägen är en av de kända.

_BEVAKNING_VAG = re.compile(
    r"^(?:[A-Za-z0-9_-]{1,80}/(?:traffar|trender|analyser|beslut)"
    r"|[A-Za-z0-9_-]{1,80}/analyser/[0-9A-Za-z_-]{4,40})?$")
_BEVAKNING_PARAM = ("dagar", "per", "alla")


@router.get("/app/{project_id}/bevakning")
@router.get("/app/{project_id}/bevakning/{path:path}")
async def bevakning_las(project_id: str, request: Request, path: str = "") -> JSONResponse:
    if not reg.get(project_id):
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    email = await _caller_email(request)
    await _require_access(project_id, email)
    if not email:
        raise HTTPException(status_code=401, detail="Bevakningar kräver inloggning — öppna appen inloggad.")
    path = path.strip("/")
    if not _BEVAKNING_VAG.match(path):
        raise HTTPException(status_code=404, detail="Okänd sökväg under ./bevakning.")
    if not ratelimit.check("bevakning", email, 120):
        raise HTTPException(status_code=429, detail="För många anrop — vänta en stund och försök igen.")
    if not settings.policy_url:
        raise HTTPException(status_code=503, detail="Bevakningen är inte konfigurerad på servern.")
    reg.touch(project_id)
    params = {k: v for k, v in request.query_params.items() if k in _BEVAKNING_PARAM}
    url = settings.policy_url.rstrip("/") + "/bevakning/api/app" + (f"/{path}" if path else "")
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.get(url, params=params, headers={"X-Auth-Request-Email": email})
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail="Bevakningen svarar inte just nu.") from e
    try:
        payload = r.json()
    except ValueError:
        payload = {"detail": "Oväntat svar från bevakningen."}
    if r.status_code == 404 and not path:
        # Funktionen avstängd i policy svarar 404 på allt — säg det begripligt.
        payload = {"detail": "Omvärldsbevakningen är inte påslagen."}
    return JSONResponse(payload, status_code=r.status_code)


# ---- F-45: AI-proxy för byggda appar (chat + embeddings + transkribering) ---
# Appen anropar ./ai/chat, ./ai/embed och ./ai/transcribe (relativt /app/<id>/). Vi
# vidarebefordrar till gatewayen med den virtuella nyckeln serverside (chat/embed) resp.
# direkt till lokala whisper (transcribe). Skyddas av åtkomstgrinden (samma /app/-prefix),
# så bara de som har åtkomst till appen kan anropa.

class AiMessage(BaseModel):
    role: str
    content: str


class AiChatReq(BaseModel):
    messages: list[AiMessage]
    model: str | None = None
    temperature: float = 0.2
    max_tokens: int = 1024
    # "none" stänger av den lokala modellens resonemang: 3–7 gånger snabbare och inget
    # avklippt svar. Rätt för extrahera/sammanfatta/klassa. Okända värden ignoreras.
    reasoning_effort: str | None = None


class AiEmbedReq(BaseModel):
    input: str | list[str]


async def _ai_app_or_404(project_id: str, email: str | None = None) -> dict:
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    if not settings.gateway_api_key:
        raise HTTPException(status_code=503, detail="AI är inte konfigurerad på servern.")
    await _require_access(project_id, email)  # fynd #3: AI-anrop under app-kontext kräver åtkomst
    if not ratelimit.check("ai", email, settings.ai_rate_per_min):  # fynd #6: kostnads-/resurs-DoS
        raise HTTPException(status_code=429, detail="För många AI-anrop — vänta en stund och försök igen.")
    reg.touch(project_id)
    return a


@router.post("/app/{project_id}/ai/chat")
async def ai_chat(
    project_id: str,
    body: AiChatReq,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    cookie: str | None = Header(default=None),
) -> JSONResponse:
    """Fråga en språkmodell från en byggd app (svar grundat i medskickad kontext).

    Identiteten (samma headers som /me) skickas vidare som PSEUDONYM till gatewayen så att
    kostnaden kan följas per person och per app. Ingen e-post lämnar boxen — se llm_user.py.
    """
    # Identiteten via SSO-cookien när headern saknas (alltid fallet under /app/).
    x_auth_request_email = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    await _ai_app_or_404(project_id, x_auth_request_email)
    total = sum(len(m.content or "") for m in body.messages)
    if total > settings.ai_max_input_chars:
        raise HTTPException(status_code=413, detail="För mycket text i anropet.")
    allowed = {m.strip() for m in settings.ai_allowed_chat_models.split(",") if m.strip()}
    # Ingen/okänd modell → standardmodellen (GPT-5.5 för öppna appar, pilotbeslut 2026-09-30).
    # Förut blev det den lokala modellen även för öppna appar — varje AI-anrop i en publik
    # app köade då på samma GPU som allt annat lokalt. Grinden nedan byter ned vid behov.
    model = body.model if (body.model in allowed) else settings.ai_standard_model
    # KLASSEN STYR MODELLEN, INTE APPENS KOD. Fram till 2026-09-23 fick en byggd app
    # välja fritt i listan ovan — även en app klassad `personuppgift` eller `känslig`
    # kunde skicka innehållet till en molnmodell (maskat, men ändå ut). Grinden fanns
    # på byggvägen (/classification/guard-model) men inte på körvägen, och det är
    # körvägen som ser de riktiga uppgifterna: uppladdade underlag, inte en prompt.
    # Policy äger regeln; okänd klass eller tyst policy → lokal modell (fail-closed).
    model = await _modell_for_klassen(project_id, model)
    max_tokens = max(1, min(int(body.max_tokens or 1024), settings.ai_max_tokens_cap))
    temperature = max(0.0, min(float(body.temperature), 2.0))
    # Larm: en app som är klassad öppen/intern säger "inga personuppgifter". Skickar den
    # ändå PII mot molnet är det en MOTSÄGELSE mellan vad den påstår och vad den gör —
    # och det är signalen beställaren behöver för att kunna stänga appen. Detektionen är
    # fail-open (ett larm som blockerar trafik när en sidovagn hickar vore ett sämre
    # byte); MASKNINGEN sköts av gateway-guardrailen i ai_client och är oförändrad.
    await _larma_om_pii(project_id, [m.content for m in body.messages])

    status, data = await ai.chat(
        [{"role": m.role, "content": m.content} for m in body.messages],
        model, temperature, max_tokens,
        user_email=_norm_email(x_auth_request_email),  # = _identitet ovan; Cf-Access aldrig
        reasoning_effort=(body.reasoning_effort or "").strip().lower() or None,
    )
    # Ett tomt svar ska inte tyst se ut som ett svar. Appen i webbläsaren renderar
    # `content` rakt av — är den tom visar appen ingenting alls, och byggaren letar
    # fel i SIN kod. Säg i stället rent ut vad som hände (se ai_client.svaret_tomt).
    if status == 200 and ai.svaret_tomt(data):
        obslog.log_event("ai.chat", level="warn", app_id=project_id, model=model,
                         message=f"tomt svar: budgeten ({max_tokens}) gick åt till resonemang")
        return JSONResponse(
            {"error": {"message": "Modellen hann inte svara inom svarsutrymmet. "
                                  "Höj max_tokens i anropet eller korta ner frågan.",
                       "type": "empty_completion"}},
            status_code=502,
        )
    return JSONResponse(data, status_code=status)


async def _modell_for_klassen(project_id: str, onskad: str) -> str:
    """Byt ned modellen när appens dataklass inte tillåter den begärda.

    Klassen läses ur appens project.md (samma källa som PII-larmet). Policy svarar
    vilka modeller klassen tillåter. Går något fel — okänd klass, policy nere — blir
    svaret den lokala modellen: för en app som hanterar personuppgifter är "vet inte"
    samma sak som "får inte lämna huset".
    """
    lokal = settings.ai_chat_model
    try:
        klass = _dataklass(project_id)
        if not klass:
            return lokal
        besked = await policy_client.tillatna_modeller(klass)
        if not besked:
            return lokal
        tillatna, forvald = besked
        if onskad in tillatna:
            return onskad
        obslog.log_event(
            "ai.chat", level="warn", app_id=project_id, model=forvald,
            message=(f"modellen '{onskad}' är inte tillåten för dataklass '{klass}' "
                     f"— bytte till '{forvald}'"),
        )
        return forvald
    except Exception:  # noqa: BLE001 — en grind som kraschar får inte öppna dörren
        return lokal


async def _larma_om_pii(project_id: str, texter: list[str]) -> None:
    """Bokför + logga när en öppen/intern app skickar personuppgifter."""
    try:
        # ⚠️ Dataklassen ligger INTE i registret — den läses ur appens project.md
        # (`_dataklass`). Första versionen läste `reg.get(...)["dataklass"]`, som alltid
        # är None, så larmet kunde ALDRIG utlösas. Hittat av e2e_larm.py innan det
        # spelade roll; enhetstesterna kunde inte se det, för de anropade larm.py direkt.
        dataklass = _dataklass(project_id)
        if not larm.bor_larma(dataklass):
            return          # redan klassad personuppgift/känslig → PII är förväntat
        fynd = await pii.upptack_entiteter(
            "\n".join(t for t in texter if t), settings.presidio_analyzer_url)
        if not fynd:
            return          # None (analysen gick inte) eller {} (inget hittat)
        post = larm.registrera(settings.apps_dir, project_id, dataklass, fynd)
        obslog.log_event(
            "pii.larm", level="warn", app_id=project_id,
            # Bara typer och antal — aldrig värdena. Se larm.py.
            message=(f"app klassad '{dataklass}' skickade personuppgifter: "
                     f"{','.join(sorted(fynd))} (traff {post.get('traffar')} av "
                     f"{larm.TROSKEL} till atgard)"),
        )
        if post.get("bor_arkiveras") and larm.AUTO_ARKIVERA:
            reg.set_status(project_id, "archived")
            obslog.log_event("pii.larm", level="error", app_id=project_id,
                             message="appen ARKIVERADES automatiskt "
                                     "(APP_AUTO_ARCHIVE_ON_PII=true)")
    except Exception as e:  # noqa: BLE001 — larmet får aldrig fälla appens AI-anrop
        obslog.log_event("pii.larm", level="warn", app_id=project_id,
                         message=f"larmet kunde inte kora: {type(e).__name__}: {e}")


@router.post("/app/{project_id}/ai/transcribe")
async def ai_transcribe(
    project_id: str,
    file: UploadFile = File(...),
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    cookie: str | None = Header(default=None),
) -> JSONResponse:
    """Transkribera ljud/video från en byggd app (lokal KB-Whisper, svensk).

    Varför en proxy: appen körs i användarens webbläsare under CSP `connect-src 'self'`
    och kan alltså BARA nå sin egen origin — den kan aldrig anropa `http://whisper:9000`
    direkt (den adressen finns bara inne på formai-net). Tidigare instruerade mötes-mallen
    modellen att göra just det, så inga mötesappar kunde transkribera.

    Svar: `{text, segments:[{start,end,text}], language}`. Ingen talaridentifiering
    (diarization) — det kräver en pyannote-sidovagn som inte är installerad.
    """
    # Identiteten via SSO-cookien när headern saknas (alltid fallet under /app/).
    x_auth_request_email = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    await _ai_app_or_404(project_id, x_auth_request_email)
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Tom fil.")
    if len(content) > settings.ai_max_audio_bytes:
        raise HTTPException(status_code=413, detail="Ljudfilen är för stor.")
    status, data = await ai.transcribe(
        safe_name(file.filename or "ljud.wav"), content, file.content_type or "",
    )
    return JSONResponse(data, status_code=status)


MAX_DOKUMENT_BYTES = 25 * 1024 * 1024


@router.post("/app/{project_id}/ai/dokument")
async def ai_dokument(
    project_id: str,
    file: UploadFile = File(...),
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    cookie: str | None = Header(default=None),
) -> JSONResponse:
    """Text ur en PDF, bild eller Word-fil – med OCR på inskannade sidor (2026-11-27).

    Webbläsaren kan läsa en PDF:s textlager själv (pdfjs), men inte inskannade sidor eller
    brödtext som lagts in som bilder. Det kan policy (pypdfium2 + Tesseract, svenska) – helt
    lokalt på servern, inget sparas. Svar: {text, pages, ocr_pages, skipped_pages, method}.
    Samma åtkomstkontroll och hastighetsgräns som ./ai/chat."""
    x_auth_request_email = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    await _ai_app_or_404(project_id, x_auth_request_email)
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Tom fil.")
    if len(content) > MAX_DOKUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Filen är större än 25 MB.")
    # Bara själva filnamnet; ändelsen styr läsningen i policy. (safe_name är för app-id:n och
    # tog bort ".pdf" – då lästes PDF:en som vanlig text.)
    namn = re.split(r"[\\/]", file.filename or "")[-1][:200] or "dokument.pdf"
    try:
        async with httpx.AsyncClient(timeout=300) as c:
            r = await c.post(settings.policy_url.rstrip("/") + "/intern/las-dokument", content=content,
                             headers={"X-Filename": quote(namn), "Content-Type": "application/octet-stream"})
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="Dokumentläsningen svarar inte just nu.") from None
    try:
        data = r.json()
    except ValueError:
        data = {"detail": "Dokumentläsningen gav ett oväntat svar."}
    return JSONResponse(data, status_code=r.status_code)


@router.post("/app/{project_id}/ai/embed")
async def ai_embed(
    project_id: str,
    body: AiEmbedReq,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    cookie: str | None = Header(default=None),
) -> JSONResponse:
    """Skapa embeddings för RAG (appen indexerar PDF-stycken och hämtar de mest
    relevanta per fråga). Lokal modell (formai-embed) — inget lämnar servern."""
    # Identiteten via SSO-cookien när headern saknas (alltid fallet under /app/).
    x_auth_request_email = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    await _ai_app_or_404(project_id, x_auth_request_email)
    inputs = body.input if isinstance(body.input, list) else [body.input]
    inputs = [str(x) for x in inputs]
    if sum(len(x) for x in inputs) > settings.ai_max_input_chars:
        raise HTTPException(status_code=413, detail="För mycket text i anropet.")
    status, data = await ai.embed(
        inputs, settings.ai_embed_model,
        user_email=_norm_email(x_auth_request_email),  # = _identitet ovan; Cf-Access aldrig
    )
    return JSONResponse(data, status_code=status)


# ---- Statisk servering av den byggda appen ---------------------------------

# Runtime-skydd för byggda appar (S2, GENOMGANG): appen körs i ANVÄNDARENS webbläsare,
# så en illvillig/felaktig genererad app skulle annars kunna `fetch('https://evil…')` och
# exfiltrera data. `connect-src 'self'` tillåter bara same-origin (./data, ./ai funkar) och
# BLOCKERAR alla externa anrop. Övrigt permissivt så vanliga Vite/React-appar inte bryts.
# Speglar designen: byggda appar har inget internet (preflight + rök-test) — CSP håvar in det
# i drift också. `frame-ancestors 'self'` tillåter preview-iframen (same-origin).
APP_CSP = (
    "default-src 'self' data: blob:; "
    "connect-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data:; "
    "frame-ancestors 'self'"
)

# ---- "Vibekodad app"-märkning ------------------------------------------------
# Varje app som serveras här är skriven av en AI utifrån en beskrivning i vanligt
# språk — ingen människa har nödvändigtvis läst raderna. Den som öppnar appen ska
# se det, inte behöva veta det. Märkningen sätts VID SERVERING (inte vid bygget)
# av tre skäl:
#   * den gäller direkt för alla redan byggda appar, utan att någon bygger om,
#   * modellen kan inte "glömma" den eller skriva bort den i nästa iteration,
#   * den kan ändras/tas bort på ett ställe.
# Ren HTML + inline-style: `style-src 'unsafe-inline'` finns i båda lanernas CSP,
# och märket behöver inget JS (som en app hade kunnat racea bort).
VIBE_BADGE = (
    '<div role="note" aria-label="Den här appen är byggd med AI i FormA(I)" '
    'title="Vibekodad: appen är byggd av en AI utifrån en beskrivning i vanligt språk. '
    'Granska innehållet innan du förlitar dig på det." '
    'style="position:fixed;right:10px;bottom:10px;z-index:2147483647;'
    'display:flex;align-items:center;gap:6px;max-width:calc(100vw - 20px);'
    'padding:5px 10px;border-radius:999px;background:#6d1f38;color:#fff;'
    "font:500 11px/1.4 system-ui,-apple-system,'Segoe UI',sans-serif;"
    'letter-spacing:.01em;box-shadow:0 1px 4px rgba(0,0,0,.28);opacity:.92">'
    '<span aria-hidden="true">⚡</span>'
    '<span>Vibekodad app · byggd med AI i FormA(I)</span>'
    "</div>"
)


# "Skicka till Fixa" (2026-11-20): skriptet visar en knapp BARA när något går fel i appen
# (JS-fel, nätfel, serverfel). Från appens egen origin, så CSP:n script-src 'self' räcker.
FIXA_SKRIPT = '<script src="/app/_vendor/fixa-knapp.js" defer></script>'
FIXA_FIL = os.path.join(os.path.dirname(os.path.dirname(__file__)), "statiskt", "fixa-knapp.js")


def _with_badge(html: str) -> str:
    """Lägg märket (och Fixa-skriptet) sist i <body>. Saknas taggen (minimal/trasig HTML)
    läggs det ändå på slutet — en app utan </body> renderas fortfarande av webbläsaren."""
    tillagg = ("" if VIBE_BADGE in html else VIBE_BADGE) + ("" if FIXA_SKRIPT in html else FIXA_SKRIPT)
    if not tillagg:  # redan märkt (t.ex. index.html byggd av en äldre version)
        return html
    i = html.lower().rfind("</body>")
    return html[:i] + tillagg + html[i:] if i != -1 else html + tillagg

# ---- Skapa (öppen lane): egress-allowlist för ÖPPEN-klassade appar -----------------
# PLAN_Skapa_oppen_lane.md. ENDAST låg-risk-direktiv öppnas (frame/img/media/font/style)
# → embeds (Spotify/YouTube/kartor), bilder och typsnitt funkar. HÖG-risk-direktiven
# script-src + connect-src förblir 'self' → ingen extern kod kan köras och ingen data kan
# exfiltreras. Gäller bara appar klassade 'öppen' (klassningsgrinden bouncar persondata till
# säker lane); alla andra appar serveras med APP_CSP (oförändrat). Allowlist + CSP definieras
# i egress.py (samma sanningskälla som förkontrollens embed-grind); byggs PER request så att
# DS-Admins ändringar i allowlisten (override, hot-reload) slår igenom utan omstart.


def _las_till_appen(csp: str, project_id: str) -> str:
    """Begränsa appens nätanrop och formulär till appens EGEN sökväg (kodgenomgången
    2026-11-21, F-SAK-06).

    Apparna serveras från samma ursprung som plattformen (forma.<domän>/app/<id>/). Med
    `connect-src 'self'` kunde en apps JavaScript därför anropa plattformens API:er –
    /admin…, /api/nycklar, /apps…, andra appars /app/<x>/data – som den som öppnade appen,
    med dennas SSO-cookie. CSP tillåter en sökväg i källuttrycket; ett avslutande '/'
    matchar allt under den. Alla appens egna API:er (./data, ./ai, ./files, ./me, ./rum,
    ./paminnelser, ./bevakning, ./peer/…) och utkastet (_utkast/) ligger under prefixet.
    Sedan F-SAK-06 (samma dag) bor appen på en EGEN värd (ursprung.py), så sökvägen gäller
    den värden. `frame-ancestors` släpper in plattformens värdar: förhandsvisningen i
    Skapa och forma ramar in appen, nu över ursprungsgränsen."""
    pid = safe_name(project_id)
    egna = f"{ursprung.bas(pid)}/app/{pid}/"
    ut = csp.replace("connect-src 'self'", f"connect-src {egna}")
    if "form-action" not in ut:
        ut = ut.rstrip("; ") + f"; form-action {egna}"
    ut = ut.replace("frame-ancestors 'self'",
                    f"frame-ancestors 'self' {adresser.FORMA} {adresser.SKAPA}")
    return ut


def _csp_for(project_id: str) -> str:
    """Välj CSP utifrån appens dataklass. ENDAST 'öppen' → öppen lane (egress-allowlist);
    allt annat (intern/personuppgift/känslig/okänt/fel) → säker lane (APP_CSP). Fail-safe:
    minsta tvivel → säker. Läser project.md (samma mapp som dist/). I båda lanes låses
    connect-src och form-action till appens egen sökväg (_las_till_appen)."""
    p = os.path.join(settings.apps_dir, safe_name(project_id), "project.md")
    try:
        with open(p, encoding="utf-8") as fh:
            m = _DATAKLASS_RE.search(fh.read())
    except Exception:  # noqa: BLE001 — saknad/oläsbar project.md → säker lane
        return _las_till_appen(APP_CSP, project_id)
    if m:
        val = m.group(1).strip().lower()
        if "öppen" in val or "oppen" in val:
            # per request → hot-reload av DS-Admin-override
            return _las_till_appen(egress.app_csp_open(), project_id)
    return _las_till_appen(APP_CSP, project_id)


@router.get("/app/_vendor/fixa-knapp.js")
async def fixa_knapp() -> FileResponse:
    """Knappen "Skicka till Fixa" — används av byggda appar, Forma och policys sidor.
    Före den generiska _vendor-routen, så att den inte letas upp bland biblioteken."""
    return FileResponse(FIXA_FIL, media_type="text/javascript; charset=utf-8",
                        headers={"Cache-Control": "public, max-age=300"})


@router.get("/app/_vendor/{rel:path}")
async def vendor_fil(rel: str) -> FileResponse:
    """Delade tredjepartsbibliotek (i dag GeoGebra) på appens EGEN origin.

    Måste stå FÖRE catch-allen nedan, annars läses `_vendor` som ett projekt-id och
    slutar i 404 ("Appen finns inte"). Ingen inloggning: publika appar serveras utan
    SSO, och ett bibliotek bakom inloggning hade gjort just dem trasiga.
    """
    full = vendor.sok_fil(rel)
    if not full:
        raise HTTPException(status_code=404, detail="Filen finns inte i /_vendor.")
    # .wasm saknas i mimetypes på flera basimages → GeoGebras 3D-motor vägrar starta
    # med fel Content-Type. Sätt den själv i stället för att lita på gissningen.
    typ = "application/wasm" if full.lower().endswith(".wasm") else None
    return FileResponse(full, media_type=typ, headers={"Cache-Control": "public, max-age=3600"})


# ---- Utkastläget (2026-10-12) -------------------------------------------------------
# /app/<id>/_utkast/ serverar det senaste BYGGET (förhandsvisningen); /app/<id>/ serverar
# det PUBLICERADE. Utkastets egna anrop (./data, ./ai, ./files …) blir /app/<id>/_utkast/data
# osv. — main.py skriver om dem till de vanliga sökvägarna, så samma data och samma
# behörighet gäller (se UtkastOmskrivning). Utkastet visas BARA för ägaren och admins:
# forward-auth-grinden släpper igenom publika appar utan inloggning, och ett opublicerat
# utkast ska inte kunna läsas av den som gissar adressen.

UTKAST_MARKE = (
    '<div title="Det här är ett utkast. Bara du ser det. Publicera i FormA(I) för att göra '
    'ändringarna synliga för andra." style="position:fixed;top:8px;right:8px;z-index:2147483647;'
    'pointer-events:none;font:600 11px/1.4 system-ui,sans-serif;letter-spacing:.04em;'
    'color:#5c3d00;background:#ffe9b0;border:1px solid #e0b84f;border-radius:999px;'
    'padding:2px 9px;opacity:.92">UTKAST · bara du ser detta</div>'
)


def _med_utkastmarke(html: str) -> str:
    i = html.lower().rfind("</body>")
    return html[:i] + UTKAST_MARKE + html[i:] if i != -1 else html + UTKAST_MARKE


@router.get("/app/{project_id}/_utkast")
async def utkast_index(project_id: str, request: Request,
                       x_auth_request_email: str | None = Header(default=None),
                       cf_access_authenticated_user_email: str | None = Header(default=None),
                       cookie: str | None = Header(default=None)):
    return await serve_utkast(project_id, "", request, x_auth_request_email,
                              cf_access_authenticated_user_email, cookie)


@router.get("/app/{project_id}/_utkast/{path:path}")
async def serve_utkast(project_id: str, path: str, request: Request,
                       x_auth_request_email: str | None = Header(default=None),
                       cf_access_authenticated_user_email: str | None = Header(default=None),
                       cookie: str | None = Header(default=None)):
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    vem = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    agare = _norm_email(a.get("owner_email"))
    if not vem or (vem != agare and not await policy_client.is_admin(vem)):
        return HTMLResponse(
            "<h1>Utkastet visas bara för appens ägare</h1>"
            "<p>Den publicerade versionen finns på appens vanliga adress.</p>",
            status_code=403,
        )
    from .. import utkast
    root = utkast.utkast_dir(settings.apps_dir, safe_name(project_id))
    if not utkast.har_utkast(settings.apps_dir, safe_name(project_id)):
        root = _app_root(project_id)        # äldre app utan utkast: visa det publicerade
    return _servera_fran(project_id, root, path, utkast_lage=True)


@router.get("/app/{project_id}")
async def app_index(project_id: str) -> FileResponse:
    return await serve(project_id, "")


@router.get("/app/{project_id}/{path:path}")
async def serve(project_id: str, path: str):
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    reg.touch(project_id)  # auto-resume + last_seen
    return _servera_fran(project_id, _app_root(project_id), path)


def _inom(root: str, full: str) -> bool:
    """Ligger filen, med alla länkar upplösta, inom appens katalog?"""
    rot_real = os.path.realpath(root)
    try:
        return os.path.commonpath([rot_real, os.path.realpath(full)]) == rot_real
    except ValueError:   # olika enheter (Windows) = utanför
        return False


def _servera_fran(project_id: str, root: str, path: str, utkast_lage: bool = False):
    rel = os.path.normpath(path).lstrip("/") if path else ""
    if rel.startswith(".."):
        raise HTTPException(status_code=400, detail="Ogiltig sökväg.")
    # Serverfunktionernas kod (bygget kopierar server/ hit) körs på servern och serveras
    # aldrig som fil – inte heller via SPA-fallbacken nedan, som annars svarat index.html.
    rel_delar = rel.replace("\\", "/").split("/")
    if rel_delar[0] == "_server":
        raise HTTPException(status_code=404, detail="Finns inte.")
    full = os.path.join(root, rel) if rel else os.path.join(root, "index.html")
    if os.path.isdir(full):
        full = os.path.join(full, "index.html")
    if not os.path.isfile(full):
        idx = os.path.join(root, "index.html")  # SPA-fallback
        if os.path.isfile(idx):
            full = idx
        else:
            return HTMLResponse(
                "<h1>Appen är inte publicerad än</h1>"
                "<p>Ägaren arbetar fortfarande på den. Den syns här när den har publicerats "
                "i FormA(I).</p>",
                status_code=404,
            )
    # Sista spärren mot symboliska länkar (bygget och kopiorna tar redan bort dem): en fil
    # som pekar ut ur appens katalog serveras aldrig.
    if not _inom(root, full):
        raise HTTPException(status_code=404, detail="Finns inte.")
    csp = _csp_for(project_id)
    # Utkastet ska aldrig cachas: det byts vid varje bygge, och en gammal förhandsvisning
    # är precis den förvirring utkastläget finns för att ta bort.
    extra = {"Cache-Control": "no-store"} if utkast_lage else {}
    # HTML serveras via HTMLResponse så "Vibekodad app"-märket kan läggas in. Övriga
    # filer (js/css/bilder) går som förut via FileResponse — ingen extra läsning.
    if full.lower().endswith((".html", ".htm")):
        try:
            with open(full, encoding="utf-8") as fh:
                html = _with_badge(fh.read())
                if utkast_lage:
                    html = _med_utkastmarke(html)
                return HTMLResponse(html, headers={"Content-Security-Policy": csp, **extra})
        except (OSError, UnicodeDecodeError):
            pass  # oläsbar/ovanlig kodning → servera filen rå som förut
    return FileResponse(full, headers={"Content-Security-Policy": csp, **extra})
