"""Egna källor i omvärldsbevakningen — och säker hämtning av ALLA källor (2026-11-18).

Fråga från en pilotanvändare: "kan jag lägga till nyhetsbrev, hemsidor, RSS-flöden, bloggar
(Substack), LinkedIn?". Fram till nu valde man bara ur en kontrollerad katalog. Nu kan
ägaren klistra in en adress och trycka Prova; `undersok` tar reda på vad den är:

  1. ett RSS/Atom-flöde → läses som det är,
  2. en sida som pekar ut sitt flöde (<link rel="alternate">: bloggar, WordPress, Substack,
     Mailchimp-arkiv för nyhetsbrev) eller har ett på /feed, /rss … → flödet används,
  3. en vanlig webbsida med en nyhetslista → sidbevakning med ett föreslaget `monster`.

Bara en källa som faktiskt svarar med poster går att lägga till — en påhittad eller död
adress hade bevakat ingenting, tyst.

Medvetet INTE: sociala medier (LinkedIn, Facebook, X, Instagram, TikTok). De kräver
inloggning, förbjuder automatisk läsning i sina villkor, och flödena handlar om personer —
planen §12 C. Nyhetsbrev som bara kommer med e-post: plattformen har ingen inkorg.

SÄKERHET — varför `hamta` här ersätter den gamla hämtaren för alla källor: med egna
adresser bestämmer en användare vart policy-tjänsten gör anrop. Utan spärr kunde någon
peka ut en intern tjänst (gatewayen, Redis-adminsidor, molnets metadata-adress) och läsa
svaret i provkörningen (SSRF). Därför:
  * bara https och port 443,
  * värdnamnet slås upp och VARJE adress måste vara publik (`is_global`) — inga privata,
    loopback-, link-local- eller reserverade nät,
  * omdirigeringar följs för hand och prövas likadant,
  * efter uppkopplingen kontrolleras adressen man FAKTISKT kom till (skydd mot att
    DNS-svaret byts mellan kontroll och anrop); stämmer den inte läses inget svar,
  * svaret kapas vid MAX_BYTE.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from collections import Counter
from datetime import date
from urllib.parse import urlsplit

import httpx

MAX_BYTE = 3 * 1024 * 1024
MAX_HOPP = 5
TIMEOUT = 20.0
SOCIALA = ("linkedin.com", "facebook.com", "fb.com", "x.com", "twitter.com", "instagram.com",
           "tiktok.com", "threads.net", "youtube.com")
FLODESVAGAR = ("/feed", "/rss", "/feed.xml", "/rss.xml", "/atom.xml", "/index.xml")
# LinkedIns EGNA publikationer (nyhetsrum och bloggar) är vanliga företagssidor, inte
# medlemsinnehåll — de släpps igenom. Personer, företagssidor, inlägg och grupper stoppas
# (de svarar dessutom HTTP 999 på automatisk läsning; mätt 2026-11-18).
_LINKEDIN_PUBLIKATION = re.compile(r"^/(blog(/|$)|business/[^/]+/blog(/|$))", re.I)
SOCIALT_BESKED = ("Inlägg, personer och företagssidor på sociala medier som LinkedIn går inte att bevaka: de kräver "
                  "inloggning, förbjuder automatisk läsning och handlar om personer. LinkedIns egna nyhetsrum och "
                  "bloggar (news.linkedin.com, linkedin.com/blog) går bra. Lägg annars till organisationens nyhetssida, "
                  "blogg eller nyhetsbrevsarkiv — det mesta som postas på LinkedIn finns också där.")


def ar_socialt_innehall(url: str) -> bool:
    """Pekar adressen på medlemsinnehåll i sociala medier (inte på plattformens egna sidor)?"""
    d = urlsplit(url)
    vard = (d.hostname or "").lower()
    if not any(vard == s or vard.endswith("." + s) for s in SOCIALA):
        return False
    if vard.endswith("linkedin.com") and (vard == "news.linkedin.com" or _LINKEDIN_PUBLIKATION.match(d.path or "")):
        return False
    return True


class Spärr(ValueError):
    """Adressen får inte hämtas. Texten visas för användaren."""


# ---- Förvaltningens spärrlista ------------------------------------------------------------
# Beslut 2026-11-18: egna källor är ÖPPNA — vilken publik källa som helst — men en
# admin kan spärra en domän (t.ex. en sajt som inte ska läsas automatiskt). Spärren gäller
# all hämtning, även katalogen, och även underdomäner.

def _sparrfil() -> str:
    import os
    from .config import settings
    return os.path.join(settings.projects_dir, "_bevakning", "sparrade_domaner.json")


def las_sparrade() -> dict[str, dict]:
    import json
    try:
        with open(_sparrfil(), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _domän(s: str) -> str:
    s = (s or "").strip().lower()
    if "://" in s:
        s = urlsplit(s).hostname or ""
    s = s.strip(".").removeprefix("www.")
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", s):
        raise ValueError("Ange en domän, t.ex. exempel.se.")
    return s


def sparra(domän: str, av: str, skal: str = "") -> dict:
    from datetime import datetime, timezone
    from .bevakning import _skriv_json
    d = las_sparrade()
    dom = _domän(domän)
    d[dom] = {"av": av, "skal": (skal or "").strip()[:300],
              "tid": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _skriv_json(_sparrfil(), d)
    return d


def ta_bort_sparr(domän: str) -> dict:
    from .bevakning import _skriv_json
    d = las_sparrade()
    d.pop(_domän(domän), None)
    _skriv_json(_sparrfil(), d)
    return d


def ar_sparrad(vard: str) -> bool:
    vard = (vard or "").lower().strip(".")
    return any(vard == s or vard.endswith("." + s) for s in las_sparrade())


def _ar_publik(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_global and not a.is_multicast


def kontrollera(url: str, uppslag=None) -> str:
    """Kastar Spärr om adressen inte får hämtas. Returnerar värdnamnet."""
    uppslag = uppslag or socket.getaddrinfo
    try:
        d = urlsplit(url)
    except ValueError as e:
        raise Spärr("Adressen går inte att tolka.") from e
    if d.scheme != "https":
        raise Spärr("Bara https-adresser kan bevakas.")
    if d.username or d.password:
        raise Spärr("Adressen får inte innehålla inloggningsuppgifter.")
    if d.port not in (None, 443):
        raise Spärr("Bara vanliga webbadresser (port 443) kan bevakas.")
    vard = (d.hostname or "").lower().rstrip(".")
    if not vard or "." not in vard or vard.endswith((".local", ".internal", ".lan", ".localhost")):
        raise Spärr("Adressen pekar inte på en publik webbplats.")
    if ar_sparrad(vard):
        raise Spärr(f"{vard} är spärrad för omvärldsbevakningen av förvaltningen.")
    try:
        svar = uppslag(vard, 443, type=socket.SOCK_STREAM)
    except OSError as e:
        raise Spärr(f"Hittar inte webbplatsen {vard}.") from e
    ipn = {s[4][0] for s in svar}
    if not ipn or not all(_ar_publik(ip) for ip in ipn):
        raise Spärr("Adressen pekar inte på en publik webbplats.")
    return vard


def _server_ip(r: httpx.Response) -> str | None:
    """Adressen anslutningen faktiskt gick till (httpcore lägger den i extensions)."""
    try:
        strom = r.extensions.get("network_stream")
        adr = strom.get_extra_info("server_addr") if strom else None
        return adr[0] if adr else None
    except Exception:  # noqa: BLE001 — saknas uppgiften kan vi inte bevisa något
        return None


def hamta(url: str) -> tuple[int, str]:
    """Säker hämtning för omvärldsbevakningen. Samma kontrakt som tidigare hamta_http:
    (status, text). Kastar vid spärr eller nätfel — anroparen gör det till ett källfel."""
    from .bevakning import USER_AGENT
    nu = url
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, headers={"User-Agent": USER_AGENT}) as c:
        for _ in range(MAX_HOPP + 1):
            kontrollera(nu)
            with c.stream("GET", nu) as r:
                ip = _server_ip(r)
                if ip is not None and not _ar_publik(ip):
                    raise Spärr("Adressen pekar inte på en publik webbplats.")
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    nu = str(httpx.URL(nu).join(r.headers["location"]))
                    continue
                delar, storlek = [], 0
                for bit in r.iter_bytes():
                    delar.append(bit)
                    storlek += len(bit)
                    if storlek > MAX_BYTE:
                        break
                kodning = r.encoding or "utf-8"
                return r.status_code, b"".join(delar)[:MAX_BYTE].decode(kodning, errors="replace")
    raise Spärr("För många omdirigeringar.")


# ---- Prova en adress --------------------------------------------------------------------

def _ar_flode(text: str) -> bool:
    return bool(re.search(r"<(rss|feed|rdf:RDF)\b", (text or "")[:3000], re.I))


def _flodets_namn(text: str) -> str:
    m = re.search(r"<title[^>]*>([\s\S]*?)</title>", text or "", re.I)
    if not m:
        return ""
    t = re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t)).strip()[:60]


def _alternativa_floden(html: str, bas: str) -> list[str]:
    ut = []
    for m in re.finditer(r"<link\b[^>]*>", html or "", re.I):
        tagg = m.group(0)
        if re.search(r"rel=[\"']?alternate", tagg, re.I) and re.search(r"application/(rss|atom)\+xml", tagg, re.I):
            h = re.search(r"href=[\"']([^\"']+)[\"']", tagg, re.I)
            if h:
                try:
                    ut.append(str(httpx.URL(bas).join(h.group(1).strip())))
                except Exception:  # noqa: BLE001
                    continue
    return list(dict.fromkeys(ut))[:3]


def foresla_monster(html: str, bas: str) -> str:
    """Den del av adressen som nyheterna/inläggen har gemensamt på sidan, t.ex. '/nyheter/'.
    Vanligaste första sökvägsled bland länkar på samma webbplats som har minst ett led till —
    och det andra ledet också, när de flesta av dem delar det (AI Sweden: '/sv/' är hela
    webbplatsen, '/sv/nyheter/' är nyheterna; mätt 2026-11-18)."""
    from .bevakning import _vard
    vard = _vard(bas)
    ren = re.sub(r"<(script|style|noscript|nav|footer|header)\b[\s\S]*?</\1>", " ", html or "", flags=re.I)
    rakna: Counter = Counter()
    for m in re.finditer(r"<a\b[^>]*?href=[\"']([^\"'#]+)[\"']", ren, re.I):
        try:
            u = httpx.URL(bas).join(m.group(1).strip())
        except Exception:  # noqa: BLE001
            continue
        if str(u.scheme) != "https" or _vard(str(u)) != vard:
            continue
        led = [x for x in u.path.split("/") if x]
        if len(led) >= 2 and len(led[-1]) >= 8:          # ett inlägg har en "slug", inte /om-oss
            rakna["/" + led[0] + "/"] += 1
            if len(led) >= 3:
                rakna["/" + led[0] + "/" + led[1] + "/"] += 1
    forsta = Counter({k: n for k, n in rakna.items() if k.count("/") == 2})
    if not forsta:
        return ""
    bast, n = forsta.most_common(1)[0]
    if re.fullmatch(r"/20\d\d/", bast):
        return "/20"            # ett årtal först (/2026/november/…): gå inte djupare, månaden byts också
    djupare = [(k, m) for k, m in rakna.items() if k.count("/") == 3 and k.startswith(bast)]
    if djupare:
        k2, m2 = max(djupare, key=lambda x: x[1])
        if m2 >= 3 and m2 >= 0.6 * n:
            bast = k2
    # Ett årtal i mönstret slutar fungera vid nyår (news.linkedin.com gav '/2026/'):
    # '/20' täcker alla år framåt — samma knep som katalogens DIGG ('/nyheter/20').
    return re.sub(r"/20\d\d/$", "/20", bast)


def _normalisera(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise Spärr("Klistra in en adress.")
    if url.startswith("http://"):
        url = "https://" + url[7:]
    if not url.startswith("https://"):
        url = "https://" + url
    return url[:500]


def undersok(url: str, monster: str = "", *, hamta_fn=None, idag: date | None = None) -> dict:
    """Vad är adressen? → {form: rss|sida, url, namn, monster?, antal, exempel[≤5]}.
    Kastar Spärr/ValueError med ett begripligt besked."""
    from . import bevakning
    hamta_fn = hamta_fn or hamta
    idag = idag or date.today()
    url = _normalisera(url)
    vard = (urlsplit(url).hostname or "").lower()
    if ar_socialt_innehall(url):
        raise Spärr(SOCIALT_BESKED)

    def flode(u: str, text: str) -> dict | None:
        if not _ar_flode(text):
            return None
        poster, _ = bevakning.parsa_rss(text, 10, idag)
        if not poster:
            return None
        # Tjänster som gör om LinkedIn-inlägg till RSS (rss.app m.fl.) för in personers
        # inlägg bakvägen — samma skäl som ovan gäller.
        if sum(ar_socialt_innehall(p.get("lank") or "") for p in poster) * 2 >= len(poster):
            raise Spärr(SOCIALT_BESKED)
        return {"form": "rss", "url": u, "namn": _flodets_namn(text) or vard, "antal": len(poster),
                "exempel": [{"titel": p["titel"], "publicerad": p.get("publicerad", "")} for p in poster[:5]]}

    status, text = hamta_fn(url)
    if status != 200:
        raise ValueError(f"Adressen svarade med HTTP {status}. Kontrollera att den går att öppna i webbläsaren.")
    if (svar := flode(url, text)):
        return svar
    # En sida: pekar den ut sitt flöde? Annars de vanliga flödesadresserna (WordPress,
    # Substack m.fl. har /feed).
    kandidater = _alternativa_floden(text, url)
    rot = url.split("?")[0].rstrip("/")
    kandidater += [rot + v for v in FLODESVAGAR[:3]]
    if vard.endswith(".substack.com"):
        kandidater.insert(0, f"https://{vard}/feed")
    for k in list(dict.fromkeys(kandidater))[:5]:
        try:
            s2, t2 = hamta_fn(k)
        except Exception:  # noqa: BLE001 — en gissning som inte finns är inget fel
            continue
        if s2 == 200 and (svar := flode(k, t2)):
            return svar
    # Ingen RSS: sidbevakning, med ett föreslaget (eller angivet) mönster.
    monster = (monster or "").strip()[:80] or foresla_monster(text, url)
    if monster:
        poster, _ = bevakning.parsa_sida(text, url, monster, 10, idag)
        if len(poster) >= 2:
            namn = _flodets_namn(text) or vard
            return {"form": "sida", "url": url, "namn": namn, "monster": monster, "antal": len(poster),
                    "exempel": [{"titel": p["titel"], "publicerad": p.get("publicerad", "")} for p in poster[:5]]}
    raise ValueError("Hittade varken ett RSS-flöde eller en nyhetslista på adressen. Pröva sidan där "
                     "nyheterna eller inläggen listas (t.ex. …/nyheter eller …/blogg).")
