"""Adaptrar för kopplingarna (kopplingar.py): EN funktion per källa.

Varje adapter tar (inställningar, hemlighet, dagens datum, http) och returnerar
`{samling: [post, …]}` där varje post har ett fast `nyckel`-fält — motorn uppdaterar
posten med samma nyckel i stället för att skapa en ny, så en körning varje natt ger
inga dubbletter.

Gemensam regel: bara SAMMANSTÄLLD statistik. Ingen adapter hämtar enskilda besök,
enskilda mottagare eller enskilda svar — det är inte vad en instrumentpanel behöver, och
då behöver datan inte heller klassas som personuppgift.

`http(metod, url, **kw) -> httpx.Response` är utbytbar så att testerna aldrig går ut på nätet.
"""
from __future__ import annotations

import base64
import json
import time
from datetime import date, timedelta
from typing import Callable
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

Http = Callable[..., httpx.Response]


class KallFel(Exception):
    """Källan svarade fel, eller kopplingen är inte färdigkonfigurerad. Visas i rapporten."""


def standard_http(metod: str, url: str, **kw) -> httpx.Response:
    return httpx.request(metod, url, timeout=60, **kw)


def utan_fragedel(url: str) -> str:
    """Ta bort ?…#… ur en adress. Frågedelen bär ibland e-post, namn eller id
    (?email=…, ?personnummer=…) — det hör aldrig hemma i en statistikpanel."""
    try:
        d = urlsplit(str(url))
        return urlunsplit((d.scheme, d.netloc, d.path, "", ""))
    except ValueError:
        return str(url).split("?")[0].split("#")[0]


def _json(r: httpx.Response, kalla: str):
    if r.status_code in (401, 403):
        raise KallFel(f"{kalla} nekade åtkomst (HTTP {r.status_code}) — kontrollera nyckeln och behörigheten.")
    if r.status_code >= 400:
        raise KallFel(f"{kalla} svarade HTTP {r.status_code}.")
    try:
        return r.json()
    except ValueError as e:
        raise KallFel(f"{kalla} svarade inte med JSON.") from e


def _dagar(inst: dict, standard: int, tak: int) -> int:
    try:
        return max(1, min(int(inst.get("dagar") or standard), tak))
    except (TypeError, ValueError):
        return standard


# ---- Matomo (organisationens egen) ----------------------------------------------------------------

def matomo(inst: dict, token: str, idag: date, http: Http = standard_http) -> dict[str, list[dict]]:
    """Reporting API. Token skickas i POST-kroppen (Matomo 4+ kräver det för token_auth)
    och hamnar därför aldrig i en loggad adress. Inställningar: bas_url, site_id, dagar."""
    bas = str(inst.get("bas_url") or "").rstrip("/")
    if not bas.startswith("https://"):
        raise KallFel("Matomo: bas_url saknas eller är inte https.")
    try:
        site = int(inst.get("site_id"))
    except (TypeError, ValueError) as e:
        raise KallFel("Matomo: site_id saknas.") from e
    dagar = _dagar(inst, 30, 400)
    till = idag - timedelta(days=1)
    fran = till - timedelta(days=dagar - 1)
    intervall = f"{fran.isoformat()},{till.isoformat()}"

    def api(metod: str, **extra):
        data = {"module": "API", "method": metod, "idSite": site, "format": "JSON", "token_auth": token, **extra}
        svar = _json(http("POST", f"{bas}/index.php", data=data), "Matomo")
        if isinstance(svar, dict) and svar.get("result") == "error":
            raise KallFel(f"Matomo: {str(svar.get('message') or 'okänt fel')[:200]}")
        return svar

    ut: dict[str, list[dict]] = {"besok": [], "sidor": [], "kallor": [], "enheter": []}
    for dag, v in sorted((api("VisitsSummary.get", period="day", date=intervall) or {}).items()):
        v = v if isinstance(v, dict) else {}          # dag utan besök = [] i Matomo
        ut["besok"].append({
            "nyckel": f"besok:{dag}", "datum": dag, "besok": int(v.get("nb_visits") or 0),
            "unika_besokare": int(v.get("nb_uniq_visitors") or 0), "sidvisningar": int(v.get("nb_actions") or 0),
            "avvisning_procent": float(str(v.get("bounce_rate") or "0").rstrip("%") or 0),
            "snitt_tid_sekunder": int(v.get("avg_time_on_site") or 0)})
    period = {"period_fran": fran.isoformat(), "period_till": till.isoformat()}
    for i, s in enumerate(api("Actions.getPageUrls", period="range", date=intervall, flat=1, filter_limit=50) or [], 1):
        ut["sidor"].append({"nyckel": f"sida:{i}", "plats": i, "sida": utan_fragedel(s.get("url") or s.get("label") or ""),
                            "besok": int(s.get("nb_visits") or 0), "sidvisningar": int(s.get("nb_hits") or 0), **period})
    for i, k in enumerate(api("Referrers.getReferrerType", period="range", date=intervall) or [], 1):
        ut["kallor"].append({"nyckel": f"kalla:{k.get('label')}", "kalla": str(k.get("label") or ""),
                             "besok": int(k.get("nb_visits") or 0), **period})
    for i, e in enumerate(api("DevicesDetection.getType", period="range", date=intervall) or [], 1):
        ut["enheter"].append({"nyckel": f"enhet:{e.get('label')}", "enhet": str(e.get("label") or ""),
                              "besok": int(e.get("nb_visits") or 0), **period})
    return ut


# ---- Google Search Console ---------------------------------------------------------------

GSC_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def google_token(tjanstekonto: dict, http: Http = standard_http, nu: float | None = None) -> str:
    """OAuth-token för ett Google-tjänstekonto (JWT, RS256) — utan Googles SDK."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    for falt in ("client_email", "private_key", "token_uri"):
        if not tjanstekonto.get(falt):
            raise KallFel(f"Search Console: tjänstekontots nyckelfil saknar '{falt}'.")
    nu = int(nu or time.time())
    huvud = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    krav = _b64(json.dumps({"iss": tjanstekonto["client_email"], "scope": GSC_SCOPE,
                            "aud": tjanstekonto["token_uri"], "iat": nu, "exp": nu + 3600}).encode())
    nyckel = serialization.load_pem_private_key(tjanstekonto["private_key"].encode(), password=None)
    signatur = nyckel.sign(f"{huvud}.{krav}".encode(), padding.PKCS1v15(), hashes.SHA256())
    svar = _json(http("POST", tjanstekonto["token_uri"], data={
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": f"{huvud}.{krav}.{_b64(signatur)}"}), "Google-inloggningen")
    if not svar.get("access_token"):
        raise KallFel("Google-inloggningen gav ingen token.")
    return svar["access_token"]


def search_console(inst: dict, nyckelfil: str, idag: date, http: Http = standard_http) -> dict[str, list[dict]]:
    """Search Analytics API. Inställningar: webbplats ("sc-domain:kommun.example" eller
    "https://kommun.example/"), dagar. Google redovisar med ~3 dygns fördröjning, så
    perioden slutar tre dagar bakåt. Google utelämnar själv sällsynta ("anonymiserade")
    sökfrågor; vi tar dessutom bort frågor som ser ut som e-post eller personnummer."""
    webbplats = str(inst.get("webbplats") or "").strip()
    if not webbplats:
        raise KallFel("Search Console: webbplats saknas.")
    try:
        konto = json.loads(nyckelfil)
    except ValueError as e:
        raise KallFel("Search Console: nyckelfilen är inte giltig JSON.") from e
    token = google_token(konto, http)
    dagar = _dagar(inst, 28, 480)
    till = idag - timedelta(days=3)
    fran = till - timedelta(days=dagar - 1)
    url = f"https://www.googleapis.com/webmasters/v3/sites/{quote(webbplats, safe='')}/searchAnalytics/query"

    def fraga(dimension: str, rader: int) -> list[dict]:
        svar = _json(http("POST", url, headers={"Authorization": f"Bearer {token}"}, json={
            "startDate": fran.isoformat(), "endDate": till.isoformat(), "dimensions": [dimension],
            "rowLimit": rader}), "Search Console")
        return svar.get("rows") or []

    def matt(r: dict) -> dict:
        return {"klick": int(r.get("clicks") or 0), "visningar": int(r.get("impressions") or 0),
                "ctr_procent": round(float(r.get("ctr") or 0) * 100, 2),
                "position": round(float(r.get("position") or 0), 1)}

    period = {"period_fran": fran.isoformat(), "period_till": till.isoformat()}
    ut: dict[str, list[dict]] = {"dagar": [], "sokord": [], "sidor": []}
    for r in fraga("date", dagar + 5):
        d = (r.get("keys") or [""])[0]
        ut["dagar"].append({"nyckel": f"dag:{d}", "datum": d, **matt(r)})
    # Sökorden är det enda i den här källan som kan peka ut en person: någon som söker på
    # ett namn. Google utelämnar själv de mest sällsynta frågorna; vi tar dessutom bara med
    # sökord som visats minst `min_visningar` gånger (standard 50) — det många söker på är
    # ett ämne, inte en individ. Det är det som gör att datan kan klassas ÖPPEN.
    try:
        min_visningar = max(1, int(inst.get("min_visningar") or 50))
    except (TypeError, ValueError):
        min_visningar = 50
    plats = 0
    for r in fraga("query", 100):
        if int(r.get("impressions") or 0) < min_visningar:
            continue
        plats += 1
        ut["sokord"].append({"nyckel": f"sokord:{plats}", "plats": plats, "sokord": (r.get("keys") or [""])[0],
                             **matt(r), **period})
    for i, r in enumerate(fraga("page", 100), 1):
        ut["sidor"].append({"nyckel": f"sida:{i}", "plats": i, "sida": utan_fragedel((r.get("keys") or [""])[0]),
                            **matt(r), **period})
    return ut


# ---- Ungapped -----------------------------------------------------------------------------

def ungapped(inst: dict, nyckel: str, idag: date, http: Http = standard_http) -> dict[str, list[dict]]:
    """⚠️ VÄNTAR PÅ API-DOKUMENTATIONEN. Ungapped har ett API (api.ungapped.com) men vi har
    inte bekräftat sökvägar eller fältnamn. Adaptern är därför VITLISTAD: bara fälten i
    `falt` (källfält → vårt namn) sparas, aldrig något annat. Prenumeranter, mottagarlistor
    och enskilda enkätsvar kan alltså inte följa med av misstag — de finns inte i listan.

    Inställningar: sokvag (t.ex. "/v1/campaigns", bekräftas med Ungapped), lista (nyckeln i
    svaret som innehåller listan, tom = svaret ÄR listan), id_falt, falt {källfält: vårt fält},
    auth ("bearer" | "header:<namn>")."""
    sokvag, falt = str(inst.get("sokvag") or ""), inst.get("falt") or {}
    if not sokvag.startswith("/") or not isinstance(falt, dict) or not falt:
        raise KallFel("Ungapped: kopplingen är inte färdigkonfigurerad (sokvag och falt saknas) — "
                      "vi väntar på Ungappeds API-dokumentation.")
    auth = str(inst.get("auth") or "bearer")
    huvud = ({"Authorization": f"Bearer {nyckel}"} if auth == "bearer"
             else {auth.split(":", 1)[1]: nyckel} if auth.startswith("header:") else {})
    bas = str(inst.get("bas_url") or "https://api.ungapped.com").rstrip("/")
    svar = _json(http("GET", f"{bas}{sokvag}", headers=huvud), "Ungapped")
    lista = svar.get(inst["lista"]) if inst.get("lista") and isinstance(svar, dict) else svar
    if not isinstance(lista, list):
        raise KallFel("Ungapped: svaret innehöll ingen lista på den angivna platsen.")
    id_falt = str(inst.get("id_falt") or "id")
    poster = []
    for o in lista:
        if isinstance(o, dict) and o.get(id_falt) is not None:
            poster.append({"nyckel": f"kampanj:{o[id_falt]}", **{vart: o.get(kalla) for kalla, vart in falt.items()}})
    return {"kampanjer": poster}


KALLOR: dict[str, Callable[..., dict[str, list[dict]]]] = {
    "matomo": matomo, "search_console": search_console, "ungapped": ungapped,
}
# Samlingar som är en ÖGONBLICKSBILD (topplistor) — gamla poster som inte kom med i
# senaste körningen tas bort. Dagserier (besok, dagar) är historik och lämnas.
ERSATTS = {"sidor", "kallor", "enheter", "sokord"}
