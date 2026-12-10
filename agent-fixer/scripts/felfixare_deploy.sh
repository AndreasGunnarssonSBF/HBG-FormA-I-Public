#!/usr/bin/env bash
# Host-sidans FORCERADE deploy-kommando för AI-felfixaren.
#
# Nås EJ direkt — körs som `command="..."` i en dedikerad SSH-nyckels
# authorized_keys-rad, så att agent-fixer-containern (som bara har DENNA nyckel)
# kan trigga EXAKT det här skriptet och inget annat.
#
# INSTALLERAT som ROOT-ÄGDA KOPIOR utanför repot – BÅDA två:
#   sudo install -o root -g root -m 755 agent-fixer/scripts/felfixare_deploy.sh /usr/local/sbin/felfixare-deploy
#   sudo install -o root -g root -m 755 scripts/deploy.sh /usr/local/sbin/formai-deploy
# Repot är monterat läs/skriv i agent-fixer-containern. Körde vi skript ur repot kunde
# containern skriva om dem mellan kontrollen och körningen och sedan köra sin kod på
# värden. Därför körs scripts/deploy.sh via sin root-ägda kopia, och kopian måste vara
# byte för byte lika med main – annars RÖTT (exit 4) tills den installerats om.
# Kopiorna hålls i takt av scripts/deploy.sh: varje manuell driftsättning installerar om
# en kopia som skiljer sig från main, direkt efter sin pull (LOGG #226).
#
# authorized_keys-rad (ubuntu, egen nyckel som bara finns i felfixarens /data):
#   command="/usr/local/sbin/felfixare-deploy",no-port-forwarding,no-X11-forwarding,
#   no-agent-forwarding,no-pty,restrict ssh-ed25519 AAAA... felfixare-deploy
#
# SSH_ORIGINAL_COMMAND = önskade tjänster (t.ex. "app-sandbox policy"). Skriptet
# släpper bara igenom namn ur ALLOWLIST nedan — allt annat ignoreras. agent-fixer
# själv står medvetet INTE i listan: felfixaren får aldrig bygga om sig själv.
#
# Gör: git pull --ff-only (PR:en är redan mergad på GitHub) -> scripts/deploy.sh
# (samma väg som en vanlig driftsättning sedan 2026-12-07: alla sex compose-filer i rätt
# ordning med sso SIST, bygg, up -d --no-deps, och kontroll av forma-ui-prod:s
# SSO-kedja och traefik-etiketterna, LOGG #222/#225) -> hälsokontroll. Exit 0 = grönt,
# annars rött (agent-fixer gör då en revert-commit och anropar skriptet igen).
set -euo pipefail
KATALOG=/opt/formai
DEPLOY=/usr/local/sbin/formai-deploy
cd "$KATALOG"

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

# Kopian av deploy.sh ska vara main:s. Annars kan compose-ordningen ha ändrats i main
# utan att felfixaren följer med – då hellre rött än en driftsättning med gammal ordning.
echo "== kontroll: $DEPLOY = scripts/deploy.sh i main =="
if [ ! -x "$DEPLOY" ] || ! git show "origin/main:scripts/deploy.sh" | cmp -s - "$DEPLOY"; then
  echo "RÖTT — $DEPLOY saknas eller skiljer sig från scripts/deploy.sh i main. Nästa manuella"
  echo "  'bash scripts/deploy.sh <tjänst>' installerar om den, eller för hand:"
  echo "  sudo install -o root -g root -m 755 $KATALOG/scripts/deploy.sh $DEPLOY"
  exit 4
fi

# FORMAI_DEPLOY_DRAGIT: pullen är redan gjord och kontrollerad ovan – deploy.sh ska
# inte pulla igen eller byta till repots version av sig själv.
echo "== deploy.sh$TJANSTER =="
# shellcheck disable=SC2086  # TJANSTER ska delas upp i ord
if ! FORMAI_DEPLOY_DRAGIT=1 FORMAI_KATALOG="$KATALOG" bash "$DEPLOY" $TJANSTER; then
  echo "RÖTT — deploy.sh misslyckades (se slutkoden ovan; 10 = forma-ui:s SSO-kedja avviker)."
  exit 1
fi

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
