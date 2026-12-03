"""Bevakningen som DATA för appar (./bevakning i en byggd app) + teman och trender (B8).

Varför: "kan jag visualisera mina bevakningar i en egen app?" (en pilotanvändare, 2026-11-18).
Allt fanns sparat (dagloggar, analyser, beslut) men bara sidan /bevakning kunde läsa det.
Nu läser en app samma data via app-sandbox → policy, med den INLOGGADES identitet.

Regler — och varför:
- **Datan följer den som tittar, inte appen.** En app som delas visar varje besökare
  bara de bevakningar hen själv äger eller är medägare i. Den som byggde appen kan alltså
  inte råka dela sina bevakningar genom att dela appen; vill teamet se samma bevakning
  lägger ägaren till dem som medägare (det finns redan).
- **Inte admin-allt.** På /bevakning ser en admin alla bevakningar (förvaltning). Här
  gäller bara ägare/medägare: en app är inget förvaltningsverktyg, och en admins app
  skulle annars visa andras bevakningar för en admin och inget för alla andra.
- **Bara läsning.** Att skapa, ändra, betygsätta och besluta görs på /bevakning.
- **Inga adresser ut.** Mottagare, medägare, ägare och Teams-adressen lämnar aldrig
  policy här — appen behöver dem inte för att rita en graf.

Teman (B8): ett tema är en BEVAKNINGSFRÅGA. Urvalsmodellen anger redan för varje post
vilken fråga den svarar mot (`"fraga": 1` i urvalsprompten), så taggningen kostar inget
extra anrop och är densamma som avgör vad som mejlas. Profiler med en enda fråga får
tema 1 även när modellen inte skrev ut fältet; det som inte går att koppla blir "Övrigt".
"""
from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from datetime import date

from . import bevakning, bevakning_analys as analys

MAX_DAGAR = 366
PERIODER = ("dag", "vecka", "manad")
OVRIGT = "Övrigt"
TEXT_TAK = 600          # originaltextens utdrag per träff — appen ska kunna visa, inte arkivera


def _egen(p: dict, epost: str) -> bool:
    e = (epost or "").strip().lower()
    return bool(e) and (str(p.get("agare", "")).lower() == e
                        or e in [str(m).lower() for m in p.get("medagare", [])])


def _roll(p: dict, epost: str) -> str:
    return "agare" if str(p.get("agare", "")).lower() == (epost or "").strip().lower() else "medagare"


class Nekad(Exception):
    """Bevakningen finns, men den som tittar äger den inte och är inte medägare."""


def profil(pid: str, epost: str) -> dict:
    p = next((p for p in bevakning.las_profiler()[0] if p["id"] == pid), None)
    if not p:
        raise KeyError(pid)
    if not _egen(p, epost):
        raise Nekad("Den här bevakningen är inte din. En app visar bara bevakningar du äger "
                    "eller är medägare i — be ägaren lägga till dig som medägare.")
    return p


def _publik(p: dict, epost: str) -> dict:
    """Det en app får veta om en bevakning. Inga e-postadresser, ingen Teams-adress."""
    return {"id": p["id"], "namn": p["namn"], "beskrivning": p.get("beskrivning", ""),
            "fragor": list(p.get("fragor", [])), "kallor": [k["namn"] for k in p.get("kallor", [])],
            "kadens": p.get("kadens"), "aktiv": bool(p.get("aktiv")), "roll": _roll(p, epost),
            "troskel": p["urval"]["troskel"],
            "analys": {k: v for k, v in (p.get("analys") or {}).items() if k in ("mall", "cykel")}}


def lista(epost: str) -> list[dict]:
    return [_publik(p, epost) for p in bevakning.las_profiler()[0] if _egen(p, epost)]


def _dagar(dagar: int) -> int:
    return max(1, min(int(dagar or 30), MAX_DAGAR))


def _tema(rad: dict, fragor: list[str]) -> int | None:
    """Frågenumret som tema, eller None (= Övrigt). En profil med en enda fråga: allt är den."""
    n = rad.get("fraga")
    if isinstance(n, int) and 1 <= n <= len(fragor):
        return n
    return 1 if len(fragor) == 1 and rad.get("status") in ("traff", "dold") else None


def traffar(pid: str, epost: str, dagar: int = 30, alla: bool = False) -> dict:
    """Träffarna (status traff), nyast först. alla=True tar med det som bedömdes men låg
    under tröskeln (dold) — det som modellen inte tog med alls (ej_relevant) lämnas ute:
    det är brus för en graf och finns kvar på /bevakning."""
    p = profil(pid, epost)
    fragor = list(p.get("fragor", []))
    rader = []
    for r in bevakning.las_traffar(pid, _dagar(dagar)):
        if r["status"] == "ej_relevant" or (r["status"] == "dold" and not alla):
            continue
        t = _tema(r, fragor)
        rader.append({"datum": r["datum"], "status": r["status"], "relevans": r["relevans"],
                      "tema": t, "temanamn": fragor[t - 1] if t else OVRIGT,
                      "titel": r["titel"], "lank": r["lank"], "kalla": r["kalla"],
                      "publicerad": r["publicerad"], "varfor": r["varfor"],
                      "text": (r.get("text") or "")[:TEXT_TAK], "betyg": r["betyg"]})
    return {"id": pid, "namn": p["namn"], "fragor": fragor, "troskel": p["urval"]["troskel"],
            "dagar": _dagar(dagar), "rader": rader}


STATUSTEXT = {"traff": "Träff", "dold": "Under tröskeln"}


def _cell(v) -> str:
    """En cell som Excel inte tolkar som formel. Rubriker kommer från öppna källor på
    internet — en titel som börjar med '=' ska visas, inte räknas ut."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def traffar_csv(p: dict, dagar: int = 180) -> str:
    """Träfflistan som fil — det enda av bevakningens data som inte gick att ladda ner.
    Allt som bedömdes (träff och under tröskeln), nyast först, med tema. Det modellen inte
    tog med alls lämnas ute, precis som i appens ./bevakning. Ägaren avgörs av anroparen:
    sidan /bevakning har sina egna läsregler (krav_lasratt), som admin-förvaltningen ingår i.
    Semikolon och BOM, så att filen öppnas rätt i svenskt Excel (som ledningsrapporten)."""
    fragor = list(p.get("fragor", []))
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Datum", "Status", "Relevans", "Tema", "Källa", "Publicerad", "Titel", "Länk",
                "Varför", "Textutdrag", "Betyg"])
    for r in bevakning.las_traffar(p["id"], _dagar(dagar)):
        if r["status"] == "ej_relevant":
            continue
        t = _tema(r, fragor)
        w.writerow([_cell(x) for x in (
            r["datum"], STATUSTEXT.get(r["status"], r["status"]), r["relevans"],
            fragor[t - 1] if t else OVRIGT, r["kalla"], r["publicerad"], r["titel"], r["lank"],
            r["varfor"], (r.get("text") or "")[:TEXT_TAK],
            {1: "👍", -1: "👎"}.get(r["betyg"], ""))])
    return "﻿" + buf.getvalue()


def _period(datum: str, per: str) -> str:
    if per == "dag":
        return datum
    if per == "manad":
        return datum[:7]
    d = date.fromisoformat(datum)
    ar, vecka, _ = d.isocalendar()
    return f"{ar}-W{vecka:02d}"


def trender(pid: str, epost: str, dagar: int = 180, per: str = "manad") -> dict:
    """B8: volymen per tema (bevakningsfråga) och period, plus källor och snittrelevans.

    `bedomda` räknar allt som hämtades och bedömdes den perioden — utan den går det inte
    att se om en topp beror på att ämnet växte eller på att källorna publicerade mer.
    Perioder utan körning saknas i listan (ingen körning ≠ noll träffar)."""
    if per not in PERIODER:
        raise ValueError(f"per måste vara en av {', '.join(PERIODER)}")
    p = profil(pid, epost)
    fragor = list(p.get("fragor", []))
    perioder: dict[str, dict] = {}
    kallor: Counter = Counter()
    teman: Counter = Counter()
    relevans: dict[str, list[int]] = defaultdict(list)
    for r in bevakning.las_traffar(pid, _dagar(dagar)):
        nyckel = _period(r["datum"], per)
        rad = perioder.setdefault(nyckel, {"period": nyckel, "bedomda": 0, "traffar": 0,
                                           "per_tema": Counter(), "per_kalla": Counter()})
        rad["bedomda"] += 1
        if r["status"] != "traff":
            continue
        t = _tema(r, fragor)
        namn = fragor[t - 1] if t else OVRIGT
        rad["traffar"] += 1
        rad["per_tema"][namn] += 1
        rad["per_kalla"][r["kalla"] or "okänd"] += 1
        relevans[nyckel].append(int(r["relevans"] or 0))
        kallor[r["kalla"] or "okänd"] += 1
        teman[namn] += 1
    serie = []
    for nyckel in sorted(perioder):
        rad = perioder[nyckel]
        rel = relevans.get(nyckel) or []
        serie.append({"period": nyckel, "bedomda": rad["bedomda"], "traffar": rad["traffar"],
                      "andel": round(rad["traffar"] / rad["bedomda"], 3) if rad["bedomda"] else 0,
                      "snittrelevans": round(sum(rel) / len(rel), 1) if rel else None,
                      "per_tema": dict(rad["per_tema"]), "per_kalla": dict(rad["per_kalla"])})
    temalista = [{"tema": i, "namn": f, "traffar": teman.get(f, 0)} for i, f in enumerate(fragor, 1)]
    if teman.get(OVRIGT):
        temalista.append({"tema": None, "namn": OVRIGT, "traffar": teman[OVRIGT]})
    return {"id": pid, "namn": p["namn"], "per": per, "dagar": _dagar(dagar),
            "teman": temalista, "perioder": serie,
            "kallor": [{"kalla": k, "traffar": n} for k, n in kallor.most_common()],
            "totalt": {"bedomda": sum(s["bedomda"] for s in serie),
                       "traffar": sum(s["traffar"] for s in serie)}}


def _beslut_utan_personer(b: dict | None) -> dict | None:
    """Beslutet utan e-postadresser: vem som beslutade, vem som är ansvarig, påminnelsernas
    mottagare. Appen är öppen klass — en adress där blir en personuppgift i en app som får
    skicka sitt innehåll till en molnmodell. Att det FINNS en ansvarig räcker för en graf."""
    if not isinstance(b, dict):
        return None
    ut = {k: v for k, v in b.items()
          if k not in ("beslutad_av", "ansvarig", "paminnelser", "uppfoljd", "historik")}
    ut["har_ansvarig"] = bool(b.get("ansvarig"))
    u = b.get("uppfoljd")
    ut["uppfoljd"] = {"tid": u.get("tid"), "kommentar": u.get("kommentar", "")} if isinstance(u, dict) else None
    return ut


def analyser(pid: str, epost: str) -> dict:
    p = profil(pid, epost)
    return {"id": pid, "namn": p["namn"], "analyser": analys.lista_cykler(pid)}


def analys_las(pid: str, cid: str, epost: str) -> dict:
    p = profil(pid, epost)
    c = analys.las_cykel(pid, cid)
    if not c:
        raise KeyError(cid)
    punkter = [{**{k: v for k, v in pt.items() if k not in ("beslut", "historik")},
                "beslut": _beslut_utan_personer(pt.get("beslut"))} for pt in c.get("punkter", [])]
    ut = {k: v for k, v in c.items() if k not in ("punkter", "skapad_av", "mottagare", "mejlad_till")}
    return {**ut, "punkter": punkter, "profilnamn": p["namn"],
            "mallnamn": (analys.MALLTEXT.get(c.get("mall")) or ("",))[0]}


def beslut(pid: str, epost: str) -> dict:
    p = profil(pid, epost)
    rader = []
    for b in analys.alla_beslut(pid):
        bas = {k: b[k] for k in ("cykel", "period", "punkt", "rubrik") if k in b}
        rader.append({**bas, **(_beslut_utan_personer(b) or {})})
    return {"id": pid, "namn": p["namn"], "beslut": rader}
