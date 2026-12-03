#!/usr/bin/env bash
# Host-sidans FORCERADE deploy-kommando för AI-felfixaren.
#
# Nås EJ direkt — körs som `command="..."` i en dedikerad SSH-nyckels
# authorized_keys-rad, så att agent-fixer-containern (som bara har DENNA nyckel)
# kan trigga EXAKT det här skriptet och inget annat.
#
# INSTALLERAT (2026-11-09) som en ROOT-ÄGD KOPIA utanför repot:
#   sudo install -o root -g root -m 755 agent-fixer/scripts/felfixare_deploy.sh /usr/local/sbin/felfixare-deploy
# Repot är monterat läs/skriv i agent-fixer-containern; pekade nyckeln på filen i repot
# kunde containern skriva om skriptet och sedan köra det på värden. Ändras skriptet här
# måste kopian installeras om för hand.
#
# authorized_keys-rad (ubuntu, egen nyckel som bara finns i felfixarens /data):
#   command="/usr/local/sbin/felfixare-deploy",no-port-forwarding,no-X11-forwarding,
#   no-agent-forwarding,no-pty,restrict ssh-ed25519 AAAA... felfixare-deploy
#
# SSH_ORIGINAL_COMMAND = önskade tjänster (t.ex. "app-sandbox policy"). Skriptet
# släpper bara igenom namn ur ALLOWLIST nedan — allt annat ignoreras. agent-fixer
# själv står medvetet INTE i listan: felfixaren får aldrig bygga om sig själv.
#
# Gör: git pull --ff-only (PR:en är redan mergad på GitHub) -> up -d --build med
# ALLA SEX compose-filerna (färre filer nollställer bl.a. SSO-kedjan, se
# DRIFTSATTNING_LOGG 2026-09-05; lyssna-filen tillagd 2026-11-21 så att containrarnas
# compose-etiketter blir desamma som vid en vanlig driftsättning) -> hälsokontroll. Exit 0 = grönt, annars rött
# (agent-fixer gör då en revert-commit och anropar skriptet igen).
set -euo pipefail
cd /opt/formai

ALLOWLIST="app-sandbox policy forma-ui"
TJANSTER=""
for ord in ${SSH_ORIGINAL_COMMAND:-}; do
  for tillaten in $ALLOWLIST; do
    if [ "$ord" = "$tillaten" ]; then TJANSTER="$TJANSTER $ord"; fi
  done
done
if [ -z "$TJANSTER" ]; then
  echo "RÖTT — ingen tillåten tjänst angavs (tillåtna: $ALLOWLIST)."
  exit 2
fi

# Arbetskopian är monterad läs/skriv i agent-fixer-containern (git behöver det för
# worktrees). Det som byggs här ska därför vara EXAKT det som ligger på GitHub main —
# aldrig lokala ändringar som en container kan ha skrivit i spårade filer.
echo "== kontroll: inga lokala ändringar i spårade filer =="
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "RÖTT — arbetskopian har lokala ändringar i spårade filer, vägrar driftsätta:"
  git status --porcelain --untracked-files=no
  exit 3
fi

echo "== git pull --ff-only =="
git pull --ff-only
git fetch -q origin main
if [ "$(git rev-parse HEAD)" != "$(git rev-parse origin/main)" ]; then
  echo "RÖTT — HEAD är inte samma som GitHub main efter pull."
  exit 3
fi
echo "HEAD = origin/main = $(git rev-parse --short HEAD)"

echo "== docker compose up -d --build$TJANSTER =="
docker compose -f docker-compose.yml -f deploy/skapa/compose.skapa.yml \
  -f deploy/cutover/compose.forma-ui.yml -f deploy/felfixare/compose.felfixare.yml \
  -f deploy/sso/compose.sso.yml -f deploy/lyssna/compose.lyssna.yml up -d --build $TJANSTER

echo "== hälsokontroll: väntar 20s, kollar att tjänsterna kör =="
sleep 20
BAD=""
for t in $TJANSTER; do
  STATE=$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' \
          "formai-$t-1" 2>/dev/null || echo "saknas")
  case "$STATE" in
    "running "|"running healthy"|"running starting") ;;
    *) BAD="$BAD $t($STATE)";;
  esac
done
if [ -n "$BAD" ]; then
  echo "RÖTT — tjänster i dåligt tillstånd:$BAD"
  exit 1
fi

echo "GRÖNT —$TJANSTER kör."
exit 0
