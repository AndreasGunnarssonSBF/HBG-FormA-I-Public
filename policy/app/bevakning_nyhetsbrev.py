"""Nyhetsbrevsutkast ur omvärldsbevakningen — "redaktörens val" och puffar.

Maniolas Radar gör det: bevakningen blir ett utkast till ett nyhetsbrev som en redaktör
putsar och skickar. Hos oss är det ett UTKAST, aldrig ett utskick: AI:n skriver, en
människa läser, ändrar, och skickar själv vidare (kopiera till Outlook, ladda ner HTML).
Plattformen mejlar bara till den som bad om utkastet.

Tre regler:
  * **Länkar och källor kommer från underlaget, aldrig från modellen.** Modellen pekar
    på en post med dess nummer; adressen, källan och datumet slår vi upp själva. En
    påhittad länk i ett nyhetsbrev till hundra kollegor vore värre än ingen länk.
  * **Allt som kommer tillbaka från sidan valideras igen** innan det blir HTML: texten
    escapas, länkar måste vara http(s), personuppgifter stoppas (öppen del).
  * **HTML:en byggs på servern**, samma sätt som bevakningens mejl — inline-stilar,
    eftersom Outlook stryker <style>.

Sparade utkast ligger i `_bevakning/<profil>/nyhetsbrev/<id>.json`. De raderas inte:
ett utskickat nyhetsbrev kan vara en allmän handling.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from . import adresser
from . import bevakning, bevakning_analys as analys, bevakning_tjanst as tj
from .config import settings

MODELL = adresser.OPPEN_MODELL          # FORMAI_OPEN_MODEL (standard GPT-5.5, pilotbeslut 2026-09-30)
DAGAR = (7, 14, 30)
TONER = {"saklig": "Saklig och kortfattad, som ett internt nyhetsbrev från en förvaltning.",
         "lattsam": "Lättsam och inbjudande, men korrekt — som en personlig spaning till kollegor.",
         "ledning": "Stram och beslutsorienterad, för en ledningsgrupp: vad betyder det för oss?"}
MAX_PUFFAR = 10

_PROMPT = adresser.fyll("""Du är redaktör för ett internt nyhetsbrev i [[ORG_NAMN]].
BEVAKNING: {namn}. {vem}
MÅLGRUPP: {malgrupp}
TON: {ton}
PERIOD: {fran} – {till}. DAGENS DATUM: {idag}.

Underlaget är periodens träffar i bevakningen, numrerade: källa, datum, rubrik och ibland ett utdrag.
Gör så här: notera först för dig själv vad posterna faktiskt säger. Välj SEDAN det som är mest
värdefullt för målgruppen och skriv:
- en rubrik för nyhetsbrevet och en ingress (2–3 meningar) om periodens viktigaste
- REDAKTÖRENS VAL: den enskilt viktigaste posten, med en lite längre text (3–4 meningar)
- {antal} PUFFAR: korta texter (1–3 meningar) som får läsaren att vilja klicka
- en kort avslutning (en mening)
Varje puff och redaktörens val bygger på EN post — ange dess nummer i "n". Använd varje post högst
en gång. Hitta inte på fakta, siffror, citat eller länkar: skriv bara det som står i posten. Är
underlaget tunt, skriv färre puffar hellre än att fylla ut.{beslut}

Svara ENBART med JSON, ingen text före eller efter:
{{"rubrik":"","ingress":"","val":{{"n":1,"rubrik":"","text":""}},"puffar":[{{"n":2,"rubrik":"","text":""}}],"avslutning":""}}""")


def _nu() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _katalog(pid: str) -> str:
    return os.path.join(settings.projects_dir, "_bevakning", pid, "nyhetsbrev")


def _beslut_i_perioden(pid: str, fran: date, till: date) -> list[dict]:
    f, t = fran.isoformat(), till.isoformat()
    return [{"rubrik": b["rubrik"][:200], "beslut": b["beslut"], "motivering": (b.get("motivering") or "")[:300]}
            for b in analys.alla_beslut(pid) if f <= (b.get("tid") or "")[:10] <= t][:8]


def _puff(o, underlag: list[dict], anvanda: set[int]) -> dict | None:
    """Modellens puff → en puff med länk och källa ur UNDERLAGET (aldrig modellens)."""
    if not isinstance(o, dict):
        return None
    try:
        n = int(o.get("n"))
    except (TypeError, ValueError):
        return None
    if not 1 <= n <= len(underlag) or n in anvanda or not str(o.get("rubrik") or "").strip():
        return None
    anvanda.add(n)
    u = underlag[n - 1]
    return {"n": n, "rubrik": str(o["rubrik"]).strip()[:200], "text": str(o.get("text") or "").strip()[:1200],
            "lank": bevakning.saker_lank(u.get("lank")), "kalla": u.get("kalla") or "",
            "publicerad": u.get("publicerad") or u.get("datum") or "",
            "originaltitel": u.get("originaltitel") or u.get("titel") or ""}


def utkast(profil: dict, dagar: int = 14, malgrupp: str = "", ton: str = "saklig", antal: int = 5,
           med_beslut: bool = True, *, anropa: Callable | None = None, idag: date | None = None) -> dict:
    """Ett nyhetsbrevsutkast för perioden. Kastar ValueError (inget underlag, personuppgift)
    och RuntimeError (oläsligt svar) med begripliga besked."""
    anropa = anropa or bevakning.anropa_gateway
    idag = idag or date.today()
    dagar = dagar if dagar in DAGAR else 14
    ton = ton if ton in TONER else "saklig"
    antal = max(1, min(int(antal or 5), 8))
    malgrupp = (malgrupp or "").strip()[:200] or "medarbetare som vill hålla sig uppdaterade"
    tj.krav_oppen(malgrupp)
    pid = profil["id"]
    fran, till = idag - timedelta(days=dagar - 1), idag
    underlag = analys.underlag(pid, fran, till)
    if not underlag:
        raise ValueError(f"Inga träffar de senaste {dagar} dagarna — det finns inget att skriva om än.")
    beslut = _beslut_i_perioden(pid, fran, till) if med_beslut else []
    beslut_text = ("\n\nBESLUT SOM FATTATS I PERIODEN (nämn dem i ingressen om de hör ihop med en puff; "
                   "hitta inte på fler):\n" + "\n".join(f"- {b['rubrik']} → {b['beslut']}" for b in beslut)) if beslut else ""
    system = _PROMPT.format(namn=profil["namn"], vem=profil.get("beskrivning") or "", malgrupp=malgrupp,
                            ton=TONER[ton], fran=fran, till=till, idag=idag, antal=antal, beslut=beslut_text)
    lista = "\n".join(
        f"{i}. [{u['kalla']} · {u['publicerad'] or u['datum']}] {u['originaltitel'] or u['titel']}"
        + (f" — {u['text'][:300]}" if u.get("text") else (f" — {u['varfor']}" if u.get("varfor") else ""))
        for i, u in enumerate(underlag, 1))
    svar, _ = anropa(MODELL, system, "Underlag:\n" + lista, 8000, "low")
    m = re.search(r"\{[\s\S]*\}", svar or "")
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise RuntimeError("Utkastet gick inte att läsa ut (tomt eller trasigt svar från AI:n). Försök igen.")
    anvanda: set[int] = set()
    val = _puff(data.get("val"), underlag, anvanda)
    puffar = [p for p in (_puff(o, underlag, anvanda) for o in (data.get("puffar") or [])[:antal]) if p]
    if not val and not puffar:
        raise RuntimeError("AI:n hittade inget att skriva om i underlaget. Pröva en längre period.")
    return {"id": None, "profil": pid, "profilnamn": profil["namn"], "fran": fran.isoformat(),
            "till": till.isoformat(), "malgrupp": malgrupp, "ton": ton, "modell": MODELL, "skapad": _nu(),
            "rubrik": str(data.get("rubrik") or profil["namn"]).strip()[:200],
            "ingress": str(data.get("ingress") or "").strip()[:1500], "val": val, "puffar": puffar,
            "beslut": beslut, "avslutning": str(data.get("avslutning") or "").strip()[:500],
            "underlag": len(underlag)}


# ---- Det som kommer tillbaka från sidan ----------------------------------------------

def rensa(brev: dict) -> dict:
    """Ett (redigerat) utkast från sidan → ett utkast vi litar på. Längder kapas, länkar
    måste vara http(s), och ingen fritext får innehålla personuppgifter."""
    if not isinstance(brev, dict):
        raise ValueError("Utkastet saknas.")

    def puff(o) -> dict | None:
        if not isinstance(o, dict) or not str(o.get("rubrik") or "").strip():
            return None
        return {"n": o.get("n") if isinstance(o.get("n"), int) else None,
                "rubrik": str(o["rubrik"]).strip()[:200], "text": str(o.get("text") or "").strip()[:1200],
                "lank": bevakning.saker_lank(o.get("lank")), "kalla": str(o.get("kalla") or "")[:80],
                "publicerad": str(o.get("publicerad") or "")[:10],
                "originaltitel": str(o.get("originaltitel") or "")[:200]}

    ut = {"id": brev.get("id") if re.match(r"^[0-9T]{15}$", str(brev.get("id") or "")) else None,
          "profil": str(brev.get("profil") or ""), "profilnamn": str(brev.get("profilnamn") or "")[:80],
          "fran": str(brev.get("fran") or "")[:10], "till": str(brev.get("till") or "")[:10],
          "malgrupp": str(brev.get("malgrupp") or "")[:200], "ton": str(brev.get("ton") or "")[:20],
          "modell": str(brev.get("modell") or MODELL)[:40], "skapad": str(brev.get("skapad") or _nu())[:40],
          "rubrik": str(brev.get("rubrik") or "").strip()[:200] or "Nyhetsbrev",
          "ingress": str(brev.get("ingress") or "").strip()[:1500],
          "val": puff(brev.get("val")),
          "puffar": [p for p in (puff(o) for o in (brev.get("puffar") or [])[:MAX_PUFFAR]) if p],
          "beslut": [{"rubrik": str(b.get("rubrik") or "")[:200], "beslut": str(b.get("beslut") or "")[:10],
                      "motivering": str(b.get("motivering") or "")[:300]}
                     for b in (brev.get("beslut") or [])[:8] if isinstance(b, dict)],
          "avslutning": str(brev.get("avslutning") or "").strip()[:500],
          "underlag": int(brev.get("underlag") or 0) if str(brev.get("underlag") or "0").isdigit() else 0}
    texter = [ut["rubrik"], ut["ingress"], ut["avslutning"]]
    for p in ([ut["val"]] if ut["val"] else []) + ut["puffar"]:
        texter += [p["rubrik"], p["text"]]
    tj.krav_oppen(*texter)
    return ut


# ---- HTML och text --------------------------------------------------------------------

BESLUTNAMN = {"agera": "Vi agerar", "bevaka": "Vi bevakar vidare", "ingen": "Ingen åtgärd"}


def rendera(brev: dict) -> dict:
    """{amne, html, text}. HTML för Outlook/SharePoint: inline-stilar, inga bilder, inga skript."""
    esc = bevakning.esc

    def kalla(p: dict) -> str:
        delar = [x for x in (p.get("kalla"), p.get("publicerad")) if x]
        return " · ".join(delar)

    def las_mer(p: dict) -> str:
        return (f'<a href="{esc(p["lank"])}" style="color:#0b5c5c;font-weight:600;text-decoration:none;">'
                'Läs mer &rarr;</a>' if p.get("lank") else "")

    html = ['<div style="max-width:640px;margin:0 auto;font-family:Segoe UI,Roboto,Helvetica,Arial,sans-serif;'
            'color:#1a1a1a;line-height:1.55;">',
            f'<h1 style="font-size:24px;line-height:1.25;color:#0b5c5c;margin:0 0 8px;">{esc(brev["rubrik"])}</h1>']
    text = [brev["rubrik"], "=" * min(len(brev["rubrik"]), 60), ""]
    if brev.get("ingress"):
        html.append(f'<p style="font-size:16px;margin:0 0 20px;">{esc(brev["ingress"])}</p>')
        text += [brev["ingress"], ""]
    if brev.get("val"):
        v = brev["val"]
        html.append('<div style="background:#eef6f6;border-left:4px solid #0b5c5c;border-radius:6px;'
                    'padding:14px 16px;margin:0 0 22px;">'
                    '<div style="font-size:12px;font-weight:700;letter-spacing:.06em;color:#0b5c5c;'
                    'text-transform:uppercase;margin:0 0 4px;">Redaktörens val</div>'
                    f'<div style="font-size:18px;font-weight:600;margin:0 0 6px;">{esc(v["rubrik"])}</div>'
                    f'<p style="font-size:15px;margin:0 0 8px;">{esc(v["text"])}</p>'
                    f'<div style="font-size:12px;color:#5a6570;margin:0 0 6px;">{esc(kalla(v))}</div>'
                    f'{las_mer(v)}</div>')
        text += ["REDAKTÖRENS VAL: " + v["rubrik"], v["text"], f"{kalla(v)} {v.get('lank', '')}".strip(), ""]
    for p in brev.get("puffar", []):
        html.append('<div style="border-top:1px solid #e3e5e8;padding:14px 0;">'
                    f'<div style="font-size:16px;font-weight:600;margin:0 0 4px;">{esc(p["rubrik"])}</div>'
                    f'<p style="font-size:14px;margin:0 0 6px;color:#3a4450;">{esc(p["text"])}</p>'
                    f'<div style="font-size:12px;color:#5a6570;">{esc(kalla(p))}'
                    + (" &nbsp;·&nbsp; " + las_mer(p) if p.get("lank") else "") + '</div></div>')
        text += ["• " + p["rubrik"], "  " + p["text"], f"  {kalla(p)} {p.get('lank', '')}".rstrip(), ""]
    if brev.get("beslut"):
        rader = "".join(f'<li style="margin:0 0 4px;"><b>{esc(BESLUTNAMN.get(b["beslut"], b["beslut"]))}:</b> '
                        f'{esc(b["rubrik"])}</li>' for b in brev["beslut"])
        html.append('<div style="border-top:1px solid #e3e5e8;padding:14px 0;"><div style="font-size:16px;'
                    f'font-weight:600;margin:0 0 6px;">Vad vi har beslutat</div><ul style="font-size:14px;'
                    f'padding-left:18px;margin:0;">{rader}</ul></div>')
        text += ["VAD VI HAR BESLUTAT"] + [f"- {BESLUTNAMN.get(b['beslut'], b['beslut'])}: {b['rubrik']}"
                                           for b in brev["beslut"]] + [""]
    if brev.get("avslutning"):
        html.append(f'<p style="font-size:15px;margin:18px 0 0;">{esc(brev["avslutning"])}</p>')
        text += [brev["avslutning"], ""]
    html.append('<p style="font-size:11px;color:#8a929b;margin:24px 0 0;">Sammanställt med stöd av AI ur '
                f'omvärldsbevakningen {esc(brev.get("profilnamn") or "")} '
                f'({esc(brev.get("fran") or "")} – {esc(brev.get("till") or "")}). Granskat av redaktören.</p></div>')
    text.append(f"Sammanställt med stöd av AI ur omvärldsbevakningen {brev.get('profilnamn', '')}. Granskat av redaktören.")
    return {"amne": brev["rubrik"], "html": "".join(html), "text": "\n".join(text)}


# ---- Sparade utkast ------------------------------------------------------------------------

def spara(pid: str, brev: dict, av: str) -> dict:
    """Spara (eller skriv över ett eget sparat) utkast. Id = tidsstämpel."""
    brev = rensa(brev) | {"profil": pid, "sparad_av": av, "sparad": _nu()}
    if not brev["id"] or not las(pid, brev["id"]):
        brev["id"] = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    bevakning._skriv_json(os.path.join(_katalog(pid), f"{brev['id']}.json"), brev)
    return brev


def las(pid: str, bid: str) -> dict | None:
    if not re.match(r"^[0-9T]{15}$", bid or ""):
        return None
    try:
        with open(os.path.join(_katalog(pid), f"{bid}.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def lista(pid: str) -> list[dict]:
    k = _katalog(pid)
    if not os.path.isdir(k):
        return []
    ut = []
    for namn in sorted(os.listdir(k), reverse=True):
        b = las(pid, namn[:-5]) if namn.endswith(".json") else None
        if b:
            ut.append({"id": b["id"], "rubrik": b["rubrik"], "fran": b["fran"], "till": b["till"],
                       "puffar": len(b["puffar"]) + bool(b.get("val")), "sparad": b.get("sparad", ""),
                       "sparad_av": b.get("sparad_av", "")})
    return ut
