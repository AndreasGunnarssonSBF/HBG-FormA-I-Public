#!/usr/bin/env bash
# =============================================================================
#  Påminnelser — skickar de påminnelser som BYGGDA APPAR har lagt själva.
#
#  Varför den finns: en app kör bara när någon har den öppen. "Påminn ansvarig när
#  det är dags" är ändå ett av de vanligaste kraven verksamheterna har, och svaret
#  "det där är ett n8n-flöde" lägger plattformens arkitektur i knät på en människa
#  som bara vill lösa sitt jobb. Appen lägger påminnelsen (./paminnelser), den här
#  körningen skickar den.
#
#  Körs av cron på VÄRDEN, var 15:e minut:
#     */15 * * * *  /opt/formai/scripts/paminnelser.sh --kor >> /opt/formai/paminnelser.log 2>&1
#
#  TVÅ STEG, som livscykelvakten och gallringen:
#    1. Lägg in raden UTAN --kor först → loggen visar vad som skulle skickas.
#    2. När raderna ser rimliga ut: lägg till --kor.
#
#  Mejlvägen är plattformens enda (policy /notify/mejl, NOTIFY_TOKEN). Utan token
#  skickas ingenting och körningen säger ifrån med exitkod 1.
# =============================================================================
set -euo pipefail

SANDBOX="${SANDBOX_CONTAINER:-formai-app-sandbox-1}"

if ! docker inspect "$SANDBOX" >/dev/null 2>&1; then
  echo "FEL: hittar inte containern $SANDBOX" >&2
  exit 1
fi

docker exec -i "$SANDBOX" python -m app.paminnelser_kor "$@"
