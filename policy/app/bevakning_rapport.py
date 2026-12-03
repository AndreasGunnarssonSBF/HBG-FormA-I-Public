"""Ledningsrapporten — vad omvärldsbevakningen faktiskt ledde till, i siffror.

Radar Group levererar månadsrapporter; Epigram visar "insikter". Det de inte kan visa
är det enda en ledning egentligen frågar efter: **ledde bevakningen till beslut, och
följdes besluten upp?** Det kan vi, eftersom cykeln (Fas 3) sparar varje beslut med
ansvarig, uppföljningsdatum och historik.

Rapporten är REN STATISTIK — ingen modell. Siffror som en modell har skrivit går inte
att lita på i en ledningsrapport, och de här finns redan på disk. Det gör den också
gratis att ta fram så ofta någon vill.

Tre delar:
  * Bevakningen: bedömda poster, träffar, andel, 👍/👎, vilka källor som bidrog — och
    vilka som inte gav en enda träff (kandidater att byta ut).
  * Analys och beslut: analyser i perioden, punkter, hur många som fått beslut, fördelning
    agera/bevaka/ingen, hur många som blev behov, ledtid från analys till beslut.
  * Uppföljning (läget NU, oavsett period): beslut att agera som är försenade, på väg,
    och uppföljda — det är här en bevakning visar om den används eller bara läses.

Den 1:a varje månad mejlas förra månadens rapport till ägare och medägare (en per person,
alla deras bevakningar i samma mejl), bara för bevakningar som hade någon aktivitet.
"""
from __future__ import annotations

import csv
import io
import json
import os
from collections import Counter
from datetime import date, timedelta
from statistics import median
from typing import Callable

from . import bevakning, bevakning_analys as analys, mail
from .config import settings
from . import adresser

PERIODER = {"forra_manaden": "Förra månaden", "forra_kvartalet": "Förra kvartalet",
            "i_ar": "Hittills i år", "30_dagar": "Senaste 30 dagarna"}
SIDA = f"{adresser.SKAPA}/bevakning#ledningsrapport"
# En källa döms ("utan en enda träff — byt ut?") först efter så här många körningar i
# perioden. Första skarpa rapporten (2026-10-01, EN körning) pekade ut 16 av 19 källor.
MIN_KORNINGAR_FOR_KALLDOM = 5


def period(typ: str, idag: date) -> tuple[str, date, date]:
    """(namn, från, till) — till är inklusive."""
    if typ == "forra_kvartalet":
        q = (idag.month - 1) // 3                      # innevarande kvartal 0–3
        ar, q = (idag.year - 1, 3) if q == 0 else (idag.year, q - 1)
        fran = date(ar, 3 * q + 1, 1)
        nasta = date(ar + 1, 1, 1) if q == 3 else date(ar, 3 * q + 4, 1)
        till = nasta - timedelta(days=1)
        return f"Kvartal {q + 1} {ar}", fran, till
    if typ == "i_ar":
        return f"{idag.year} hittills", date(idag.year, 1, 1), idag
    if typ == "30_dagar":
        return "Senaste 30 dagarna", idag - timedelta(days=29), idag
    till = idag.replace(day=1) - timedelta(days=1)       # forra_manaden (standard)
    return f"{till:%Y-%m}", till.replace(day=1), till


def _dag(tid: str) -> str:
    return (tid or "")[:10]


def statistik(profil: dict, fran: date, till: date, idag: date | None = None) -> dict:
    """En bevaknings siffror för perioden. Uppföljningsläget gäller i dag."""
    idag = idag or date.today()
    pid = profil["id"]
    f, t = fran.isoformat(), till.isoformat()
    rader = [r for r in bevakning.las_traffar(pid, (idag - fran).days + 1, idag) if f <= r["datum"] <= t]
    traffar = [r for r in rader if r["status"] == "traff"]
    korningar = len({r["datum"] for r in rader})
    kallor_traff = Counter(r["kalla"] for r in traffar if r["kalla"])
    alla_kallor = [k["namn"] for k in profil.get("kallor", [])]

    cykler = [analys.las_cykel(pid, c["id"]) or {} for c in analys.lista_cykler(pid)]
    i_perioden = [c for c in cykler if f <= c.get("till", "") <= t]
    punkter = [p for c in i_perioden for p in c.get("punkter", [])]

    beslut, ledtider, andrade = [], [], 0
    agera_lista = []
    for c in cykler:
        for p in c.get("punkter", []):
            b = p.get("beslut")
            if not b:
                continue
            if f <= _dag(b.get("tid")) <= t:
                beslut.append(b)
                andrade += bool(p.get("historik"))
                try:
                    ledtider.append((date.fromisoformat(_dag(b["tid"])) - date.fromisoformat(_dag(c["skapad"]))).days)
                except (KeyError, ValueError):
                    pass
            if b.get("beslut") == "agera":
                upp = b.get("uppfoljd")
                if upp:
                    status = "uppfoljd"
                elif b.get("uppfoljning") and b["uppfoljning"] < idag.isoformat():
                    status = "forsenad"
                else:
                    status = "pagar"
                # Listan: allt som är öppet, plus det som följdes upp eller beslutades i perioden.
                if status != "uppfoljd" or f <= _dag(upp.get("tid")) <= t or f <= _dag(b.get("tid")) <= t:
                    agera_lista.append({"rubrik": p.get("rubrik", ""), "ansvarig": b.get("ansvarig", ""),
                                        "beslutat": _dag(b.get("tid")), "uppfoljning": b.get("uppfoljning", ""),
                                        "status": status, "behov": bool(b.get("behov_id")),
                                        "cykel": c.get("id", ""), "kommentar": (upp or {}).get("kommentar", "")})
    typer = Counter(b["beslut"] for b in beslut)
    agera_lista.sort(key=lambda a: ({"forsenad": 0, "pagar": 1, "uppfoljd": 2}[a["status"]], a["uppfoljning"]))
    return {
        "id": pid, "namn": profil["namn"], "agare": profil.get("agare", ""),
        "bevakning": {
            "korningar": korningar, "bedomda": len(rader), "traffar": len(traffar),
            "andel": round(100 * len(traffar) / len(rader)) if rader else 0,
            "tumme_upp": sum(1 for r in rader if r["betyg"] > 0),
            "tumme_ner": sum(1 for r in rader if r["betyg"] < 0),
            "kallor": [{"namn": n, "traffar": kallor_traff.get(n, 0)}
                       for n in sorted(alla_kallor, key=lambda n: -kallor_traff.get(n, 0))],
            "kallor_utan_traff": ([n for n in alla_kallor if not kallor_traff.get(n)]
                                  if korningar >= MIN_KORNINGAR_FOR_KALLDOM else []),
        },
        "analys": {
            "analyser": len(i_perioden), "punkter": len(punkter),
            "beslutade": sum(1 for p in punkter if p.get("beslut")),
            "mall": (profil.get("analys") or {}).get("mall", ""),
        },
        "beslut": {
            "totalt": len(beslut), "agera": typer.get("agera", 0), "bevaka": typer.get("bevaka", 0),
            "ingen": typer.get("ingen", 0), "till_behov": sum(1 for b in beslut if b.get("behov_id")),
            "andrade": andrade, "ledtid_median_dagar": median(ledtider) if ledtider else None,
        },
        "uppfoljning": {
            "forsenade": sum(1 for a in agera_lista if a["status"] == "forsenad"),
            "pagar": sum(1 for a in agera_lista if a["status"] == "pagar"),
            "uppfoljda": sum(1 for a in agera_lista if a["status"] == "uppfoljd"),
            "lista": agera_lista[:50],
        },
    }


def _summa(stats: list[dict]) -> dict:
    def s(del_, nyckel):
        return sum(x[del_][nyckel] for x in stats)
    bedomda, traffar = s("bevakning", "bedomda"), s("bevakning", "traffar")
    ledtider = [x["beslut"]["ledtid_median_dagar"] for x in stats if x["beslut"]["ledtid_median_dagar"] is not None]
    return {"bevakningar": len(stats), "bedomda": bedomda, "traffar": traffar,
            "andel": round(100 * traffar / bedomda) if bedomda else 0,
            "analyser": s("analys", "analyser"), "punkter": s("analys", "punkter"),
            "beslutade": s("analys", "beslutade"),
            **{k: s("beslut", k) for k in ("totalt", "agera", "bevaka", "ingen", "till_behov")},
            "ledtid_median_dagar": median(ledtider) if ledtider else None,
            **{k: s("uppfoljning", k) for k in ("forsenade", "pagar", "uppfoljda")}}


def rapport(profiler: list[dict], typ: str = "forra_manaden", idag: date | None = None) -> dict:
    idag = idag or date.today()
    typ = typ if typ in PERIODER else "forra_manaden"
    namn, fran, till = period(typ, idag)
    stats = [statistik(p, fran, till, idag) for p in profiler]
    return {"period": {"typ": typ, "namn": namn, "fran": fran.isoformat(), "till": till.isoformat(),
                       "uppfoljning_per": idag.isoformat()},
            "totalt": _summa(stats), "profiler": stats}


def aktiv(stat: dict) -> bool:
    """Hände något alls? Annars mejlas ingen rapport om just den bevakningen."""
    return bool(stat["bevakning"]["bedomda"] or stat["beslut"]["totalt"] or stat["analys"]["analyser"]
                or stat["uppfoljning"]["forsenade"] or stat["uppfoljning"]["pagar"])


# ---- Export ---------------------------------------------------------------------------------

def csv_text(rap: dict) -> str:
    """En rad per bevakning. Semikolon och BOM — öppnas rätt i svenskt Excel."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Period", "Bevakning", "Ägare", "Bedömda poster", "Träffar", "Andel träffar %",
                "Analyser", "Punkter", "Punkter med beslut", "Beslut", "Agera", "Bevaka", "Ingen åtgärd",
                "Till behovsregistret", "Ledtid till beslut (median, dagar)",
                "Försenade uppföljningar", "Pågående", "Uppföljda", "Källor utan träff"])
    for s in rap["profiler"]:
        b, a, be, u = s["bevakning"], s["analys"], s["beslut"], s["uppfoljning"]
        w.writerow([rap["period"]["namn"], s["namn"], s["agare"], b["bedomda"], b["traffar"], b["andel"],
                    a["analyser"], a["punkter"], a["beslutade"], be["totalt"], be["agera"], be["bevaka"],
                    be["ingen"], be["till_behov"], "" if be["ledtid_median_dagar"] is None else be["ledtid_median_dagar"],
                    u["forsenade"], u["pagar"], u["uppfoljda"], ", ".join(b["kallor_utan_traff"])])
    return "﻿" + buf.getvalue()


STATUSNAMN = {"forsenad": "Försenad", "pagar": "Pågår", "uppfoljd": "Uppföljd"}


def mejl(rap: dict) -> dict:
    """Rapporten som mejl: {amne, text, html}. Inline-stilar (Outlook stryker <style>)."""
    esc = bevakning.esc
    per, t = rap["period"], rap["totalt"]
    nyckeltal = [("Träffar", f"{t['traffar']} av {t['bedomda']} ({t['andel']} %)"),
                 ("Analyser", str(t["analyser"])),
                 ("Beslut", f"{t['totalt']} — agera {t['agera']}, bevaka {t['bevaka']}, ingen åtgärd {t['ingen']}"),
                 ("Till behovsregistret", str(t["till_behov"])),
                 ("Ledtid till beslut", "–" if t["ledtid_median_dagar"] is None
                  else f"{t['ledtid_median_dagar']:g} dagar (median)".replace(".", ",")),
                 ("Uppföljningar", f"{t['forsenade']} försenade · {t['pagar']} pågår · {t['uppfoljda']} uppföljda")]
    text = [f"Ledningsrapport omvärldsbevakning — {per['namn']} ({per['fran']} – {per['till']})", ""]
    text += [f"{k}: {v}" for k, v in nyckeltal]
    rader_html = "".join(
        f'<tr><td style="padding:6px 10px;border-bottom:1px solid #e3e5e8;color:#5a6570;">{esc(k)}</td>'
        f'<td style="padding:6px 10px;border-bottom:1px solid #e3e5e8;font-weight:600;">{esc(v)}</td></tr>'
        for k, v in nyckeltal)
    delar = [f'<table style="border-collapse:collapse;width:100%;font-size:14px;margin:0 0 18px;">{rader_html}</table>']
    for s in rap["profiler"]:
        b, be, u = s["bevakning"], s["beslut"], s["uppfoljning"]
        rad = (f"{s['namn']}: {b['traffar']} träffar · {be['totalt']} beslut (agera {be['agera']}) · "
               f"{u['forsenade']} försenade uppföljningar")
        text += ["", rad] + [f"  - [{STATUSNAMN[a['status']]}] {a['rubrik']} — {a['ansvarig']}, {a['uppfoljning']}"
                             for a in u["lista"] if a["status"] != "uppfoljd"]
        if b["kallor_utan_traff"]:
            text.append(f"  Källor utan träff: {', '.join(b['kallor_utan_traff'])}")
        lista = "".join(
            f'<li style="margin:0 0 4px;"><b style="color:{"#a33" if a["status"] == "forsenad" else "#0b5c5c"};">'
            f'{esc(STATUSNAMN[a["status"]])}</b> · {esc(a["rubrik"])} — {esc(a["ansvarig"])}, {esc(a["uppfoljning"])}</li>'
            for a in u["lista"] if a["status"] != "uppfoljd")
        delar.append(
            '<div style="border:1px solid #e3e5e8;border-radius:10px;padding:14px;margin:0 0 12px;">'
            f'<div style="font-size:16px;font-weight:600;margin:0 0 6px;">{esc(s["namn"])}</div>'
            f'<div style="font-size:13px;color:#5a6570;">{esc(rad.split(": ", 1)[1])}</div>'
            + (f'<ul style="font-size:13px;padding-left:18px;margin:8px 0 0;">{lista}</ul>' if lista else "")
            + (f'<div style="font-size:12px;color:#8a929b;margin:8px 0 0;">Källor utan träff: '
               f'{esc(", ".join(b["kallor_utan_traff"]))}</div>' if b["kallor_utan_traff"] else "")
            + '</div>')
    text += ["", f"Hela rapporten: {SIDA}", "—", "FormA(I) · omvärldsbevakning"]
    delar.append(f'<a href="{esc(SIDA)}" style="display:inline-block;padding:10px 16px;background:#0b5c5c;'
                 'color:#fff;text-decoration:none;border-radius:6px;font-weight:600;">Öppna rapporten &rarr;</a>')
    sida = bevakning._sida({"namn": "ledningsrapport", "id": "—"}, esc(f"Ledningsrapport: {per['namn']}"),
                           esc(f"{per['fran']} – {per['till']} · {t['bevakningar']} bevakningar · "
                               f"uppföljningsläget per {per['uppfoljning_per']}"), "".join(delar))
    return {"amne": f"Omvärldsbevakning – ledningsrapport {per['namn']}", "text": "\n".join(text), "html": sida}


# ---- Månadsutskicket ----------------------------------------------------------------------

def _skickade_vag(nyckel: str) -> str:
    return os.path.join(settings.projects_dir, "_bevakning", "rapporter", f"{nyckel}.json")


def manadsutskick(profiler: list[dict], idag: date, *, mejla: Callable | None = None,
                  torr: bool = False) -> list[dict]:
    """Den 1:a: förra månadens rapport till varje ägare/medägare, EN per person med alla
    deras aktiva bevakningar. Idempotent — den som redan fått månadens rapport får den inte igen."""
    if idag.day != 1:
        return []
    mejla = mejla or (lambda till, amne, text, html=None: mail.skicka(till, amne, text, html=html))
    namn, fran, till = period("forra_manaden", idag)
    stats = {p["id"]: statistik(p, fran, till, idag) for p in profiler if p["aktiv"]}
    per_person: dict[str, list[dict]] = {}
    for p in profiler:
        if p["id"] in stats and aktiv(stats[p["id"]]):
            for adr in [p["agare"], *p.get("medagare", [])]:
                per_person.setdefault(adr.lower(), []).append(stats[p["id"]])
    vag = _skickade_vag(namn)
    try:
        with open(vag, encoding="utf-8") as fh:
            skickade = set(json.load(fh))
    except (OSError, ValueError):
        skickade = set()
    ut = []
    for adr, lista in sorted(per_person.items()):
        if adr in skickade:
            continue
        rap = {"period": {"typ": "forra_manaden", "namn": namn, "fran": fran.isoformat(), "till": till.isoformat(),
                          "uppfoljning_per": idag.isoformat()}, "totalt": _summa(lista), "profiler": lista}
        rad = {"till": adr, "bevakningar": [s["id"] for s in lista]}
        if not torr:
            brev = mejl(rap)
            ok, notis = mejla(adr, brev["amne"], brev["text"], html=brev["html"])
            rad.update(ok=ok, notis=notis)
            if ok:
                skickade.add(adr)
                bevakning._skriv_json(vag, sorted(skickade))
        ut.append(rad)
    return ut
