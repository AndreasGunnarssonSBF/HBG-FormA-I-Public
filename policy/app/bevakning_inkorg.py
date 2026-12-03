"""E-postinkorg för nyhetsbrev i omvärldsbevakningen (2026-11-18).

Fråga från en pilotanvändare: nyhetsbrev som bara kommer med e-post. Nu får en bevakning en
egen, hemlig adress (`b-<slump>@inkorg.<domän>`). Ägaren prenumererar med den; varje
utskick blir poster som urvalet bedömer som vanligt.

Vägen in (inga öppna portar på servern, ingen egen e-postserver):
  avsändare → Cloudflare Email Routing (inkorg.<domän>, catch-all) → Email Worker
  `formai-inkorg` → POST https://formaapi.<domän>/inkorg/bevakning med hemlig nyckel
  (INKORG_NYCKEL; tom = avstängt, 503) → `ta_emot` här.

Vad som sparas och varför:
  * Bara brev till en adress som hör till en bevakning. Okänd adress = 404, och Workern
    studsar brevet — vi samlar inte på oss post till gissade adresser.
  * Brevet delas i ARTIKLAR (länk + rubrik + ingress) — ett nyhetsbrev med åtta nyheter
    ska ge åtta bedömningar, inte en. Avregistrering, "visa i webbläsare", sociala medier,
    mailto och bilder sorteras bort.
  * E-postadresser och telefonnummer maskas i all text. Nyhetsbrev är öppen data, men
    kontaktuppgifter i sidfoten behövs inte för en bedömning.
  * Bekräftelsebrev ("bekräfta din prenumeration") känns igen och visas för ägaren med
    sina länkar — annars kommer prenumerationen aldrig igång.
  * Råbrevet sparas INTE. Det tolkade brevet gallras efter GALLRA_DAGAR.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime


from . import adresser, bevakning
from .bevakning_behov import _TELEFON
from .classification import _EPOST

INKORG_VARD = f"inkorg.{adresser.DOMAN}"
GALLRA_DAGAR = 60
LAS_DAGAR = 14
MAX_BYTE = 10 * 1024 * 1024
MAX_PER_DYGN = 200
MAX_ARTIKLAR = 40
_LOKAL_RE = re.compile(r"^b-[a-f0-9]{16}$")
_BRUS = re.compile(r"unsubscribe|avregistrer|avsluta|prenumeration/|manage|preferences|installningar|inställningar|"
                   r"view.?in.?browser|visa.?i.?webbl|webbversion|online.?version|forward|vidarebefordra|"
                   r"facebook\.com|linkedin\.com|twitter\.com|x\.com/|instagram\.com|youtube\.com|"
                   r"privacy|integritet|cookies?", re.I)
_BEKRAFTA = re.compile(r"bekräfta|bekrafta|confirm|verify|verifiera|aktivera din|activate|double.?opt", re.I)
_WEBBVERSION = re.compile(r"view.?in.?browser|visa.?i.?webbl|webbversion|online.?version|läs.?online", re.I)


# ---- Adressen ---------------------------------------------------------------------------

def ny_lokaldel() -> str:
    return "b-" + secrets.token_hex(8)


def adress(lokaldel: str) -> str:
    return f"{lokaldel}@{INKORG_VARD}"


def _katalog(pid: str) -> str:
    return os.path.join(bevakning._tillstand_dir(pid), "inkorg")


def profil_for(lokaldel: str) -> dict | None:
    if not _LOKAL_RE.match(lokaldel or ""):
        return None
    return next((p for p in bevakning.las_profiler()[0] if p.get("inkorg") == lokaldel), None)


def nyckel_ok(given: str | None) -> bool:
    """Workerns hemlighet. Tom nyckel i miljön = mottagningen är AVSTÄNGD, inte öppen."""
    rätt = os.environ.get("INKORG_NYCKEL", "")
    return bool(rätt) and bool(given) and hmac.compare_digest(rätt, given)


# ---- Tolka ett brev ----------------------------------------------------------------------

def _rensa(text: str) -> str:
    text = _EPOST.sub("[e-post]", text or "")
    return re.sub(r"\s+", " ", _TELEFON.sub("[telefon]", text)).strip()


def _ren(html: str) -> str:
    return bevakning._ren_text(html)


def artiklar(html: str) -> list[dict]:
    """Länkar med en riktig rubrik → artiklar. Rubriken är länktexten, eller närmaste
    rubrik före en "Läs mer"-länk; ingressen är texten mellan rubriken och nästa länk."""
    ren = re.sub(r"<(script|style|head)\b[\s\S]*?</\1>", " ", html or "", flags=re.I)
    ut, sett = [], set()
    traffar = list(re.finditer(r"<a\b[^>]*?href=[\"']([^\"']+)[\"'][^>]*>([\s\S]*?)</a>", ren, re.I))
    for i, m in enumerate(traffar):
        lank = bevakning._html.unescape(m.group(1).strip())
        if not lank.startswith(("https://", "http://")) or _BRUS.search(lank):
            continue
        text = _ren(m.group(2))
        start = m.start()
        if len(text) < 20 or text.lower() in bevakning._ALLMANNA_LANKTEXTER or _BRUS.search(text):
            rubriker = list(re.finditer(r"<h[1-6]\b[^>]*>([\s\S]*?)</h[1-6]>", ren[max(0, start - 2000):start], re.I))
            if not rubriker:
                continue
            text = _ren(rubriker[-1].group(1))
        if len(text) < 15 or _BRUS.search(text) or text in sett:
            continue
        nasta = traffar[i + 1].start() if i + 1 < len(traffar) else len(ren)
        ingress = _ren(ren[m.end():min(nasta, m.end() + 3000)])[:400]
        sett.add(text)
        ut.append({"titel": _rensa(text)[:200], "lank": bevakning.saker_lank(lank), "text": _rensa(ingress)})
        if len(ut) >= MAX_ARTIKLAR:
            break
    return ut


def tolka(raw: bytes) -> dict:
    """Råbrev → {fran, amne, datum, artiklar, text, bekraftelse, lankar, webbversion}."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    namn, avsandare = parseaddr(str(msg.get("From") or ""))
    amne = _rensa(str(msg.get("Subject") or ""))[:200] or "(utan ämne)"
    try:
        datum = parsedate_to_datetime(str(msg.get("Date"))).astimezone(timezone.utc)
    except (TypeError, ValueError):
        datum = datetime.now(timezone.utc)
    html_del = msg.get_body(preferencelist=("html",))
    text_del = msg.get_body(preferencelist=("plain",))
    html = html_del.get_content() if html_del else ""
    text = text_del.get_content() if text_del else ""
    if not html and text:
        # Bara text: gör länkar av adresserna så att artikeldelningen fungerar likadant.
        html = re.sub(r"(https?://[^\s<>\"]+)", r'<a href="\1">\1</a>', bevakning._html.escape(text, quote=False))
        html = html.replace("\n", "<br>")
    alla = [(bevakning._html.unescape(m.group(1)), _ren(m.group(2)))
            for m in re.finditer(r"<a\b[^>]*?href=[\"']([^\"']+)[\"'][^>]*>([\s\S]*?)</a>", html or "", re.I)]
    webb = next((u for u, t in alla if u.startswith("https://") and (_WEBBVERSION.search(t) or _WEBBVERSION.search(u))), "")
    brodtext = _rensa(_ren(html) if html else text)
    bekraftelse = bool(_BEKRAFTA.search(amne) or _BEKRAFTA.search(brodtext[:1500]))
    return {
        "fran": f"{namn} <{avsandare}>" if namn else avsandare, "amne": amne,
        "datum": datum.isoformat(timespec="seconds"),
        "artiklar": [] if bekraftelse else artiklar(html),
        "text": brodtext[:2000], "webbversion": bevakning.saker_lank(webb),
        "bekraftelse": bekraftelse,
        # Bekräftelselänkarna behöver ägaren se och klicka själv — vi klickar aldrig åt hen.
        "lankar": [{"text": t[:80] or u[:80], "url": u} for u, t in alla if u.startswith("https://")][:15] if bekraftelse else [],
    }


# ---- Ta emot och läsa --------------------------------------------------------------------

class Okand(KeyError):
    """Adressen hör inte till någon bevakning."""


def gallra(pid: str, idag: date | None = None) -> int:
    k = _katalog(pid)
    if not os.path.isdir(k):
        return 0
    grans = ((idag or date.today()) - timedelta(days=GALLRA_DAGAR)).isoformat()
    bort = 0
    for namn in os.listdir(k):
        if namn.endswith(".json") and namn[:10] < grans:
            os.remove(os.path.join(k, namn))
            bort += 1
    return bort


def ta_emot(raw: bytes, till: str, *, nu: datetime | None = None) -> dict:
    """Spara ett inkommet brev hos rätt bevakning. Kastar Okand (404) eller ValueError."""
    if len(raw) > MAX_BYTE:
        raise ValueError("Brevet är för stort.")
    lokal, _, vard = (till or "").strip().lower().partition("@")
    p = profil_for(lokal) if vard == INKORG_VARD else None
    if not p:
        raise Okand(till)
    nu = nu or datetime.now(timezone.utc)
    k = _katalog(p["id"])
    os.makedirs(k, exist_ok=True)
    idag = nu.date().isoformat()
    if sum(1 for n in os.listdir(k) if n.startswith(idag)) >= MAX_PER_DYGN:
        raise ValueError("För många brev i dag till den här adressen.")
    brev = tolka(raw)
    bid = f"{idag}-{nu.strftime('%H%M%S')}-{secrets.token_hex(3)}"
    bevakning._skriv_json(os.path.join(k, f"{bid}.json"), {"id": bid, "mottaget": nu.isoformat(timespec="seconds"), **brev})
    gallra(p["id"], nu.date())
    return {"id": bid, "bevakning": p["id"], "artiklar": len(brev["artiklar"]), "bekraftelse": brev["bekraftelse"]}


def lista(pid: str, antal: int = 20) -> list[dict]:
    k = _katalog(pid)
    if not os.path.isdir(k):
        return []
    ut = []
    for namn in sorted(os.listdir(k), reverse=True)[:antal]:
        try:
            with open(os.path.join(k, namn), encoding="utf-8") as fh:
                b = json.load(fh)
        except (OSError, ValueError):
            continue
        ut.append({k2: b.get(k2) for k2 in ("id", "mottaget", "fran", "amne", "bekraftelse", "lankar", "webbversion")}
                  | {"artiklar": len(b.get("artiklar") or [])})
    return ut


def poster(pid: str, idag: date, tak: int) -> list[dict]:
    """Motorns källa: artiklarna ur brev som kommit de senaste LAS_DAGAR. "Sedda" i motorn
    gör att samma artikel bara bedöms en gång. Bekräftelsebrev ger inga poster."""
    k = _katalog(pid)
    if not os.path.isdir(k):
        return []
    grans = (idag - timedelta(days=LAS_DAGAR)).isoformat()
    ut = []
    for namn in sorted(os.listdir(k), reverse=True):
        if not namn.endswith(".json") or namn[:10] < grans:
            continue
        try:
            with open(os.path.join(k, namn), encoding="utf-8") as fh:
                b = json.load(fh)
        except (OSError, ValueError):
            continue
        if b.get("bekraftelse"):
            continue
        datum = str(b.get("datum") or b.get("mottaget") or "")[:10]
        kalla = re.sub(r"\s*<.*?>\s*", "", str(b.get("fran") or "")).strip() or "Nyhetsbrev"
        if b.get("artiklar"):
            ut += [{"titel": a["titel"], "lank": a["lank"], "publicerad": datum, "alder_dagar": 0,
                    "text": f"Ur nyhetsbrevet \"{b.get('amne')}\". {a.get('text') or ''}".strip(), "kalla_namn": kalla}
                   for a in b["artiklar"]]
        else:
            # Utan länk minns motorn posten på rubriken — och ett veckobrev heter ofta likadant
            # varje vecka. Datumet i rubriken gör varje utskick till en ny post.
            amne = b.get("amne") or "(utan ämne)"
            ut.append({"titel": amne if b.get("webbversion") else f"{amne} ({datum})", "lank": b.get("webbversion") or "",
                       "publicerad": datum, "alder_dagar": 0, "text": (b.get("text") or "")[:600], "kalla_namn": kalla})
    return ut[:tak]


def provbrev(adress_: str, mejla) -> tuple[bool, str]:
    """Skicka ett litet nyhetsbrev till adressen — för att se att hela vägen fungerar."""
    html = ("<h1>Provutskick</h1><p>Det här är ett provbrev från FormA(I).</p>"
            "<h2><a href='https://www.esamverka.se/'>eSam: Digital samverkan i offentlig sektor (prov)</a></h2>"
            "<p>En ingress som beskriver den första artikeln i provbrevet.</p>"
            "<p><a href='https://exempel.se/avregistrera'>Avregistrera</a></p>")
    return mejla(adress_, "Provutskick till bevakningens inkorg", "Provbrev från FormA(I).", html=html)

