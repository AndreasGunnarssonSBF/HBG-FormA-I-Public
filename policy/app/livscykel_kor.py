"""CLI för livscykelvakten — körs av scripts/livscykelvakt.sh via `docker exec`.

    docker exec -i <policy> python -m app.livscykel_kor [--verkstall]

Utan `--verkstall` är körningen en TORRKÖRNING: den räknar och rapporterar, men
skickar inga mejl och ändrar ingen status. Med `--verkstall` krävs dessutom
`LIVSCYKEL_AKTIVERAD=true` i miljön — båda spärrarna måste vara öppna, av samma
skäl som i gallringen.

Exitkod: 0 = utan anmärkning · 2 = något kräver en människa (appar utan ägare, eller
mejl som inte gick fram) · 1 = kunde inte köra.
"""
from __future__ import annotations

import asyncio
import sys

from . import apps_overview, livscykel, mail, registry


def _hamta() -> tuple[list[dict], dict[str, dict]]:
    """Applistan från app-sandbox + registerposten för var och en.

    Ägaren hämtas via registret, som ärver byggaren när ingen pekats ut — det är
    därför vakten kan mejla någon alls om de appar som byggdes innan ägarfältet fanns."""
    appar = asyncio.run(apps_overview.app_lista())
    poster: dict[str, dict] = {}
    for a in appar:
        pid = a.get("project_id")
        if not pid:
            continue
        post = registry.get_entry(pid, (a.get("owner_email") or "").strip())
        if post:
            poster[pid] = post
    return appar, poster


def _avpublicera(project_id: str) -> None:
    """Återkalla en publicering. Beslutsfattaren loggas som vakten själv, inte som en
    människa — den som läser publiceringshistoriken ska se att det var automatiken."""
    asyncio.run(apps_overview.decide_publish(project_id, False, "livscykelvakten"))


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    verkstall = "--verkstall" in args
    # Provomgång: alla brev till EN adress, ingen status ändras, inget journalförs.
    #     ... python -m app.livscykel_kor --verkstall --testmottagare=namn@kommun.example
    test = next((a.split("=", 1)[1] for a in args if a.startswith("--testmottagare=")), None)
    # Tak per körning: --max=N slår LIVSCYKEL_MAX_PER_KORNING. Används för en liten
    # provomgång, och som nödbroms om en frist råkar göra halva plattformen "gammal".
    try:
        maxa = next((int(a.split("=", 1)[1]) for a in args if a.startswith("--max=")), None)
    except ValueError:
        print("livscykel: --max måste vara ett heltal", file=sys.stderr)
        return 1
    if test and not verkstall:
        print("livscykel: --testmottagare kräver --verkstall (annars skickas ingenting)",
              file=sys.stderr)
        return 1

    try:
        appar, poster = _hamta()
    except Exception as e:  # noqa: BLE001
        print(f"livscykel: kunde inte läsa applistan: {e}", file=sys.stderr)
        return 1
    if not appar:
        print("livscykel: app-sandbox svarade med noll appar — hoppar över körningen")
        return 1

    try:
        k = livscykel.kor(
            appar, poster, torrkorning=not verkstall, testmottagare=test,
            max_atgarder=maxa,
            mejla=lambda till, amne, text: mail.skicka(till, amne, text),
            satt_status=lambda pid, status: registry.set_meta(pid, status=status),
            avpublicera=_avpublicera,
        )
    except Exception as e:  # noqa: BLE001
        print(f"livscykel: {e}", file=sys.stderr)
        return 1

    lage = ("TORRKÖRNING" if k["torrkorning"]
            else (f"PROVOMGÅNG → allt till {test}" if test else "verkställd"))
    print(f"livscykel ({lage}): {k['antal_appar']} appar · påminnelse vid "
          f"{k['paminn_dagar']} dygn · stängning vid {k['avveckla_dagar']} dygn · "
          f"raderingsfråga vid {k['fraga_dagar']} dygn")
    for rad in k["plan"]:
        print(f"  [{rad['atgard']:<14}] {rad['project_id']:<24} {rad['dagar']:>4} dygn  "
              f"{rad['agare'] or '(ingen ägare)'}  — {rad['varfor']}")
    print(f"  → påminnelser: {k['paminnelser']} · avvecklade: {k['avvecklade']} · "
          f"raderingsfrågor: {k['raderingsfragor']} · utan ägare: {k['saknar_agare']}"
          + (f" · uppskjutna (tak {k['tak']}): {k['uppskjutna']}" if k["uppskjutna"] else ""))
    for fel in k["fel"]:
        print(f"  FEL: {fel}", file=sys.stderr)

    if not k["aktiverad"] and k["plan"]:
        print("  (LIVSCYKEL_AKTIVERAD är inte satt — ingenting skickas eller ändras)")
    return 2 if (k["fel"] or k["saknar_agare"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
