"""CLI för omvärldsbevakningen — körs av scripts/bevakning.sh via `docker exec`.

    docker exec -i <policy> python -m app.bevakning_kor [flaggor]

Utan flaggor: kör alla aktiva profiler vars kadens gäller i dag, mejlar träffarna och
minns vad som skickats. Det är vad cron gör varje morgon.

Flaggor:
  --profil=ID          bara den profilen (kadensen ignoreras — du bad om just den)
  --torr               hämta och bedöm, men skicka och spara INGENTING. Ersätter
                       tools/omvarld_diagnos.js: samma källor, samma prompt, alla poäng.
  --alla-poster        bedöm även redan sedda poster (för att jämföra trösklar)
  --bara-kallor        testa bara vilka källor som svarar. Ingen modell, ingen kostnad.
  --fro                markera allt som ligger ute NU som sett, utan modell och mejl.
                       Används en gång vid övertagandet från ett n8n-flöde.
  --testmottagare=ADR  skicka till EN adress i stället för profilens, och spara inget
  --direkt             den timvisa körningen: bara profiler med direktnotis (direkt_troskel),
                       bara det som är nytt sedan förra timmen. Rör inte morgonens utskick.
  --cykel=ID           gör en analys NU för profilen (senaste 7/30 dagarna), utan att vänta
                       på måndag/den 1:a. Med --torr: visa analysen, spara och skicka inget.

Efter bevakningen (utan --profil/--bara-kallor/--fro/--testmottagare) kör samma körning
Fas 3: stänger analyscykler som slutade i går (veckovis: måndagar, månadsvis: den 1:a)
och påminner ansvariga om beslut vars uppföljningsdatum har kommit. Den 1:a mejlas
förra månadens ledningsrapport till ägare och medägare (bevakning_rapport.py).

Exitkod: 0 = utan anmärkning · 2 = kräver en människa (larm, leverans som inte gick
fram, trasig profilfil, eller en källa som dött) · 1 = kunde inte köra.
"""
from __future__ import annotations

import sys
from datetime import date

from . import bevakning, bevakning_analys, bevakning_rapport
from . import adresser


def _flagga(args: list[str], namn: str) -> str | None:
    return next((a.split("=", 1)[1] for a in args if a.startswith(f"--{namn}=")), None)


def _skriv(rap: dict, troskel: int, torr: bool) -> None:
    print(f"\n=== {rap['profil']} ===")
    for k in rap["kallor"]:
        if "fel" in k:
            print(f"  DÖD   {k['namn'][:40]:<40} {k['fel']}")
        else:
            fossil = f", {k['fossiler']} för gamla bort" if k.get("fossiler") else ""
            print(f"  OK    {k['namn'][:40]:<40} {k.get('totalt', 0):>3} poster (tar {k['tar']}{fossil})")
    levande = sum(1 for k in rap["kallor"] if "fel" not in k)
    nya = f" · {rap['nya']} nya" if "satser" in rap or "fro" in rap or rap["nya"] else ""
    print(f"  {levande}/{len(rap['kallor'])} källor svarade · {rap['poster']} poster · "
          f"{rap['unika']} unika{nya}")
    if "fro" in rap:
        print(f"  FRÖ: {rap['fro']} poster markerade som sedda{' (torr — inget sparat)' if torr else ''}")
        return
    if "satser" not in rap:
        return
    print(f"  Urval: {rap['bedomda']} bedömda i {rap['satser']} satser"
          + (f" · {rap['tomma']} tomma/oläsliga" if rap["tomma"] else "")
          + (f" · ORSAK: {rap['tjanstfel']}" if rap.get("tjanstfel") else "")
          + (f" · {rap['avhuggna']} avhuggna" if rap["avhuggna"] else ""))
    for o in rap.get("alla_bedomda", []):
        markor = "→" if o["relevans"] >= troskel else " "
        print(f"   {markor}{o['relevans']:>3}%  {str(o.get('titel') or '')[:78]}")
    b = rap.get("alla_bedomda", [])
    print("  Hur många träffar hade olika trösklar gett? " +
          " · ".join(f">={t}%: {sum(1 for o in b if o['relevans'] >= t)}" for t in (90, 80, 70, 60, 50)))
    if rap["larm"]:
        print("  ⚠️ LARM: inget av modellsvaren gick att läsa")
    for d in rap["leveranser"]:
        print(f"  {'Skickat' if d['ok'] else 'MISSLYCKADES'}: {d['till']} — {d['notis']}")
    if torr:
        print("  (torrkörning — inget skickat, inget sparat)")


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    torr = "--torr" in args
    endast = _flagga(args, "profil")
    test = _flagga(args, "testmottagare")

    profiler, fel = bevakning.las_profiler()
    for f in fel:
        print(f"PROFILFEL: {f}", file=sys.stderr)
    alla_profiler = profiler

    if "--direkt" in args:
        return _kor_direkt(alla_profiler, torr, endast)

    cykel_for = _flagga(args, "cykel")
    if cykel_for:
        rader = bevakning_analys.kor_cykler(alla_profiler, date.today(), torr=torr, tvinga=cykel_for)
        if not rader:
            print(f"bevakning: ingen profil '{cykel_for}' med analys inställd", file=sys.stderr)
            return 1
        _skriv_cykler(rader, visa=True)
        return 2 if any("fel" in r or not all(d["ok"] for d in r.get("leveranser", [])) for r in rader) else 0

    if endast:
        profiler = [p for p in profiler if p["id"] == endast]
        if not profiler:
            print(f"bevakning: ingen giltig profil med id '{endast}'", file=sys.stderr)
            return 1
    else:
        idag_ = date.today()
        profiler = [p for p in profiler if p["aktiv"] and bevakning.ska_kora(p["kadens"], idag_)]

    idag = date.today()
    cache: dict = {}
    anmarkning = bool(fel)
    for p in profiler:
        try:
            rap = bevakning.kor_profil(
                p, idag, cache=cache, torr=torr, testmottagare=test,
                alla_poster="--alla-poster" in args, bara_kallor="--bara-kallor" in args,
                fro="--fro" in args)
        except Exception as e:  # noqa: BLE001 — en trasig profil får inte fälla de andra
            print(f"\n=== {p['id']} ===\n  KÖRNINGEN AVBRÖTS: {type(e).__name__}: {e}", file=sys.stderr)
            anmarkning = True
            continue
        _skriv(rap, p["urval"]["troskel"], torr)
        for f in rap["fel"]:
            print(f"  FEL: {f}", file=sys.stderr)
        doda = [k["namn"] for k in rap["kallor"] if "fel" in k]
        anmarkning = anmarkning or rap["larm"] or bool(rap["fel"]) or bool(doda)
        if not torr and not test and "--bara-kallor" not in args:
            bevakning.journalfor({
                "tid": rap["tid"], "profil": p["id"], "poster": rap["poster"], "nya": rap["nya"],
                "bedomda": rap["bedomda"], "traffar": len(rap["traffar"]), "larm": rap["larm"],
                "doda_kallor": doda, "leveranser": [{"till": d["till"], "ok": d["ok"]} for d in rap["leveranser"]],
            })
    if not profiler:
        print("bevakning: ingen profil ska köras i dag")
    # Källhälsa: en källa som varit död DOD_KALLA_LARM körningar i rad → ägaren får veta det,
    # EN gång (exakt vid gränsen). Annars ser bevakningen levande ut men bevakar mindre.
    if not (torr or test or "--bara-kallor" in args or "--fro" in args):
        _kallhalsolarm(profiler)

    # Fas 3 i samma morgonkörning — men inte när någon felsöker en enskild profil.
    if not (endast or test or "--bara-kallor" in args or "--fro" in args):
        rader = bevakning_analys.kor_cykler(alla_profiler, idag, torr=torr)
        _skriv_cykler(rader)
        anmarkning = anmarkning or any("fel" in r or not all(d["ok"] for d in r.get("leveranser", []))
                                       for r in rader)
        paminda = bevakning_analys.paminn_uppfoljningar(alla_profiler, idag, torr=torr)
        for r in paminda:
            print(f"  UPPFÖLJNING {r['profil']}/{r['cykel']}/{r['punkt']} → {r['till']}"
                  + ("" if torr else f": {r.get('notis', '')}"))
        anmarkning = anmarkning or any(r.get("ok") is False for r in paminda)
        # Den 1:a: förra månadens ledningsrapport till ägare och medägare.
        rapporter = bevakning_rapport.manadsutskick(alla_profiler, idag, torr=torr)
        for r in rapporter:
            print(f"  LEDNINGSRAPPORT → {r['till']} ({', '.join(r['bevakningar'])})"
                  + ("" if torr else f": {r.get('notis', '')}"))
        anmarkning = anmarkning or any(r.get("ok") is False for r in rapporter)
    return 2 if anmarkning else 0


def _kor_direkt(profiler: list[dict], torr: bool, endast: str | None) -> int:
    """`--direkt`: den timvisa körningen (cron 07–18 vardagar). Bara profiler med direktnotis."""
    idag = date.today()
    cache: dict = {}
    anmarkning = False
    korda = 0
    for p in profiler:
        if endast and p["id"] != endast:
            continue
        try:
            rap = bevakning.kor_direkt(p, idag, cache=cache, torr=torr)
        except Exception as e:  # noqa: BLE001
            print(f"  DIREKT {p['id']}: AVBRÖTS {type(e).__name__}: {e}", file=sys.stderr)
            anmarkning = True
            continue
        if rap is None:
            continue
        korda += 1
        print(f"  DIREKT {p['id']}: {rap['nya']} nya · {rap['bedomda']} bedömda · "
              f"{len(rap['bradskande'])} brådskande" + (" (torr)" if torr else ""))
        for o in rap["bradskande"]:
            print(f"   ⚡ {o['relevans']}%  {str(o.get('titel') or '')[:78]}")
        for f in rap["fel"]:
            print(f"  FEL: {f}", file=sys.stderr)
        anmarkning = anmarkning or any(not d["ok"] for d in rap["leveranser"])
    if not korda:
        print("bevakning --direkt: ingen profil har direktnotis påslagen")
    return 2 if anmarkning else 0


def _kallhalsolarm(profiler: list[dict]) -> None:
    from . import mail
    rader = bevakning._korlogg()
    for p in profiler:
        doda = {n: k for n, k in bevakning.kallhalsa(p["id"], rader).items() if k == bevakning.DOD_KALLA_LARM}
        if not doda:
            continue
        lista = "\n".join(f"- {n}" for n in doda)
        var = (f"{adresser.SKAPA}/bevakning (Ändra → ta bort eller byt källan)" if p.get("ursprung") == "egen"
               else f"config/bevakning/{p['id']}.yaml")
        text = (f"Bevakningen {p['namn']} har källor som inte svarat de senaste {bevakning.DOD_KALLA_LARM} "
                f"körningarna:\n\n{lista}\n\nBevakningen fortsätter med de andra källorna, men bevakar mindre "
                f"än du tror. Byt eller ta bort källan: {var}\n\n—\nFormA(I) · omvärldsbevakning")
        for till in [p["agare"], *p.get("medagare", [])]:
            ok, notis = mail.skicka(till, f"⚠️ {p['namn']}: {len(doda)} källa(or) svarar inte", text)
            print(f"  KÄLLHÄLSA {p['id']} → {till}: {', '.join(doda)} ({notis})")


def _skriv_cykler(rader: list[dict], visa: bool = False) -> None:
    for r in rader:
        print(f"\n=== analys {r['profil']} {r['cykel']} ({r['fran']} – {r['till']}) ===")
        if "fel" in r:
            print(f"  FEL: {r['fel']}", file=sys.stderr)
            continue
        print(f"  {r['underlag']} träffar i underlaget → {r['punkter']} punkter")
        if visa:
            c = r["cykel_data"]
            print(f"  {c['sammanfattning']}")
            for p in c["punkter"]:
                print(f"   • {p['rubrik']}  (källor {p['kallor']})")
        for d in r.get("leveranser", []):
            print(f"  {'Skickat' if d['ok'] else 'MISSLYCKADES'}: {d['till']} — {d['notis']}")


if __name__ == "__main__":
    raise SystemExit(main())
