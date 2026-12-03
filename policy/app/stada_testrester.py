"""Städa testrester ur AI-registret — markera dem avvecklade, radera ingenting.

Registret räknade 88 appar. 27 av dem var aldrig appar: de skapades av e2e-sviten,
byggharnesser och diagnostikkörningar, och ett par av dem står till och med som
`personuppgift` med godkänd kodgranskning. Det snedvrider varje siffra som redovisas
utåt, och livscykelvakten skulle dessutom mejla riktiga människor om dem.

Vad den gör: sätter `status: avvecklad` i registrets overlay. Det räcker för att de ska
falla ur den aktiva listan och för att vakten ska hoppa över dem (den rör aldrig något
som redan är avvecklat).

Vad den INTE gör: raderar. Inga filer, ingen project.md, ingen kod. Radering är fortfarande
gallringsmotorns ensak och kräver beslutad frist — även för skräp. Att börja radera
"uppenbart onödiga" saker för hand är precis den vana som gör att fel sak försvinner en dag.

    docker exec -i <policy> python -m app.stada_testrester [--verkstall]

Utan `--verkstall` listas bara vad som skulle städas.
"""
from __future__ import annotations

import asyncio
import re
import sys

from . import apps_overview, registry

# Mönstren är avsiktligt snäva och ANKRADE i början av id:t. Appar som en människa
# byggt heter alltid `app-<hex>` och kan därför inte träffas av någon av dem.
#   e2e-*, e2e2-*      — e2e-sviten (scripts/e2e_*.py)
#   conf-*, conf2-*    — konfigurationsproven
#   rep-*, rep2-*      — reparationsproven
#   diag*, probe-*     — diagnostik
#   bench-*            — modelljämförelser
#   finns-inte         — en testfixtur som heter precis vad den är
#
# `msg-*` STÅR MED FLIT INTE HÄR. Id:t kommer från Bolt-tidens chattmeddelanden och
# ser ut som skräp, men raderna visade sig vara riktiga appar med riktiga ägare:
# "Exempelby Landmark Guessing Game", "PDF to Markdown Converter", ett par årshjul
# och ett "Journal System" klassat känsligt. Ett fult id är inte ett bevis för att
# något är skräp — kontrollerat 2026-09-16, innan de hann markeras avvecklade.
MONSTER = re.compile(
    r"^(e2e\d?[-_]|conf\d?-|rep\d?-|diag($|-)|probe-|bench-|finns-inte$)", re.I)


def ar_testrest(project_id: str) -> bool:
    return bool(MONSTER.match((project_id or "").strip()))


def kandidater(appar: list[dict], poster: dict[str, dict]) -> list[dict]:
    ut = []
    for pid, post in poster.items():
        if not ar_testrest(pid):
            continue
        if (post.get("status") or "aktiv").strip().lower() == "avvecklad":
            continue                      # redan städad
        a = next((x for x in appar if x.get("project_id") == pid), {})
        ut.append({
            "project_id": pid,
            "titel": (post.get("titel") or a.get("title") or "")[:52],
            "klass": post.get("risknivå") or "-",
            "agare": post.get("agare") or "-",
            "i_sandbox": bool(a),
        })
    return sorted(ut, key=lambda r: r["project_id"])


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    verkstall = "--verkstall" in args

    appar = asyncio.run(apps_overview.app_lista())
    poster = {}
    for pid in registry._iter_project_ids():
        a = next((x for x in appar if x.get("project_id") == pid), {})
        post = registry.build_entry(pid, (a.get("owner_email") or "").strip())
        if post:
            poster[pid] = post

    rader = kandidater(appar, poster)
    print(f"stada_testrester: {len(poster)} appar i registret · {len(rader)} testrester "
          f"{'att markera avvecklade' if verkstall else '(torrkörning)'}")
    for r in rader:
        print(f"  {r['project_id']:<26} {r['klass']:<14} {r['agare']:<34} {r['titel']}")

    if not verkstall:
        print("  (kör med --verkstall för att markera dem avvecklade — inget raderas)")
        return 0

    for r in rader:
        registry.set_meta(r["project_id"], status="avvecklad")
    print(f"  → {len(rader)} markerade som avvecklade. Inga filer rörda.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
