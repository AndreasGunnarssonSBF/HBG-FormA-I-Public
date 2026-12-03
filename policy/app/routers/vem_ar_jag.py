"""/vem-ar-jag — TESTSIDA: vad kan vi utläsa om den inloggade via SSO + Graph? (2026-10-05)

Frågan: går det att se vem som är ens chef? Inte ur själva inloggningen (Entras ID-token
bär namn, e-post och grupper — inte chef), men troligen ur Microsoft Graph `GET /me/manager`
med användarens EGEN token, som oauth2-proxy redan skickar vidare (`X-Auth-Request-Access-Token`,
samma väg som SharePoint-trimningen). Två saker är okända tills vi provar:
  1. Har token rätt behörighet? Vi begär bara `openid profile email offline_access`.
  2. Är chefsfältet ifyllt i organisationens Entra? (Kommer från HR-systemet — eller inte alls.)

Sidan svarar på båda, för EN person: bara adresserna i `VEM_AR_JAG_TILLATNA` (standard: ingen). Alla andra får 404 — sidan ska inte ens synas finnas. Inget sparas, inget loggas,
och token visas aldrig: bara vilka behörigheter (scp) den bär och när den går ut.
"""
from __future__ import annotations

import base64
import html
import json
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Header
from fastapi.responses import HTMLResponse

from .._common import _user_email
from ..config import settings

router = APIRouter()

GRAPH = "https://graph.microsoft.com/v1.0"


def _tillaten(epost: str) -> bool:
    lista = {e.strip().lower() for e in (settings.vem_ar_jag_tillatna or "").split(",") if e.strip()}
    return bool(epost) and epost.lower() in lista


def token_info(token: str) -> dict:
    """Vad token säger om sig själv — UTAN signaturkontroll (vi litar inte på innehållet,
    vi vill bara se vilka behörigheter Entra gav). Själva token visas aldrig."""
    try:
        nyttolast = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(nyttolast + "=" * (-len(nyttolast) % 4)))
    except Exception:  # noqa: BLE001
        return {"lasbar": False}
    exp = data.get("exp")
    return {"lasbar": True, "aud": str(data.get("aud", "")), "scp": str(data.get("scp", "")),
            "exp": datetime.fromtimestamp(exp, timezone.utc).isoformat(timespec="minutes") if exp else ""}


def graph(sokvag: str, token: str, hamta=None) -> tuple[int, dict]:
    """(HTTP-status, JSON) från Graph med användarens egen token. Fel blir (0, {fel})."""
    hamta = hamta or (lambda url, h: httpx.get(url, headers=h, timeout=10))
    try:
        r = hamta(f"{GRAPH}{sokvag}", {"Authorization": f"Bearer {token}"})
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {}
    except Exception as e:  # noqa: BLE001
        return 0, {"fel": type(e).__name__}


def _rad(namn: str, varde) -> str:
    return (f'<tr><th>{html.escape(namn)}</th><td>{html.escape(str(varde) if varde not in (None, "") else "—")}</td></tr>')


def _graf_kort(rubrik: str, status: int, data: dict, falt: list[tuple[str, str]], tolkning: dict[int, str]) -> str:
    if status == 200:
        kropp = "<table>" + "".join(_rad(n, data.get(k)) for n, k in falt) + "</table>"
        klass = "ok"
    else:
        felkod = (data.get("error") or {}).get("code", "") if isinstance(data.get("error"), dict) else data.get("fel", "")
        kropp = (f"<p><b>HTTP {status or 'ingen kontakt'}</b> {html.escape(str(felkod))}</p>"
                 f"<p>{html.escape(tolkning.get(status, 'Oväntat svar från Graph.'))}</p>")
        klass = "fel"
    return f'<section class="{klass}"><h2>{html.escape(rubrik)}</h2>{kropp}</section>'


@router.get("/vem-ar-jag", response_class=HTMLResponse)
def vem_ar_jag(cf_access_authenticated_user_email: str | None = Header(default=None),
               x_auth_request_email: str | None = Header(default=None),
               x_auth_request_access_token: str | None = Header(default=None)) -> HTMLResponse:
    epost = (_user_email(cf_access_authenticated_user_email, x_auth_request_email) or "").lower()
    if not _tillaten(epost):
        return HTMLResponse("Not Found", status_code=404)

    token = x_auth_request_access_token or ""
    delar = [f'<section><h2>Inloggad som</h2><table>{_rad("E-post (från SSO)", epost)}</table></section>']
    if not token:
        delar.append('<section class="fel"><h2>Ingen Graph-token</h2><p>oauth2-proxy skickade ingen '
                     'åtkomsttoken med anropet. Då kan vi inte fråga Graph alls — kontrollera '
                     '<code>pass_access_token</code> och <code>sso-headers</code>.</p></section>')
    else:
        ti = token_info(token)
        delar.append('<section><h2>Token (aldrig visad — bara vad den säger om sig själv)</h2><table>'
                     + _rad("Läsbar", "ja" if ti.get("lasbar") else "nej")
                     + _rad("Mottagare (aud)", ti.get("aud")) + _rad("Behörigheter (scp)", ti.get("scp"))
                     + _rad("Går ut", ti.get("exp")) + "</table></section>")
        s1, mig = graph("/me?$select=displayName,mail,jobTitle,department,officeLocation,employeeId", token)
        delar.append(_graf_kort("Min profil i Graph (/me)", s1, mig,
                                [("Namn", "displayName"), ("E-post", "mail"), ("Titel", "jobTitle"),
                                 ("Avdelning", "department"), ("Kontor", "officeLocation")],
                                {401: "Token gäller inte för Graph (fel mottagare eller utgången).",
                                 403: "Token saknar behörighet att läsa profilen (User.Read)."}))
        s2, chef = graph("/me/manager?$select=displayName,mail,jobTitle,department", token)
        delar.append(_graf_kort("Min chef i Graph (/me/manager)", s2, chef,
                                [("Namn", "displayName"), ("E-post", "mail"), ("Titel", "jobTitle"),
                                 ("Avdelning", "department")],
                                {404: "Graph svarar, men INGEN chef är registrerad på ditt konto. Chefsfältet "
                                      "fylls inte i från HR-systemet — då hjälper ingen teknik på vår sida.",
                                 401: "Token gäller inte för Graph (fel mottagare eller utgången).",
                                 # Uppmätt 2026-10-05: User.Read räcker INTE — den gäller bara det egna
                                 # kontot, och chefen är ett annat. Kräver User.ReadBasic.All.
                                 403: "Token saknar behörighet att läsa chefen. User.Read räcker inte (den "
                                      "gäller bara ditt eget konto, chefen är ett annat) — det krävs "
                                      "User.ReadBasic.All i inloggningens scope och i appens samtycke."}))
        if s2 == 200:
            delar.append('<section class="ok"><h2>Slutsats</h2><p>Det går: vi kan läsa din chef med din egen '
                         'inloggning, utan IT och utan att spara något.</p></section>')

    sida = ('<!DOCTYPE html><html lang="sv"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">'
            '<title>Vem är jag? (test)</title><style>'
            'body{font-family:Segoe UI,system-ui,sans-serif;max-width:760px;margin:0 auto;padding:24px 16px;'
            'color:#1B365D;background:#F6F5F2;line-height:1.5}h1{margin:0 0 6px}'
            'section{background:#fff;border:1px solid #E5E0DA;border-radius:12px;padding:14px 18px;margin:14px 0}'
            'section.ok{border-color:#B8E0C8}section.fel{border-color:#FABBCB;background:#FEEBEF}'
            'h2{font-size:16px;margin:0 0 8px}table{border-collapse:collapse;width:100%}'
            'th,td{text-align:left;padding:4px 8px;border-bottom:1px solid #EEEDE8;vertical-align:top;font-size:14px}'
            'th{width:38%;color:#526682;font-weight:600}code{font-size:13px}.liten{font-size:13px;color:#526682}'
            '</style></head><body><h1>Vem är jag? <span class="liten">(testsida)</span></h1>'
            '<p class="liten">Bara synlig för dig. Hämtas direkt från Microsoft Graph med din egen inloggning '
            'när sidan laddas — inget sparas och inget loggas.</p>' + "".join(delar) + '</body></html>')
    return HTMLResponse(sida, headers={"Cache-Control": "no-store"})
