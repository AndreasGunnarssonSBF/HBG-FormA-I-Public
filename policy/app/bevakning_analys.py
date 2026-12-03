"""Omvärldsbevakningens analys och beslut (Fas 3) — det som gör flödet till en CYKEL.

    Bevakning → Urval → ANALYS → BESLUT → (återkoppling in i nästa analys)

En CYKEL är en period (en vecka eller en månad) för en profil. När perioden är slut
sammanfattas periodens träffar enligt profilens analysmall till några få PUNKTER. Ägaren
tar ställning till varje punkt: agera, bevaka vidare eller ingen åtgärd — med motivering,
ansvarig och, för "agera", ett uppföljningsdatum. "Agera" kan läggas i behovsregistret,
så att omvärldsbevakningen matar organisationens innovationsportfölj i stället för att sluta i
en inkorg. Uppföljningen påminns om per mejl när datumet kommer.

Fyra saker bär utformningen:

* **Beslut fattas på källan, inte på sammanfattningen.** Beslutsvyn visar varje punkts
  originalposter (rubrik, källa, datum, textutdrag, länk). LTH-examensarbetet om just
  Exempelbys omvärldsbevakning: 94 % rätt beslut på fulltext, 74–82 % på sammanfattning.
* **Tidigare beslut följer med in i nästa analys**, så att den kan säga "det här rör
  beslutet om X" i stället för att presentera samma sak som nytt varje vecka.
* **Ingenting raderas.** Analyser och beslut kan vara allmänna handlingar när de används
  i verksamheten (ska stämmas av med registrator/dataskydd). Beslutsloggen går att
  exportera som CSV för diarieföring. Ett beslut kan ändras — tidigare version sparas.
* **Öppen del.** Underlaget är öppna källor, analysen körs på den öppna modellen.
  Fritext i beslut (motivering) kontrolleras mot personuppgifter som allt annat.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from . import bevakning, mail
from .config import settings
from . import adresser

MODELL = adresser.OPPEN_MODELL          # FORMAI_OPEN_MODEL (standard GPT-5.5, pilotbeslut 2026-09-30)
MAX_UNDERLAG = 60                     # poster in i en analys — de mest relevanta först
BESLUT = ("agera", "bevaka", "ingen")
SIDA = f"{adresser.SKAPA}/bevakning"
PAMINN_VAR_DAG = 7                    # påminn igen efter en vecka om det fortfarande är öppet
MAX_PAMINNELSER = 3

MALLTEXT = {
    "trendsyntes": ("Trendsyntes",
                    "Identifiera 3–6 MÖNSTER eller trender i periodens underlag. Säg för varje om "
                    "det är en stark signal (flera oberoende källor) eller en svag signal (en källa, "
                    "tidigt tecken)."),
    "signalkort": ("Signalkort",
                   "Ta ut de 3–8 viktigaste ENSKILDA signalerna. En punkt per signal: vad hände, "
                   "varför spelar det roll för oss."),
    "pestel": ("PESTEL",
               "Ordna underlaget efter PESTEL. Börja varje rubrik med faktorn: 'Politisk:', "
               "'Ekonomisk:', 'Social:', 'Teknisk:', 'Miljö:' eller 'Legal:'. Ta bara med "
               "faktorer som underlaget faktiskt säger något om."),
    "swot": ("SWOT",
             adresser.fyll("Ordna underlaget som SWOT för [[ORG_NAMN]]. Börja varje rubrik med 'Styrka:', "
             "'Svaghet:', 'Möjlighet:' eller 'Hot:'. Möjligheter och hot kommer från omvärlden; "
             "styrkor och svagheter bara om underlaget säger något om organisationen.")),
    "konsekvens": ("Konsekvensanalys",
                   "Beskriv 3–6 KONSEKVENSER för organisationens verksamheter: vad händer, vilken verksamhet "
                   "påverkas, och är det en risk eller en möjlighet."),
    # Framsyn (GR:s framsynsteam arbetar så; planen §7). Scenarier kräver drivkrafter och
    # osäkerheter — annars blir det gissningar. Därför måste varje scenario peka på källor.
    "framsyn": ("Framsyn",
                "Arbeta i två steg. 1) Ta ut 2–3 DRIVKRAFTER som underlaget visar och 1–2 "
                "OSÄKERHETER (det som kan gå åt olika håll). 2) Skissa 2–3 möjliga SCENARIER "
                "3–5 år fram som följer av dem. Börja varje rubrik med 'Drivkraft:', "
                "'Osäkerhet:' eller 'Scenario:'. Ett scenario är en möjlighet, inte en prognos — "
                "skriv det så, och säg vilka signaler som skulle visa att det håller på att hända."),
    # Aktörsanalys (Epigram säljer det som tjänst). Vilka rör sig, åt vilket håll?
    "aktorer": ("Aktörsanalys",
                "Ta ut de 3–8 AKTÖRER som underlaget säger mest om: myndigheter, kommuner, "
                "regioner, leverantörer, forskningsmiljöer, nätverk. Rubrik = aktörens namn. "
                "Skriv vad aktören gör eller signalerar, åt vilket håll den rör sig, och vad det "
                "betyder för organisationen (samarbete, beroende, konkurrens, förebild). Bara "
                "organisationer — aldrig enskilda privatpersoner."),
    "egen": ("Egen analys", ""),
}

_PROMPT = adresser.fyll("""Du gör omvärldsanalys åt {vem} i [[ORG_NAMN]].
ANALYSMALL: {mallnamn}. {malltext}
BEVAKNINGSFRÅGOR:
{fragor}

PERIOD: {fran} – {till}. DAGENS DATUM: {idag}.

Underlaget är periodens träffar, numrerade: rubrik, källa, publiceringsdatum, varför de
bedömdes relevanta, och ibland ett textutdrag. Gör så här: notera först för dig själv vad
posterna faktiskt säger — bara det som står där. Skriv SEDAN analysen. Hitta inte på fakta,
siffror eller slutsatser. Hänvisa till posterna med deras nummer. Räcker underlaget inte för
en slutsats: säg det hellre än att fylla i.
{tidigare}
Svara ENBART med JSON, ingen text före eller efter:
{{"sammanfattning":"3–5 meningar om perioden","punkter":[{{"rubrik":"","text":"2–4 meningar","kallor":[1,2],"forslag":"föreslagen åtgärd, eller 'bevaka vidare'","koppling":"vilket tidigare beslut punkten rör, eller tom sträng"}}],"saknas":"vad underlaget inte räcker till"}}
Högst 8 punkter. Finns inget att analysera: säg det i sammanfattningen och lämna punkter tom.""")


def _nu() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---- Perioder ----------------------------------------------------------------------

def period_for(cykel: str, idag: date) -> tuple[str, date, date] | None:
    """Den cykel som SLUTADE i går, om i dag är dagen då den ska analyseras.

    veckovis: körs måndagar och gäller förra veckan (ISO-vecka), id '2026-W40'.
    manadsvis: körs den 1:a och gäller förra månaden, id '2026-09'.
    Annars None — det finns ingen cykel att stänga i dag."""
    if cykel == "veckovis" and idag.weekday() == 0:
        till = idag - timedelta(days=1)
        fran = till - timedelta(days=6)
        ar, vecka, _ = fran.isocalendar()
        return f"{ar}-W{vecka:02d}", fran, till
    if cykel == "manadsvis" and idag.day == 1:
        till = idag - timedelta(days=1)
        return f"{till:%Y-%m}", till.replace(day=1), till
    return None


def manuell_period(cykel: str, nu: datetime) -> tuple[str, date, date]:
    """'Gör analys nu': de senaste 7 eller 30 dagarna fram till i dag. Eget id per körning,
    så att en manuell analys aldrig skriver över en cykel som redan har beslut."""
    dagar = 30 if cykel == "manadsvis" else 7
    till = nu.date()
    return f"{till.isoformat()}-manuell-{nu:%H%M%S}", till - timedelta(days=dagar - 1), till


# ---- Lagring -------------------------------------------------------------------------

def _katalog(pid: str) -> str:
    return os.path.join(settings.projects_dir, "_bevakning", pid, "cykler")


def las_cykel(pid: str, cid: str) -> dict | None:
    if not re.match(r"^[0-9A-Za-z_-]{4,40}$", cid or ""):
        return None
    try:
        with open(os.path.join(_katalog(pid), f"{cid}.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def spara_cykel(pid: str, cykel: dict) -> None:
    bevakning._skriv_json(os.path.join(_katalog(pid), f"{cykel['id']}.json"), cykel)


def lista_cykler(pid: str) -> list[dict]:
    """Nyast först, med antal punkter och hur många som har beslut."""
    k = _katalog(pid)
    if not os.path.isdir(k):
        return []
    ut = []
    for namn in os.listdir(k):
        if namn.endswith(".json"):
            c = las_cykel(pid, namn[:-5])
            if c:
                beslutade = sum(1 for p in c.get("punkter", []) if p.get("beslut"))
                ut.append({"id": c["id"], "fran": c["fran"], "till": c["till"], "mall": c["mall"],
                           "skapad": c["skapad"], "punkter": len(c.get("punkter", [])),
                           "beslutade": beslutade, "underlag": len(c.get("underlag", []))})
    return sorted(ut, key=lambda c: (c["till"], c["skapad"]), reverse=True)


def alla_beslut(pid: str) -> list[dict]:
    """Beslutsloggen: varje beslut i varje cykel, nyast först."""
    ut = []
    for c in lista_cykler(pid):
        cykel = las_cykel(pid, c["id"]) or {}
        for p in cykel.get("punkter", []):
            if p.get("beslut"):
                ut.append({"cykel": c["id"], "period": f"{c['fran']} – {c['till']}",
                           "punkt": p["id"], "rubrik": p["rubrik"], **p["beslut"]})
    return sorted(ut, key=lambda b: b.get("tid", ""), reverse=True)


# ---- Analysen --------------------------------------------------------------------------

def underlag(pid: str, fran: date, till: date) -> list[dict]:
    """Periodens träffar + det ägaren gett 👍 även om det låg under tröskeln. 👎 stryks.
    Mest relevanta först, högst MAX_UNDERLAG."""
    dagar = (date.today() - fran).days + 1
    rader = [r for r in bevakning.las_traffar(pid, max(dagar, 1))
             if fran.isoformat() <= r["datum"] <= till.isoformat()
             and r["betyg"] >= 0 and (r["status"] == "traff" or r["betyg"] > 0)]
    sett, ut = set(), []
    for r in sorted(rader, key=lambda r: (r["betyg"], r["relevans"] or 0), reverse=True):
        nyckel = r["lank"] or r["titel"]
        if nyckel and nyckel not in sett:
            sett.add(nyckel)
            ut.append(r)
    return ut[:MAX_UNDERLAG]


def _tidigare_beslut(pid: str, fore: str) -> str:
    """De senaste besluten (högst 10) som text till prompten — återkopplingen i cykeln."""
    rader = [b for b in alla_beslut(pid) if b["cykel"] != fore][:10]
    if not rader:
        return ""
    namn = {"agera": "AGERA", "bevaka": "BEVAKA VIDARE", "ingen": "INGEN ÅTGÄRD"}
    return ("\nTIDIGARE BESLUT (koppla nya signaler till dem när de hör ihop; presentera inte "
            "samma sak som nytt):\n" + "\n".join(
                f"- {b['period']}: \"{b['rubrik'][:120]}\" → {namn.get(b['beslut'], b['beslut'])}"
                + (f" ({b['motivering'][:120]})" if b.get("motivering") else "") for b in rader) + "\n")


def analysera(profil: dict, cid: str, fran: date, till: date, *,
              anropa: Callable = bevakning.anropa_gateway, idag: date | None = None) -> dict:
    """Gör analysen och returnera cykeln (osparad). Kastar RuntimeError om svaret inte
    går att läsa — en tom analys får aldrig se ut som "inget hände"."""
    pid = profil["id"]
    idag = idag or date.today()
    poster = underlag(pid, fran, till)
    an = profil.get("analys") or {"mall": "trendsyntes", "cykel": "veckovis"}
    mallnamn, malltext = MALLTEXT[an["mall"]]
    if an["mall"] == "egen":
        malltext = an.get("instruktion") or MALLTEXT["trendsyntes"][1]
    cykel = {"id": cid, "profil": pid, "fran": fran.isoformat(), "till": till.isoformat(),
             "mall": an["mall"], "skapad": _nu(), "modell": MODELL, "sammanfattning": "",
             "saknas": "", "punkter": [],
             "underlag": [{"n": i, **{k: r.get(k, "") for k in
                                      ("titel", "originaltitel", "lank", "kalla", "publicerad", "datum",
                                       "relevans", "varfor", "text")}}
                          for i, r in enumerate(poster, 1)]}
    if not poster:
        cykel["sammanfattning"] = "Inga träffar under perioden — inget att analysera."
        return cykel
    fragor = "\n".join(f"{i}. {f}" for i, f in enumerate(profil.get("fragor") or [], 1)) or "(se analysmallen)"
    system = _PROMPT.format(vem=profil.get("beskrivning") or "en medarbetare", mallnamn=mallnamn,
                            malltext=malltext, fragor=fragor, fran=fran, till=till, idag=idag,
                            tidigare=_tidigare_beslut(pid, cid))
    lista = "\n".join(
        f"{u['n']}. [{u['kalla']} · {u['publicerad'] or u['datum']}] {u['originaltitel'] or u['titel']}"
        + (f" — Varför: {u['varfor']}" if u["varfor"] else "")
        + (f" — Utdrag: {u['text'][:300]}" if u["text"] else "")
        for u in cykel["underlag"])
    svar, _ = anropa(MODELL, system, "Underlag:\n" + lista, 8000, "low")
    m = re.search(r"\{[\s\S]*\}", svar or "")
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise RuntimeError("Analysen gick inte att läsa ut (tomt eller trasigt svar från AI:n).")
    cykel["sammanfattning"] = str(data.get("sammanfattning") or "")[:2000]
    cykel["saknas"] = str(data.get("saknas") or "")[:800]
    for i, p in enumerate((data.get("punkter") or [])[:8], 1):
        if not isinstance(p, dict) or not str(p.get("rubrik") or "").strip():
            continue
        kallor = [n for n in (p.get("kallor") or []) if isinstance(n, int) and 1 <= n <= len(poster)]
        cykel["punkter"].append({
            "id": f"p{i}", "rubrik": str(p["rubrik"])[:200], "text": str(p.get("text") or "")[:1500],
            "forslag": str(p.get("forslag") or "")[:400], "koppling": str(p.get("koppling") or "")[:300],
            "kallor": kallor, "beslut": None, "historik": []})
    return cykel


# ---- Beslut --------------------------------------------------------------------------

def satt_beslut(pid: str, cid: str, punkt: str, beslut: str, av: str, *, motivering: str = "",
                ansvarig: str = "", uppfoljning: str = "", till_behov: bool = False,
                omrade: str = "") -> dict:
    """Fatta (eller ändra) beslut om en punkt. Ett ändrat beslut skriver inte över det
    gamla — det flyttas till punktens historik. Kastar ValueError med begripligt besked."""
    from . import bevakning_tjanst as tj, needs
    cykel = las_cykel(pid, cid)
    if not cykel:
        raise KeyError(cid)
    p = next((x for x in cykel["punkter"] if x["id"] == punkt), None)
    if not p:
        raise KeyError(punkt)
    if beslut not in BESLUT:
        raise ValueError("Beslutet måste vara agera, bevaka eller ingen.")
    motivering = (motivering or "").strip()[:1000]
    tj.krav_oppen(motivering)
    ansvarig = (ansvarig or av).strip().lower()
    if not mail.mottagare_ok(ansvarig):
        raise ValueError(f"{ansvarig} är ingen giltig ansvarig (bara {', '.join(mail.TILLATNA_DOMANER)}).")
    if beslut == "agera":
        try:
            if date.fromisoformat(uppfoljning) < date.today():
                raise ValueError("Uppföljningsdatumet har redan varit.")
        except (TypeError, ValueError) as e:
            raise ValueError(str(e) if "redan" in str(e) else
                             "Ett beslut att agera behöver ett uppföljningsdatum (ÅÅÅÅ-MM-DD).") from e
    else:
        uppfoljning = uppfoljning if re.match(r"^\d{4}-\d{2}-\d{2}$", uppfoljning or "") else ""
    ny = {"beslut": beslut, "motivering": motivering, "ansvarig": ansvarig, "uppfoljning": uppfoljning,
          "beslutad_av": av, "tid": _nu(), "uppfoljd": None, "paminnelser": [],
          "behov_id": (p.get("beslut") or {}).get("behov_id")}
    if till_behov and beslut == "agera" and not ny["behov_id"]:
        kallrubriker = "; ".join(cykel["underlag"][n - 1]["titel"] for n in p["kallor"][:3])
        rec = needs.add(p["rubrik"], f"{p['text']}\n\nFrån omvärldsbevakningen ({cykel['fran']} – "
                        f"{cykel['till']}). Källor: {kallrubriker}.\nBeslut: {motivering}".strip(),
                        omrade=omrade[:100], agare=ansvarig, nyckelord=["omvärldsbevakning", pid])
        ny["behov_id"] = rec["id"]
    if p.get("beslut"):
        p["historik"].append(p["beslut"])
    p["beslut"] = ny
    spara_cykel(pid, cykel)
    return p


def markera_uppfoljd(pid: str, cid: str, punkt: str, av: str, kommentar: str = "") -> dict:
    from . import bevakning_tjanst as tj
    cykel = las_cykel(pid, cid)
    p = next((x for x in (cykel or {}).get("punkter", []) if x["id"] == punkt), None)
    if not p or not p.get("beslut"):
        raise KeyError(punkt)
    kommentar = (kommentar or "").strip()[:1000]
    tj.krav_oppen(kommentar)
    p["beslut"]["uppfoljd"] = {"av": av, "tid": _nu(), "kommentar": kommentar}
    spara_cykel(pid, cykel)
    return p


def beslutslogg_csv(pid: str) -> str:
    """För diarieföring/arkiv: en rad per beslut, semikolon (öppnas rätt i svenskt Excel)."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Beslutsdatum", "Period", "Punkt", "Beslut", "Motivering", "Ansvarig",
                "Uppföljning", "Uppföljd", "Beslutat av", "Behovs-id"])
    for b in alla_beslut(pid):
        w.writerow([b.get("tid", "")[:10], b["period"], b["rubrik"], b["beslut"], b.get("motivering", ""),
                    b.get("ansvarig", ""), b.get("uppfoljning", ""),
                    (b.get("uppfoljd") or {}).get("tid", "")[:10], b.get("beslutad_av", ""), b.get("behov_id") or ""])
    return "﻿" + buf.getvalue()


# ---- Utskick -----------------------------------------------------------------------------

def analysmejl(profil: dict, cykel: dict) -> dict:
    esc = bevakning.esc
    lank = f"{SIDA}#cykel={profil['id']}/{cykel['id']}"
    namn = MALLTEXT[cykel["mall"]][0]
    rader, kort = [], []
    for p in cykel["punkter"]:
        kallor = [cykel["underlag"][n - 1] for n in p["kallor"]]
        rader.append(f"## {p['rubrik']}\n{p['text']}\nFörslag: {p['forslag']}\n"
                     + "\n".join(f"- {k['originaltitel'] or k['titel']} ({k['lank']})" for k in kallor))
        kort.append('<div style="border:1px solid #e3e5e8;border-radius:10px;padding:14px;margin:0 0 12px;">'
                    f'<div style="font-size:16px;font-weight:600;margin:0 0 6px;">{esc(p["rubrik"])}</div>'
                    f'<div style="font-size:14px;line-height:1.5;color:#3a4450;">{esc(p["text"])}</div>'
                    + (f'<div style="font-size:13px;margin:8px 0 0;"><b>Förslag:</b> {esc(p["forslag"])}</div>'
                       if p["forslag"] else "")
                    + "".join(f'<div style="font-size:12px;margin:4px 0 0;">• '
                              + (f'<a href="{esc(bevakning.saker_lank(k["lank"]))}">' if bevakning.saker_lank(k["lank"]) else "")
                              + esc(k["originaltitel"] or k["titel"]) + ("</a>" if bevakning.saker_lank(k["lank"]) else "")
                              + "</div>" for k in kallor)
                    + "</div>")
    ingress = f"{namn} för {cykel['fran']} – {cykel['till']} · {len(cykel['underlag'])} träffar i underlaget"
    text = (f"{ingress}\n\n{cykel['sammanfattning']}\n\n" + "\n\n".join(rader)
            + f"\n\nTa ställning till punkterna: {lank}\n—\nFormA(I) · omvärldsbevakning · {profil['namn']}")
    knapp = (f'<a href="{esc(lank)}" style="display:inline-block;padding:10px 16px;background:#0b5c5c;'
             'color:#fff;text-decoration:none;border-radius:6px;font-weight:600;">Ta ställning &rarr;</a>')
    kropp = (f'<p style="font-size:15px;line-height:1.55;margin:0 0 16px;">{esc(cykel["sammanfattning"])}</p>'
             + "".join(kort) + knapp)
    return {"amne": f"{profil['namn']} – analys {cykel['fran']} – {cykel['till']}", "text": text,
            "html": bevakning._sida(profil, esc(f"{namn}: {len(cykel['punkter'])} punkter att ta ställning till"),
                                    esc(ingress), kropp)}


def paminnelsemejl(profil: dict, cykel: dict, p: dict) -> dict:
    esc = bevakning.esc
    b = p["beslut"]
    lank = f"{SIDA}#cykel={profil['id']}/{cykel['id']}"
    text = (f"Uppföljning av beslutet i {profil['namn']} ({cykel['fran']} – {cykel['till']}):\n\n"
            f"{p['rubrik']}\nBeslut: agera — {b.get('motivering') or '(ingen motivering)'}\n"
            f"Uppföljning: {b['uppfoljning']}\n\nMarkera som uppföljd eller ändra beslutet: {lank}")
    kropp = (f'<p style="font-size:15px;margin:0 0 10px;"><b>{esc(p["rubrik"])}</b></p>'
             f'<p style="font-size:14px;margin:0 0 10px;">Beslut: agera — {esc(b.get("motivering") or "(ingen motivering)")}</p>'
             f'<p style="font-size:14px;margin:0 0 16px;">Uppföljningsdatum: {esc(b["uppfoljning"])}</p>'
             f'<a href="{esc(lank)}" style="display:inline-block;padding:10px 16px;background:#0b5c5c;'
             'color:#fff;text-decoration:none;border-radius:6px;font-weight:600;">Följ upp &rarr;</a>')
    return {"amne": f"Följ upp: {p['rubrik'][:80]}", "text": text,
            "html": bevakning._sida(profil, "Dags att följa upp ett beslut", esc(profil["namn"]), kropp)}


# ---- Morgonkörningen ----------------------------------------------------------------------

def kor_cykler(profiler: list[dict], idag: date, *, anropa: Callable = bevakning.anropa_gateway,
               mejla: Callable | None = None, torr: bool = False, tvinga: str | None = None,
               teams: Callable | None = None) -> list[dict]:
    """Stäng de cykler som slutade i går (eller tvinga en manuell för profilen `tvinga`).
    Idempotent: en cykel som redan finns görs inte om. Returnerar en rapport per cykel."""
    mejla = mejla or (lambda till, amne, text, html=None: mail.skicka(till, amne, text, html=html))
    teams = teams or bevakning.skicka_teams
    ut = []
    for p in profiler:
        if not p.get("analys") or not (p["aktiv"] or tvinga == p["id"]):
            continue
        if tvinga == p["id"]:
            cid, fran, till = manuell_period(p["analys"]["cykel"], datetime.now())
        else:
            per = period_for(p["analys"]["cykel"], idag)
            if not per or las_cykel(p["id"], per[0]):
                continue
            cid, fran, till = per
        rap = {"profil": p["id"], "cykel": cid, "fran": fran.isoformat(), "till": till.isoformat()}
        try:
            cykel = analysera(p, cid, fran, till, anropa=anropa, idag=idag)
        except RuntimeError as e:
            rap["fel"] = str(e)
            ut.append(rap)
            continue
        rap.update({"punkter": len(cykel["punkter"]), "underlag": len(cykel["underlag"]), "leveranser": []})
        if not torr:
            spara_cykel(p["id"], cykel)
            if cykel["punkter"]:
                brev = analysmejl(p, cykel)
                for till_adr in [m for m in p["mottagare"] if bevakning.far_niva(p, m, "analys")]:
                    ok, notis = mejla(till_adr, brev["amne"], brev["text"], html=brev["html"])
                    rap["leveranser"].append({"till": till_adr, "ok": ok, "notis": notis})
                webhook = bevakning.teams_adress(p)
                if webhook:
                    ok, notis = teams(webhook, bevakning.teams_meddelande(
                        f"{p['namn']}: {MALLTEXT[cykel['mall']][0]} {cykel['fran']} – {cykel['till']}",
                        f"{cykel['sammanfattning'][:600]}\n\n{len(cykel['punkter'])} punkter att ta ställning till.",
                        f"{SIDA}#cykel={p['id']}/{cykel['id']}", "Ta ställning"))
                    rap["leveranser"].append({"till": "Teams", "ok": ok, "notis": notis})
        rap["cykel_data"] = cykel
        ut.append(rap)
    return ut


def paminn_uppfoljningar(profiler: list[dict], idag: date, *, mejla: Callable | None = None,
                         torr: bool = False) -> list[dict]:
    """Påminn ansvarig om beslut att AGERA vars uppföljningsdatum har kommit. En gång på
    dagen, sedan var sjunde dag, högst tre gånger — ett larm som tjatar slutar man läsa."""
    mejla = mejla or (lambda till, amne, text, html=None: mail.skicka(till, amne, text, html=html))
    ut = []
    for prof in profiler:
        for c in lista_cykler(prof["id"]):
            cykel = las_cykel(prof["id"], c["id"])
            andrad = False
            for p in cykel.get("punkter", []):
                b = p.get("beslut") or {}
                if b.get("beslut") != "agera" or b.get("uppfoljd") or not b.get("uppfoljning"):
                    continue
                if b["uppfoljning"] > idag.isoformat() or len(b.get("paminnelser", [])) >= MAX_PAMINNELSER:
                    continue
                senast = max(b.get("paminnelser") or [""])
                if senast and (idag - date.fromisoformat(senast)).days < PAMINN_VAR_DAG:
                    continue
                rad = {"profil": prof["id"], "cykel": c["id"], "punkt": p["id"], "till": b["ansvarig"]}
                if not torr:
                    brev = paminnelsemejl(prof, cykel, p)
                    ok, notis = mejla(b["ansvarig"], brev["amne"], brev["text"], html=brev["html"])
                    rad.update({"ok": ok, "notis": notis})
                    if ok:
                        b.setdefault("paminnelser", []).append(idag.isoformat())
                        andrad = True
                ut.append(rad)
            if andrad:
                spara_cykel(prof["id"], cykel)
    return ut
