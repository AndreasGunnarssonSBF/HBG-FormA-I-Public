"""F-43: delning med admin-godkännande + Traefik forward-auth-grind (/access/gate)."""
from __future__ import annotations

import asyncio
import os
from urllib.parse import quote

from fastapi import APIRouter, Body, Header, HTTPException, Response
from fastapi.responses import RedirectResponse

from .. import adresser, codereview, policy_client, ursprung, vendor
from .._common import (
    _app_root,
    _check_admin,
    _dataklass,
    _identitet,
    _norm_email,
    _require_admin_user,
    _src_dir,
    reg,
    safe_name,
    settings,
)

router = APIRouter()


@router.post("/app/{project_id}/share")
async def request_share(
    project_id: str,
    email: str = Body(embed=True),
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_admin_key: str | None = Header(default=None),
    cookie: str | None = Header(default=None),   # /app/-routern saknar sso-middlewaren
) -> dict:
    """Begär delning av en app till en e-postadress. Endast appens ägare (via
    SSO-headern) eller admin får begära. Delningen blir aktiv FÖRST när en
    admin godkänt den."""
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    # Identitet läses ur BÅDA headrarna: X-Auth-Request-Email sätts av forma-ui:s nginx
    # (skapa.formai.example), men på forma.formai.example routar Traefik /app/-rutter DIREKT till
    # app-sandbox och skickar bara den råa Cf-Access-Authenticated-User-Email. Speglar /me.
    requester = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    is_admin = bool(settings.master_key) and x_admin_key == settings.master_key
    owner = _norm_email(a.get("owner_email"))
    if not is_admin and (not owner or requester != owner):
        raise HTTPException(status_code=403, detail="Endast appens ägare eller admin kan begära delning.")
    try:
        share = reg.request_share(project_id, email, requester or "admin")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {"share": share, "info": "Väntar på admin-godkännande."}


@router.post("/app/{project_id}/overlat")
async def overlat_app(
    project_id: str,
    email: str = Body(embed=True),
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_admin_key: str | None = Header(default=None),
    cookie: str | None = Header(default=None),   # /app/-routern saknar sso-middlewaren
) -> dict:
    """Överlåt appen till en annan person — ansvaret OCH behörigheten.

    Fanns inte förrän 2026-09-23. En app kunde få ny systemägare i AI-registret, men
    `owner_email` (som styr redigera/dela/publicera/radera) satt kvar hos byggaren för
    alltid. Mottagaren kunde bara öppna appen och förstod inte varför.

    Till skillnad från delning kräver detta INGET admin-godkännande: man ger bort sitt
    eget, man tar inte något. Den gamla ägaren behåller åtkomst via en delning."""
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    requester = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    is_admin = bool(settings.master_key) and x_admin_key == settings.master_key
    owner = _norm_email(a.get("owner_email"))
    if not is_admin and (not owner or requester != owner):
        raise HTTPException(status_code=403,
                            detail="Endast appens ägare eller admin kan överlåta appen.")
    try:
        app = reg.overlat(project_id, email, owner)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if not app:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    ny = _norm_email(app.get("owner_email"))
    return {
        "app": app,
        "info": (f"Appen ägs nu av {ny}. Du har kvar åtkomst via en delning — "
                 "den nya ägaren kan ta bort den."),
    }


@router.get("/app/{project_id}/shares")
async def list_app_shares(
    project_id: str,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_admin_key: str | None = Header(default=None),
    cookie: str | None = Header(default=None),   # /app/-routern saknar sso-middlewaren
) -> dict:
    """Lista en apps delningar (ägare eller admin)."""
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    is_admin = bool(settings.master_key) and x_admin_key == settings.master_key
    requester = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    if not is_admin and requester != _norm_email(a.get("owner_email")):
        raise HTTPException(status_code=403, detail="Endast appens ägare eller admin.")
    return {"shares": reg.list_shares(project_id)}


@router.get("/app/{project_id}/share/forslag")
async def share_forslag(
    project_id: str,
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_admin_key: str | None = Header(default=None),
    cookie: str | None = Header(default=None),
) -> dict:
    """Personer ägaren tidigare fått delningar godkända för (även på raderade appar).

    Varför (2026-10-16): den som bygger om sin app som en ny tappade alla delningar utan
    att få veta det. Förslaget ger ingen åtkomst — ett klick skapar en vanlig begäran som
    en admin fortfarande måste godkänna."""
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    is_admin = bool(settings.master_key) and x_admin_key == settings.master_key
    requester = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    owner = _norm_email(a.get("owner_email"))
    if not is_admin and (not owner or requester != owner):
        raise HTTPException(status_code=403, detail="Endast appens ägare eller admin.")
    return {"forslag": reg.tidigare_mottagare(owner, project_id)}


@router.get("/shares")
async def list_shares(status: str | None = "pending",
                      x_admin_key: str | None = Header(default=None),
                      x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Admin: lista delningsbegäranden (default: väntande). Fynd #2: kräver admin-roll —
    listan avslöjar annars alla väntande delningar (e-post + app-id) för vem som helst."""
    await _require_admin_user(x_admin_key, x_auth_request_email)
    rader = reg.list_shares(status=status or None)
    # "Tidigare godkänd för samma ägare" (2026-10-16): en admin har redan sagt ja till att
    # just den här personen får se den här ägarens appar. Inget automatiskt godkännande —
    # den nya appen kan innehålla helt annan data — men kön ska visa att det är en
    # återdelning, så att beslutet går fort.
    tidigare: dict[tuple[str, str], bool] = {}
    for r in rader:
        app = reg.get(r["project_id"]) or {}
        r["app_title"] = app.get("title")
        if r.get("status") != "pending":
            continue
        agare = _norm_email(app.get("owner_email"))
        nyckel = (agare, r["project_id"])
        if nyckel not in tidigare:
            tidigare[nyckel] = {f["email"] for f in reg.tidigare_mottagare(
                agare, r["project_id"], hoppa_over_befintliga=False)}
        r["tidigare_godkand"] = r["email"] in tidigare[nyckel]
    return {"shares": rader}


@router.post("/shares/{share_id}/approve")
async def approve_share(share_id: int, x_admin_key: str | None = Header(default=None),
                        x_auth_request_email: str | None = Header(default=None)) -> dict:
    # Fynd #2: att godkänna en delning ger åtkomst till en apps data → admin-åtgärd.
    await _require_admin_user(x_admin_key, x_auth_request_email)
    share = reg.decide_share(share_id, approve=True, decided_by=_norm_email(x_auth_request_email))
    if not share:
        raise HTTPException(status_code=404, detail="Delningen finns inte.")
    return {"share": share}


@router.post("/shares/{share_id}/deny")
async def deny_share(share_id: int, x_admin_key: str | None = Header(default=None),
                     x_auth_request_email: str | None = Header(default=None)) -> dict:
    await _require_admin_user(x_admin_key, x_auth_request_email)
    share = reg.decide_share(share_id, approve=False, decided_by=_norm_email(x_auth_request_email))
    if not share:
        raise HTTPException(status_code=404, detail="Delningen finns inte.")
    return {"share": share}


@router.delete("/app/{project_id}/share")
async def revoke_share(project_id: str, email: str,
                       x_admin_key: str | None = Header(default=None),
                       x_auth_request_email: str | None = Header(default=None),
                       cf_access_authenticated_user_email: str | None = Header(default=None),
                       cookie: str | None = Header(default=None)) -> dict:
    """Återkalla en delning (ägare eller admin)."""
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    is_admin = bool(settings.master_key) and x_admin_key == settings.master_key
    requester = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    if not is_admin and requester != _norm_email(a.get("owner_email")):
        raise HTTPException(status_code=403, detail="Endast appens ägare eller admin.")
    return {"revoked": reg.revoke_share(project_id, email)}


# ---- F-45: publicera en app öppet (ägaren begär, admin godkänner) -----------

KLASSER_ALDRIG_PUBLIK = ("personuppgift", "känslig", "kanslig")


def _klass_for_publik(project_id: str) -> str | None:
    return _dataklass(project_id)


def _aldrig_publik(project_id: str) -> str:
    return (f"Appen är klassad {_klass_for_publik(project_id)} och kan inte bli publik. Bara appar med "
            "öppna uppgifter får ligga ute utan inloggning. Hela organisationen går att begära.")


async def _kodsparr_atkomst(project_id: str, av: str | None) -> None:
    """Att öppna appen för fler är samma steg ut som att publicera: fynd som ingen admin
    granskat stoppar det. Äldre appar kan sakna rapport, så koden granskas på nytt här."""
    src = _src_dir(project_id)
    kalla = src if os.path.isdir(src) else _app_root(project_id)
    rapport = await asyncio.to_thread(codereview.prova, settings.apps_dir, safe_name(project_id),
                                      kalla, _norm_email(av))
    if rapport:
        raise HTTPException(status_code=409, detail=codereview.sparrbesked(rapport))


@router.post("/app/{project_id}/publish")
async def request_publish(
    project_id: str,
    niva: str = Body("publik", embed=True),
    manader: int = Body(12, embed=True),
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_admin_key: str | None = Header(default=None),
    cookie: str | None = Header(default=None),   # /app/-routern saknar sso-middlewaren
) -> dict:
    """Ägaren begär en högre åtkomstnivå för en period (2026-10-13):
      * niva='organisationen' — alla med stadskonto (inloggning krävs),
      * niva='publik' — vem som helst, utan inloggning;
      * manader = 3, 6 eller 12. När perioden gått ut blir appen privat igen.

    Ändrar ingenting i sig — appen behåller sin nivå tills en admin godkänt. Samma
    fyra-ögon-mönster som delning, av samma skäl: att lägga ut något från kommunen
    öppet är ett publiceringsbeslut, inte en inställning."""
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    requester = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    is_admin = bool(settings.master_key) and x_admin_key == settings.master_key
    owner = _norm_email(a.get("owner_email"))
    if not is_admin and (not owner or requester != owner):
        raise HTTPException(status_code=403,
                            detail="Endast appens ägare eller admin kan begära publicering.")
    # Direktanrop (tester, interna anrop) får FastAPI:s Body-objekt som standardvärde.
    niva = niva if isinstance(niva, str) else "publik"
    manader = manader if isinstance(manader, int) else 12
    if niva == "publik" and _klass_for_publik(project_id) in KLASSER_ALDRIG_PUBLIK:
        raise HTTPException(status_code=422, detail=_aldrig_publik(project_id))
    await _kodsparr_atkomst(project_id, requester)
    try:
        app = reg.request_publish(project_id, requester or "admin", niva, manader)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {"app": app, "info": "Väntar på admin-godkännande. Appen behåller sin nuvarande åtkomst tills dess."}


@router.post("/app/{project_id}/atkomst/sank")
async def sank_atkomst(
    project_id: str,
    niva: str = Body(embed=True),
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_admin_key: str | None = Header(default=None),
    cookie: str | None = Header(default=None),
) -> dict:
    """Sänk åtkomsten DIREKT — publik → hela organisationen → privat. Ägaren eller en admin,
    inget godkännande: att stänga en app ska aldrig behöva vänta på någon."""
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    vem = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    agare = _norm_email(a.get("owner_email"))
    if not (vem and vem == agare) and not (vem and await policy_client.is_admin(vem)):
        raise HTTPException(status_code=403, detail="Endast appens ägare eller admin kan ändra åtkomsten.")
    try:
        app = reg.sank_atkomst(project_id, niva, vem)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return {"app": app, "niva": reg.atkomstniva(project_id)}


@router.post("/app/{project_id}/publish/decide")
async def decide_publish(
    project_id: str,
    approve: bool = Body(embed=True),
    bekrafta_oppen: bool = Body(False, embed=True),
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
    cookie: str | None = Header(default=None),   # /app/-routern saknar sso-middlewaren
) -> dict:
    """Admin godkänner eller avslår publicering. Avslag ställer tillbaka appen till
    intern — samma väg används för att ÅTERKALLA en publicering.

    Publik kräver öppen dataklass (2026-11-03). Personuppgift och känslig kan aldrig bli
    publik. En app klassad intern, eller inte alls, kan bli det om admin intygar att den
    bara har öppna uppgifter: `bekrafta_oppen`. Klassen skrivs av policy (som äger
    project.md) efter det här svaret, och tills dess håller atkomstniva() appen stängd."""
    beslutare = await _identitet(x_auth_request_email, None, cookie)
    await _require_admin_user(x_admin_key, beslutare)
    a = reg.get(project_id)
    if not a:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    klass_ska_bekraftas = False
    if approve:
        if (a.get("publish_level") or "publik") == "publik":
            klass = _klass_for_publik(project_id)
            if klass in KLASSER_ALDRIG_PUBLIK:
                raise HTTPException(status_code=422, detail=_aldrig_publik(project_id))
            if klass not in ("öppen", "oppen"):
                if bekrafta_oppen is not True:
                    raise HTTPException(status_code=409, detail=(
                        f"Appen är klassad {klass or 'utan dataklass'}. Bara appar med öppna uppgifter får "
                        "bli publika. Bekräfta att appen bara innehåller öppna uppgifter, eller avslå."))
                klass_ska_bekraftas = True
        await _kodsparr_atkomst(project_id, beslutare)
    app = reg.decide_publish(project_id, bool(approve), beslutare)
    if not app:
        raise HTTPException(status_code=404, detail="Appen finns inte.")
    return {"app": app, "publik": reg.is_public(project_id), "niva": reg.atkomstniva(project_id),
            "atkomst_till": app.get("atkomst_till"), "klass_ska_bekraftas": klass_ska_bekraftas}


@router.get("/publish/requests")
async def list_publish_requests(
    status: str | None = "pending",
    x_admin_key: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Admin: väntande publiceringsbegäranden. Kräver admin-roll av samma skäl som
    /shares — listan avslöjar annars app-id och ägare för vem som helst."""
    await _require_admin_user(x_admin_key, x_auth_request_email)
    rader = reg.list_publish_requests(status)
    for r in rader:
        r["dataklass"] = _klass_for_publik(r["project_id"])
    return {"requests": rader}


@router.get("/access/gate")
async def access_gate(
    x_forwarded_uri: str | None = Header(default=None),
    x_forwarded_host: str | None = Header(default=None),
    x_forwarded_proto: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
    cf_access_authenticated_user_email: str | None = Header(default=None),
    cookie: str | None = Header(default=None),
):
    """Traefik forward-auth (F-43/F-45): avgör om en app-sökväg får serveras.

    ⚠️ HÄR LÅG HÅLET. Grinden hade en "degraderad öppning": saknades identitet
    släpptes anropet igenom (204). Det byggde på antagandet i den gamla docstringen —
    "i drift sätter Cloudflare Access alltid e-posten". Det gällde till SSO-cutovern
    2026-09-04, då Access kopplades bort. Därefter satte INGEN headern på den här
    routern, så varje appsida serverades till vem som helst på internet. Bevisat med
    en oinloggad begäran 2026-09-07: HTTP 200 + hela appen.

    Nu gäller i stället (fail-closed hela vägen):
      • Publik app (admin-godkänd publicering) → 204 utan inloggning. Det är hela
        poängen med öppna lanen; en publik sida får inte kräva stadskonto.
      • Intern app + ingen identitet → 303 till inloggningen, med returadress. Vi
        svarar INTE 401 — då hade webbläsaren bara visat "Unauthorized" (samma fälla
        som sso-middlewaren dokumenterar i compose.sso.yml).
      • Intern app + identitet utan åtkomst → 403.
      • Okänd app → 404. (Tidigare 204 = läckte att sökvägen fanns.)
    """
    uri = x_forwarded_uri or ""
    # Eget ursprung (F-SAK-06): på en appvärd (<etikett>-app.<domän>) serveras BARA den
    # värdens egen app och de delade biblioteken. Allt annat – app-sandbox övriga
    # endpoints, andra appars /app/<x>/ – är 404 här. Annars kunde app A:s JavaScript
    # läsa app B:s data som "samma ursprung".
    appvard = ursprung.ar_appvard(x_forwarded_host)
    if not uri.startswith("/app/"):
        if appvard:
            raise HTTPException(status_code=404, detail="Finns inte.")
        return Response(status_code=204)
    delar = uri.split("/")
    pid = delar[2].split("?")[0] if len(delar) > 2 else ""
    if not pid:
        if appvard:
            raise HTTPException(status_code=404, detail="Finns inte.")
        return Response(status_code=204)
    # Delade tredjepartsbibliotek (`/app/_vendor/...`) är inte en app: läsbara för alla,
    # skrivbara för ingen. Utan undantaget hade registret svarat 404 här — och en PUBLIK
    # app som laddar GeoGebra hade blivit trasig för just den publik den är till för.
    if pid == vendor.VENDOR_ID:
        return Response(status_code=204)
    if appvard and not ursprung.hor_ihop(x_forwarded_host, pid):
        raise HTTPException(status_code=404, detail="Appen finns inte på den här adressen.")
    if not reg.get(pid):
        raise HTTPException(status_code=404, detail="Appen finns inte.")

    # Publicerad öppet → ingen inloggning krävs.
    if reg.is_public(pid):
        return Response(status_code=204)

    email = await _identitet(x_auth_request_email, cf_access_authenticated_user_email, cookie)
    if not email:
        # Skicka till inloggningen och tillbaka hit igen.
        # ⚠️ Location MÅSTE vara absolut mot den PUBLIKA värden. En relativ URL
        # löstes upp mot app-sandbox egen adress och webbläsaren fick
        # `http://app-sandbox:8090/oauth2/start…` — en intern host som inte går att
        # nå, och som dessutom läckte serverns interna namn. Värden tas därför ur
        # X-Forwarded-* (Traefik sätter dem; forwardauth kör med trustForwardHeader).
        host = (x_forwarded_host or "").split(",")[0].strip()
        # Protokollet får INTE tas rakt av från X-Forwarded-Proto: Cloudflare
        # terminerar TLS vid kanten och skickar http vidare till Traefik, så headern
        # säger "http" trots att användaren kom över https. En http-Location hade
        # gett en extra uppgradering-rundtur (eller en loop bakom HSTS). Publika
        # värdar är alltid https; bara localhost/dev får följa headern.
        lokal = host.startswith("localhost") or host.startswith("127.0.0.1")
        proto = ((x_forwarded_proto or "http").split(",")[0].strip() or "http") if lokal else "https"
        bas = f"{proto}://{host}" if host else ""      # tom bas = relativ (dev/test)
        if appvard:
            # Appvärden har ingen /oauth2/ (bara appens egna sökvägar routas hit).
            # Logga in på forma och kom tillbaka hit: oauth2-proxy godkänner rd mot
            # whitelist_domains = .<domän>, och SSO-cookien gäller för hela domänen.
            rd = f"https://{ursprung.vard(pid)}{uri}"
            return RedirectResponse(url=f"{adresser.FORMA}/oauth2/start?rd={quote(rd, safe='')}",
                                    status_code=303)
        return RedirectResponse(url=f"{bas}/oauth2/start?rd={quote(uri, safe='')}",
                                status_code=303)
    if reg.has_access(pid, email):
        return Response(status_code=204)
    # Admins kommer alltid in (beslut 2026-10-13) — även i appar som inte delats till dem.
    if await policy_client.is_admin(email):
        return Response(status_code=204)
    raise HTTPException(
        status_code=403,
        detail="Du har inte åtkomst till denna app. Be ägaren dela den till din e-post.",
    )
