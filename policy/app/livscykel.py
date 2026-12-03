"""Livscykelvakt — påminner ägaren om appar ingen använder, och avvecklar dem till slut.

**30 / 60 / 90 (beslut 2026-11-21, ersätter 30/90):**
  * 30 dygn orörd → mejl till ägaren (påminnelse).
  * 60 dygn orörd → appen stängs: `avvecklad` i registret + avpublicering (se nedan).
  * 90 dygn orörd → ägaren FRÅGAS om appen får tas bort helt. Radering sker bara med
    ägarens OK, och aldrig av vakten själv: den skickar bara frågan.
Varje steg kräver att det förra har skett, och minst `LIVSCYKEL_MIN_GLAPP_DAGAR` (14)
mellan stegen — en app som passerat flera frister medan vakten var avstängd ska inte gå
från påminnelse till stängning över en natt.

OBS (2026-11-21): "avvecklad" stänger i dag inte appen helt — app-sandbox läser inte
statusen, så appen går fortfarande att öppna internt; bara publiceringen dras tillbaka.
Att verkligen stänga (grinden nekar avvecklade appar utom för ägare och admin) är en
förutsättning innan vakten slås på skarpt. Se HANDOVER_kodgenomgang_kvar.

Beställarens fråga 2026-09-16: "mejl till ägaren efter 30 dagar utan användning, och
plocka bort appen automatiskt efter 90." Det första är enkelt. Det andra behövde en
precisering, och den är hela poängen med den här modulen:

**Vakten RADERAR ALDRIG.** Efter 90 dagar blir appen `avvecklad` i AI-registret och en
publik app slutar vara publik. Koden, datat och project.md ligger kvar. Skälet står redan
i `config/gallring.yaml`: ett byggt verktyg som används i verksamheten är sannolikt
allmän handling, och *"gallring får INTE ske på ålder ensam"* — en app som inte rörts på
ett år kan vara i daglig drift en gång i kvartalet. Radering kräver en beslutad frist från
dataskyddssamordnaren och arkivariens ja. Den dagen sköter gallringsmotorn det; den här
vakten gör bara appen vilande och synlig som avvecklad.

Två spärrar, samma anda som gallringen:
  1. `LIVSCYKEL_AKTIVERAD=true` i miljön (default false → ingenting händer).
  2. Anroparen begär verkställighet (`torrkorning=False`).
Utan båda inventerar vakten och rapporterar. Det är avsiktligt: rapporten ska gå att läsa
i loggen innan ett enda mejl lämnar servern.

**Ingen app avvecklas utan att ha blivit varnad först.** Saknar appen ägare finns ingen att
varna — då hamnar den i rapporten för admin att ta ställning till i stället. En tyst
avveckling av något ingen fått veta om vore precis det godtycke modellen ska bort ifrån.

Modulen gör inga nätanrop och skickar inga mejl själv: applistan skickas in, och
åtgärderna görs av inskickade funktioner (`mejla`, `satt_status`, `avpublicera`). Det gör
hela regelverket testbart utan vare sig app-sandbox eller SMTP.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from .config import settings
from . import adresser

HISTORIK_MAX = 60


def _journal_path() -> str:
    return os.path.join(settings.projects_dir, "_livscykel.json")


def _las() -> dict:
    try:
        with open(_journal_path(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            d.setdefault("appar", {})
            d.setdefault("korningar", [])
            return d
    except (OSError, ValueError):
        pass
    return {"appar": {}, "korningar": []}


def _spara(data: dict) -> None:
    """Atomiskt — en halvskriven journal ska inte kunna få vakten att mejla om."""
    os.makedirs(settings.projects_dir, exist_ok=True)
    p = _journal_path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def _nu() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def installningar() -> dict:
    """Läses vid varje körning — en ändring i .env ska gälla nästa natt, inte nästa deploy."""
    def _int(namn: str, standard: int) -> int:
        try:
            return max(1, int(os.environ.get(namn, "") or standard))
        except ValueError:
            return standard
    return {
        "aktiverad": (os.environ.get("LIVSCYKEL_AKTIVERAD", "false").strip().lower()
                      in ("1", "true", "yes")),
        "paminn_dagar": _int("LIVSCYKEL_PAMINN_DAGAR", 30),
        "avveckla_dagar": _int("LIVSCYKEL_AVVECKLA_DAGAR", 60),     # stängs (30/60/90)
        "fraga_dagar": _int("LIVSCYKEL_RADERINGSFRAGA_DAGAR", 90),  # ägaren tillfrågas
        "min_glapp_dagar": _int("LIVSCYKEL_MIN_GLAPP_DAGAR", 14),
        # Tak per körning. En ändrad frist eller en omskriven `last_seen` kan göra
        # halva plattformen "för gammal" över en natt — och då ska vakten mejla ett
        # rimligt antal och rapportera resten, inte tömma sig i allas inkorgar.
        "max_per_korning": _int("LIVSCYKEL_MAX_PER_KORNING", 25),
    }


def _tolka_tid(varde: str | None) -> datetime | None:
    """`last_seen` skrivs av app-sandbox som ISO-tid, ibland utan tidszon.

    En tidsstämpel som inte går att tolka får ALDRIG se ut som "gammal nog" — samma
    regel som i gallringen. Den returnerar None och appen hoppas över."""
    if not varde:
        return None
    t = str(varde).strip().replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(t)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _dagar_sedan(varde: str | None, nu: datetime) -> int | None:
    t = _tolka_tid(varde)
    if t is None:
        return None
    return max(0, (nu - t).days)


def bedom(appar: list[dict], registerposter: dict[str, dict],
          nu: datetime | None = None, journal: dict | None = None) -> list[dict]:
    """Vad BORDE hända med varje app? Ren funktion — inga biverkningar, inga anrop.

    `appar` är app-sandbox-listan (project_id, title, last_seen, visibility).
    `registerposter` är project_id -> registerpost (ägare, status).
    """
    nu = nu or _nu()
    inst = installningar()
    journal = journal or _las()
    plan: list[dict] = []

    for a in appar:
        pid = a.get("project_id")
        if not pid:
            continue
        post = registerposter.get(pid) or {}
        status = (post.get("status") or "aktiv").strip().lower()
        if status == "pausad":
            continue                      # en människa har pausat den — vakten rör den inte

        dagar = _dagar_sedan(a.get("last_seen"), nu)
        if dagar is None:
            continue                      # otolkbar tid = rör inte

        tidigare = (journal.get("appar") or {}).get(pid) or {}
        agare = (post.get("agare") or "").strip()
        rad = {
            "project_id": pid,
            "titel": a.get("title") or post.get("titel") or pid,
            "dagar": dagar,
            "agare": agare or None,
            "publik": (a.get("visibility") or "intern") == "publik",
        }
        glapp = inst["min_glapp_dagar"]

        def _steg_klart(nyckel: str) -> bool:
            """Har steget skett, och för minst `glapp` dygn sedan?"""
            d = _dagar_sedan(tidigare.get(nyckel), nu)
            return d is not None and d >= glapp

        avvecklad_av_vakten = tidigare.get("avvecklad")
        if status == "avvecklad" or avvecklad_av_vakten:
            # Redan stängd. Det enda som återstår är frågan om radering — och bara för
            # appar som VAKTEN stängde (en admin som avvecklat för hand har redan bestämt
            # sig), bara en gång, och bara om det finns en ägare att fråga.
            if (avvecklad_av_vakten and agare and dagar >= inst["fraga_dagar"]
                    and not tidigare.get("raderingsfraga") and _steg_klart("avvecklad")):
                plan.append({**rad, "atgard": "fraga_radering",
                             "varfor": f"{dagar} dygn utan användning, stängd "
                                       f"{avvecklad_av_vakten[:10]} — ägaren tillfrågas om radering"})
            continue

        if dagar >= inst["avveckla_dagar"]:
            # Varnad först, avvecklad sedan — i den ordningen, alltid. Har ingen
            # påminnelse gått ut (vakten var avstängd, eller appen passerade båda
            # fristerna mellan två körningar) skickas den nu i stället; nästa körning
            # tar avvecklingen. Utan ägare finns ingen att varna, och då blir det ett
            # admin-beslut i rapporten i stället för en tyst avveckling.
            if not agare:
                plan.append({**rad, "atgard": "saknar_agare",
                             "varfor": f"{dagar} dygn utan användning och ingen ägare att "
                                       "fråga — kräver ett admin-beslut"})
            elif not tidigare.get("paminnelse"):
                plan.append({**rad, "atgard": "paminn",
                             "varfor": f"{dagar} dygn utan användning — varnas innan avveckling"})
            elif not _steg_klart("paminnelse"):
                continue                  # varnad nyss — ägaren får minst `glapp` dygn
            else:
                plan.append({**rad, "atgard": "avveckla",
                             "varfor": f"{dagar} dygn utan användning, ägaren varnad "
                                       f"{tidigare['paminnelse'][:10]}"})
        elif dagar >= inst["paminn_dagar"] and not tidigare.get("paminnelse"):
            if agare:
                plan.append({**rad, "atgard": "paminn",
                             "varfor": f"{dagar} dygn utan användning"})
            else:
                plan.append({**rad, "atgard": "saknar_agare",
                             "varfor": f"{dagar} dygn utan användning och ingen ägare att påminna"})
    return sorted(plan, key=lambda r: r["dagar"], reverse=True)


# --- Breven ------------------------------------------------------------------
#
# Två brev, och tonen är vald med flit. Det första är en fråga, inte en tillsägelse:
# de flesta appar som ligger stilla i en månad gör det för att de är säsongsbundna.
# Det andra säger rakt ut att ingenting är raderat — annars ringer folk i panik.

def brev_paminnelse(rad: dict, inst: dict) -> tuple[str, str]:
    # Aldrig färre än glappet: vakten stänger tidigast `min_glapp_dagar` efter påminnelsen.
    dagar_kvar = max(inst["min_glapp_dagar"], inst["avveckla_dagar"] - rad["dagar"])
    amne = f"Din app \"{rad['titel']}\" har inte använts på {rad['dagar']} dagar"
    text = (
        f"Hej,\n\n"
        f"Du står som systemägare för appen \"{rad['titel']}\" i FormA(I). Den har inte "
        f"öppnats på {rad['dagar']} dagar.\n\n"
        f"Behöver du den kvar? Öppna den bara — ett besök räknas som användning och "
        f"nollställer räkningen:\n"
        f"    {adresser.FORMA}/app/{rad['project_id']}/\n\n"
        f"Hör vi ingenting stängs appen om {dagar_kvar} dagar: den markeras som avvecklad, "
        f"slutar vara publik och försvinner ur listan över aktiva appar — men "
        f"ingenting raderas, och en admin kan ta tillbaka den.\n\n"
        f"Vill du avveckla den redan nu, eller lämna över ägarskapet till någon annan, "
        f"säger du till en administratör.\n\n"
        f"— FormA(I)\n"
    )
    return amne, text


def brev_avveckling(rad: dict, inst: dict | None = None) -> tuple[str, str]:
    inst = inst or installningar()
    till_fragan = max(inst["min_glapp_dagar"], inst["fraga_dagar"] - rad["dagar"])
    amne = f"Appen \"{rad['titel']}\" är nu markerad som avvecklad"
    text = (
        f"Hej,\n\n"
        f"Appen \"{rad['titel']}\" har inte använts på {rad['dagar']} dagar, och du fick "
        f"en påminnelse tidigare. Den är nu stängd och markerad som avvecklad i organisationens "
        f"AI-register"
        + (" och är inte längre publikt nåbar" if rad.get("publik") else "") + ".\n\n"
        f"INGENTING ÄR RADERAT. Koden, innehållet och dokumentationen ligger kvar. "
        f"Behöver du appen igen kan en administratör göra den aktiv på nytt.\n\n"
        f"Om {till_fragan} dagar får du en fråga om appen kan tas bort helt. Den tas "
        f"aldrig bort utan ditt ja.\n\n"
        f"— FormA(I)\n"
    )
    return amne, text


def brev_raderingsfraga(rad: dict) -> tuple[str, str]:
    """90 dygn: en FRÅGA, inget besked. Vakten raderar aldrig — ägarens ja går till en
    administratör, som tar bort appen för hand (och prövar arkivfrågan)."""
    amne = f"Får appen \"{rad['titel']}\" tas bort?"
    text = (
        f"Hej,\n\n"
        f"Appen \"{rad['titel']}\" har inte använts på {rad['dagar']} dagar och har varit "
        f"stängd en tid. Behövs den inte längre kan den tas bort helt, med kod och innehåll.\n\n"
        f"Vill du det? Säg ja till en administratör, så tar hen bort den. Innan något tas "
        f"bort prövas också om appen är en allmän handling som ska arkiveras.\n\n"
        f"Gör du ingenting ligger appen kvar som avvecklad. Den tas aldrig bort utan ditt ja, "
        f"och du får inga fler brev om den.\n\n"
        f"— FormA(I)\n"
    )
    return amne, text


def _testbrev(rad: dict, amne: str, text: str) -> tuple[str, str]:
    """Samma brev, men märkt och med den riktiga mottagaren utskriven högst upp.
    Den som läser testposten ska aldrig behöva gissa vem den hade gått till."""
    return (
        f"[TEST] {amne}",
        f"— TESTUTSKICK från livscykelvakten. Ingen annan har fått det här brevet.\n"
        f"  Skarpt hade det gått till: {rad.get('agare') or '(ingen ägare)'}\n"
        f"  App: {rad['project_id']} · {rad['dagar']} dygn utan användning\n"
        f"  Ingen status ändrades och ingenting journalfördes av den här körningen.\n"
        f"{'-' * 68}\n\n{text}",
    )


def kor(appar: list[dict], registerposter: dict[str, dict], *,
        torrkorning: bool = True,
        mejla=None, satt_status=None, avpublicera=None,
        nu: datetime | None = None, testmottagare: str | None = None,
        max_atgarder: int | None = None) -> dict:
    """Bedöm och (om båda spärrarna är öppna) verkställ. Returnerar en körningsrapport.

    `mejla(till, amne, text) -> (ok, notis)` · `satt_status(pid, status)` ·
    `avpublicera(pid)`. Saknas en funktion hoppas den åtgärden över och rapporteras
    som ogjord — vakten ska aldrig hävda att ett mejl gått fram som inte gjort det.

    `testmottagare` kör en PROVOMGÅNG: breven går till den adressen och ingen annan,
    ingen status ändras, och journalen skrivs inte. Därför kräver testläget inte
    `LIVSCYKEL_AKTIVERAD` — det kan inte röra någon annans app. Poängen är att kunna
    se de riktiga breven, med riktiga appar och dagar, innan vakten släpps på.
    """
    nu = nu or _nu()
    inst = installningar()
    journal = _las()
    plan = bedom(appar, registerposter, nu=nu, journal=journal)

    test = bool(testmottagare)
    verkstall = bool(not torrkorning and (inst["aktiverad"] or test))
    tak = max_atgarder if max_atgarder is not None else inst["max_per_korning"]
    utfall = {"paminnelser": 0, "avvecklade": 0, "raderingsfragor": 0, "saknar_agare": 0,
              "uppskjutna": 0, "fel": []}

    for rad in plan:
        if rad["atgard"] == "saknar_agare":
            utfall["saknar_agare"] += 1
            continue
        if not verkstall:
            continue
        if utfall["paminnelser"] + utfall["avvecklade"] + utfall["raderingsfragor"] >= tak:
            # Taket nått. Resten ligger kvar orörd och tas nästa körning — inget
            # journalförs, så ingen app hoppas över i tysthet. En ändrad frist eller
            # en omskriven `last_seen` ska inte kunna tömma vakten i allas inkorgar.
            utfall["uppskjutna"] += 1
            continue

        if rad["atgard"] == "paminn":
            amne, text = brev_paminnelse(rad, inst)
            till = rad["agare"]
            if test:
                till, (amne, text) = testmottagare, _testbrev(rad, amne, text)
            ok, notis = (mejla(till, amne, text) if mejla else (False, "ingen mejlfunktion"))
            if ok:
                if not test:
                    journal["appar"].setdefault(rad["project_id"], {})["paminnelse"] = _iso(nu)
                utfall["paminnelser"] += 1
            else:
                utfall["fel"].append(f"{rad['project_id']}: påminnelse gick inte fram ({notis})")

        elif rad["atgard"] == "avveckla":
            # Statusen först, mejlet sedan: går posten fel ska appen ändå vara
            # avvecklad — annars ligger den kvar som aktiv utan att någon vet om det.
            # I testläge ändras ingenting; bara brevet skickas.
            if not test:
                if satt_status:
                    satt_status(rad["project_id"], "avvecklad")
                if rad.get("publik") and avpublicera:
                    avpublicera(rad["project_id"])
                journal["appar"].setdefault(rad["project_id"], {})["avvecklad"] = _iso(nu)
            utfall["avvecklade"] += 1
            amne, text = brev_avveckling(rad, inst)
            till = rad["agare"]
            if test:
                till, (amne, text) = testmottagare, _testbrev(rad, amne, text)
            ok, notis = (mejla(till, amne, text) if mejla else (False, "ingen mejlfunktion"))
            if not ok:
                utfall["fel"].append(f"{rad['project_id']}: avvecklingsbrev gick inte fram ({notis})")

        elif rad["atgard"] == "fraga_radering":
            # Bara ett brev. Ingen status ändras och ingenting raderas. Journalförs bara
            # när brevet gått fram, så att ett misslyckat brev skickas igen nästa natt.
            amne, text = brev_raderingsfraga(rad)
            till = rad["agare"]
            if test:
                till, (amne, text) = testmottagare, _testbrev(rad, amne, text)
            ok, notis = (mejla(till, amne, text) if mejla else (False, "ingen mejlfunktion"))
            if ok:
                if not test:
                    journal["appar"].setdefault(rad["project_id"], {})["raderingsfraga"] = _iso(nu)
                utfall["raderingsfragor"] += 1
            else:
                utfall["fel"].append(f"{rad['project_id']}: raderingsfrågan gick inte fram ({notis})")

    korning = {
        "tid": _iso(nu),
        "torrkorning": not verkstall,
        "testmottagare": testmottagare,
        "aktiverad": inst["aktiverad"],
        "paminn_dagar": inst["paminn_dagar"],
        "avveckla_dagar": inst["avveckla_dagar"],
        "fraga_dagar": inst["fraga_dagar"],
        "antal_appar": len(appar),
        "tak": tak,
        "plan": plan,
        **utfall,
    }
    journal["korningar"] = ([{k: v for k, v in korning.items() if k != "plan"}]
                           + journal.get("korningar", []))[:HISTORIK_MAX]
    if verkstall or plan:
        _spara(journal)
    return korning


def senaste() -> dict | None:
    k = _las().get("korningar") or []
    return k[0] if k else None
