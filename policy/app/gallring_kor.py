"""CLI för gallringen — körs av scripts/gallring.sh via `docker exec`.

    docker exec -i <policy> python -m app.gallring_kor [--verkstall]

Läser (valfritt) en JSON på stdin med DRIFTFAKTA om de externa lagren, t.ex.
`{"handelselogg_llm": "90d"}` — värden som bara syns på värden. Samma mönster
som integritetsvakten: värden samlar in, policy-tjänsten bedömer.

Utan `--verkstall` är körningen en torrkörning. Med `--verkstall` raderas det
som passerat sin frist — men bara om `aktiverad: true` i config/gallring.yaml
och uppgiftsslaget har en beslutad frist.

Exitkod: 0 = utan anmärkning · 2 = avvikelse (fel eller beslutad frist utan
verkställighet i driften) · 1 = kunde inte köra.
"""
from __future__ import annotations

import json
import sys

from . import gallring


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    verkstall = "--verkstall" in args

    fakta: dict = {}
    if not sys.stdin.isatty():
        raw = sys.stdin.read().strip()
        if raw:
            try:
                fakta = json.loads(raw)
            except json.JSONDecodeError as e:
                print(f"gallring: kunde inte tolka JSON på stdin: {e}", file=sys.stderr)
                return 1
            if not isinstance(fakta, dict):
                print("gallring: stdin ska vara ett JSON-objekt", file=sys.stderr)
                return 1

    try:
        korning = gallring.kor(torrkorning=not verkstall, externa_fakta=fakta)
    except Exception as e:  # noqa: BLE001
        print(f"gallring: {e}", file=sys.stderr)
        return 1

    if "--json" in args:
        print(json.dumps(korning, ensure_ascii=False, indent=2))
        return 2 if korning["avvikelser"] else 0

    lage = "TORRKÖRNING" if korning["torrkorning"] else "VERKSTÄLLD"
    print(f"{lage} · {len(korning['uppgiftsslag'])} uppgiftsslag · "
          f"{korning['antal_raderade']} post(er) raderade · "
          f"{korning['antal_utan_frist']} utan beslutad frist")
    for rad in korning["uppgiftsslag"]:
        detalj = ""
        if rad.get("antal") is not None:
            detalj = f" ({rad.get('antal_over_frist', 0)}/{rad['antal']} över frist)"
        print(f"  {rad['status']:<16} {rad['id']}{detalj}"
              + (f" — {rad['fel']}" if rad.get("fel") else ""))
    if korning["avvikelser"]:
        print("AVVIKELSE: " + ", ".join(korning["avvikelser"]))
    return 2 if korning["avvikelser"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
