"""Gated deploy — AV som säker default (`FIXER_AUTO_DEPLOY=false`).

Säkerhetsmodell: agent-fixer-containern har VARKEN docker-socket-access eller
en generell SSH-nyckel. Den kan bara trigga EN sak: ett fast, icke-parametriserat
host-sidan-skript via SSH med en `command="..."`-låst nyckel (`authorized_keys`
`command=`-forcering) — samma idé som docker-socket-proxy används för
build-runner (F-40), fast med SSH i stället för Docker-API:t. Skriptet
(`scripts/felfixare_deploy.sh`, installeras på servern separat) gör själv
`git pull --ff-only` och kör sedan plattformens `scripts/deploy.sh` (via en root-ägd
kopia som måste vara lika med main: compose-filerna i rätt ordning, `up -d --no-deps`
och kontroll av SSO-kedjan) samt en egen hälsokontroll (inga containrar får vara
restarting/exited), och avslutar med exit-kod 0 (grönt) eller !=0 (rött).
Så länge nyckeln inte är installerad på servern MISSLYCKAS anropet ofarligt
(loggas, ingen deploy sker) — motorn fungerar fullt ut i "föreslå + PR"-läge
även utan den.

Rollback (ändrat 2026-11-09): om deploy-skriptet returnerar rött görs en
revert-commit av merge-commiten i en egen worktree och pushas till main
(`git_ops.revert_on_main`), sedan ett andra anrop hit som pullar/bygger den.
Tidigare gjordes `reset --hard` direkt i /repo — huvudkopian på servern, som
delas med människor — och merge skedde lokalt utan att nå GitHub, så servern
och GitHub kunde glida isär. Nu mergas PR:en via GitHub och båda håller samma historia.

Spärrarna (`sparrar.py`) avgör om en ändring alls får komma hit.
"""
from __future__ import annotations

import os
import subprocess

DEPLOY_SSH_KEY = os.environ.get("FIXER_DEPLOY_SSH_KEY_PATH", "")
DEPLOY_SSH_USER = os.environ.get("FIXER_DEPLOY_SSH_USER", "felfixare-deploy")
DEPLOY_SSH_HOST = os.environ.get("FIXER_DEPLOY_SSH_HOST", "")
DEPLOY_SSH_TIMEOUT_SEC = int(os.environ.get("FIXER_DEPLOY_TIMEOUT_SEC", "600"))


def auto_deploy_enabled() -> bool:
    return os.environ.get("FIXER_AUTO_DEPLOY", "false").strip().lower() in ("1", "true", "yes")


def deploy_configured() -> bool:
    return bool(DEPLOY_SSH_KEY and DEPLOY_SSH_HOST and os.path.isfile(DEPLOY_SSH_KEY))


# Tjänster felfixaren någonsin får bygga om. Samma lista står i felfixare_deploy.sh,
# som validerar på nytt — det som skickas härifrån är bara ett önskemål.
DEPLOYBARA = ("app-sandbox", "policy", "forma-ui")


def tjanster_for(filer: list[str]) -> list[str]:
    """Vilka tjänster en ändring berör (översta katalogen), begränsat till DEPLOYBARA."""
    toppar = {f.replace("\\", "/").split("/", 1)[0] for f in filer}
    return [t for t in DEPLOYBARA if t in toppar]


def trigger_deploy(tjanster: list[str] | None = None) -> tuple[bool, str]:
    """Kör host-sidans forcerade deploy-kommando över SSH. Returnerar (ok, logg).
    Tjänstnamnen skickas som SSH_ORIGINAL_COMMAND; skriptet på servern släpper bara
    igenom namn ur sin egen allowlist och kör alltid med alla sex compose-filerna."""
    if not deploy_configured():
        return False, ("Deploy hoppad över: FIXER_DEPLOY_SSH_KEY_PATH/FIXER_DEPLOY_SSH_HOST "
                        "ej konfigurerade (motorn kör i föreslå+PR-läge).")
    onskade = [t for t in (tjanster or []) if t in DEPLOYBARA]
    if not onskade:
        return False, "Ingen deploybar tjänst berörs — inget att driftsätta."
    args = [
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
        "-o", "StrictHostKeyChecking=accept-new",
        "-i", DEPLOY_SSH_KEY, f"{DEPLOY_SSH_USER}@{DEPLOY_SSH_HOST}",
        " ".join(onskade),
    ]
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=DEPLOY_SSH_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        return False, f"Deploy-timeout efter {DEPLOY_SSH_TIMEOUT_SEC}s."
    log = f"[exit {proc.returncode}]\n{proc.stdout}\n{proc.stderr}"
    return proc.returncode == 0, log
