"""Ta bort hemligheterna ur `os.environ` när de väl är inlästa.

VARFÖR (genomlysningen 2026-09-08, steget efter fynd #1)
--------------------------------------------------------
`run_cmd` är innesluten sedan tidigare: allowlist, ingen shell, avlövad miljö och
nedsläppta rättigheter. Men agenten har en väg till kodkörning som INTE går genom
`run_cmd` alls — den kan **skriva filer**, och `gate.py` kör sedan två av dem:

    subprocess.run(["npm", "run", "build"], cwd=<worktree>/forma-ui, ...)
    subprocess.run(["python3", "<worktree>/scripts/e2e_gate.py"], ...)

`package.json`s build-skript och `scripts/e2e_gate.py` ligger båda i worktree:t som
agenten just har redigerat. Utan `env=` ärver de processens hela miljö — alltså
GITHUB_TOKEN, gateway-nyckeln, SMTP-lösenordet och LLM_USER_SALT.

Två åtgärder, tillsammans:
  1. `gate.py` ger sina barn en avlövad miljö (samma som `tools.py`).
  2. Den här modulen tar bort hemligheterna ur `os.environ` i FÖRÄLDERN så snart de
     är inlästa. Då finns de inte kvar att ärva, att skriva ut i en loggrad, eller
     att råka få med i ett felmeddelande — oavsett vem som startar en process sen.

Lager 2 är det som gör skyddet generellt: nästa `subprocess.run` någon skriver, utan
att tänka på `env=`, ärver inget känsligt. Det är billigare att stänga källan än att
minnas en regel.

HUR DET FUNGERAR
----------------
Alla moduler som behöver en hemlighet läser den **vid import** till en modulkonstant
(`gateway.GATEWAY_API_KEY`, `git_ops.GITHUB_TOKEN`, ...). `scrub()` anropas därför
EFTER att allt importerats — värdena är då redan fångade och fortsätter fungera.

`notify.py` läste tidigare miljön vid varje anrop och är omskriven att läsa härifrån.
Lägger du till något som läser en hemlighet sent: läs via `hemlighet()`, inte
`os.environ`.
"""
from __future__ import annotations

import os

# Namn som aldrig ska ligga kvar i processens miljö efter uppstart.
HEMLIGA_NAMN = (
    "GITHUB_TOKEN",
    "GATEWAY_API_KEY",
    "LITELLM_MASTER_KEY",
    "FIXER_VIRTUAL_KEY",
    "FIXER_STATUS_BOLT_KEY",
    "FIXER_SMTP_PASS",
    "FIXER_SMTP_USER",
    "LLM_USER_SALT",
    "FIXER_INTAKE_KEY",
)

_ogonblicksbild: dict[str, str] = {}
_stadad = False


def hemlighet(namn: str, default: str = "") -> str:
    """Läs en hemlighet efter att miljön städats. Faller tillbaka på `os.environ`
    om `scrub()` ännu inte körts (t.ex. i tester som importerar modulen ensam)."""
    if namn in _ogonblicksbild:
        return _ogonblicksbild[namn]
    return os.environ.get(namn, default)


def scrub() -> list[str]:
    """Fånga och ta bort hemligheterna ur `os.environ`. Idempotent.

    Returnerar namnen som faktiskt fanns och togs bort — för en loggrad som visar
    att städningen skett, utan att avslöja värdena."""
    global _stadad
    borttagna: list[str] = []
    for namn in HEMLIGA_NAMN:
        varde = os.environ.pop(namn, None)
        if varde is not None:
            _ogonblicksbild[namn] = varde
            borttagna.append(namn)
    _stadad = True
    return borttagna


def ar_stadad() -> bool:
    return _stadad
