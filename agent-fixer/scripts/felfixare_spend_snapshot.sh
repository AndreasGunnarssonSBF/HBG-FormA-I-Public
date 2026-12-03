#!/usr/bin/env bash
# Cron-wrapper: kör spend-snapshot INUTI agent-fixer-containern med master-nyckeln
# bara i den kortlivade exec-processen (aldrig i den körande webb-app-processen).
# Skriver ${FIXER_DATA}/llm_spend.json i felfixarens data-volym.
#
# Installera som cron (var 10:e min) på servern:
#   */10 * * * * /opt/formai/agent-fixer/scripts/felfixare_spend_snapshot.sh >> /opt/formai/felfixare_spend.log 2>&1
set -euo pipefail
cd /opt/formai

MK=$(grep -E '^LITELLM_MASTER_KEY=' .env | cut -d= -f2- | tr -d '\r"')
CF="-f docker-compose.yml -f deploy/felfixare/compose.felfixare.yml"

cat agent-fixer/scripts/felfixare_spend_snapshot.py \
  | docker compose $CF exec -T -e MK="$MK" agent-fixer python -

echo "[$(date -u +%FT%TZ)] snapshot ok"
