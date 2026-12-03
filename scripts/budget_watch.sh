#!/usr/bin/env bash
# =============================================================================
#  budget_watch.sh — bevakar LiteLLM-budgeten (öppna lanen kör Opus → kan röra
#  sig snabbt). Larmar VID PASSAGEN av tröskeln (default $150 av $200-taket),
#  INTE varje körning → ingen spam. Körs via cron varje timme.
#
#  Larmkanaler (ingen Teams/SMTP krävs för baslinjen):
#    1. Loggfil:  /opt/formai/budget_watch.log  (varje körning)
#    2. Obslog/admin-vy: POST /clientlog (inifrån nätet) → syns i "senaste fel"/obs
#    3. Valfri push-webhook: sätt BUDGET_ALERT_WEBHOOK (Teams Workflows-URL,
#       Slack, e-post-gateway m.m.) i miljön/cron → POST:as som {"text": "..."}.
#
#  Tröskel kan överstyras med BUDGET_ALERT_THRESHOLD (default 150).
#  Self-contained: läser LITELLM_MASTER_KEY + BOLT_VIRTUAL_KEY ur .env.
# =============================================================================
set -euo pipefail
ROOT=/opt/formai
cd "$ROOT"

THRESHOLD="${BUDGET_ALERT_THRESHOLD:-150}"
LOG="$ROOT/budget_watch.log"
STATE="$ROOT/.budget_watch_state"
WEBHOOK="${BUDGET_ALERT_WEBHOOK:-}"

MK=$(grep -E '^LITELLM_MASTER_KEY=' .env | cut -d= -f2- | tr -d '\r"')
VK=$(grep -E '^BOLT_VIRTUAL_KEY=' .env | cut -d= -f2- | tr -d '\r"')

# Hämta aktuell spend från LiteLLM inifrån docker-nätet (app-sandbox har httpx).
SPEND=$(docker compose exec -T -e MK="$MK" -e VK="$VK" app-sandbox python -c "
import os, httpx
h = {'Authorization': 'Bearer ' + os.environ['MK']}
try:
    i = httpx.get('http://litellm:4000/key/info', headers=h, params={'key': os.environ['VK']}, timeout=15).json().get('info', {})
    print(round(float(i.get('spend') or 0), 2))
except Exception:
    print('ERR')
" 2>/dev/null | tr -d '\r')

TS=$(date -u +%FT%TZ)
if [ "$SPEND" = "ERR" ] || [ -z "$SPEND" ]; then
  echo "$TS spend=UNKNOWN (kunde inte läsa LiteLLM)" >> "$LOG"
  exit 0
fi
echo "$TS spend=\$$SPEND threshold=\$$THRESHOLD" >> "$LOG"

over=$(awk -v s="$SPEND" -v t="$THRESHOLD" 'BEGIN{print (s+0 >= t+0) ? 1 : 0}')
prev=$(cat "$STATE" 2>/dev/null || echo 0)
echo "$over" > "$STATE"

# Larma BARA vid passagen upp (prev=under → now=över). Nollställs automatiskt när
# spend faller under tröskeln igen (t.ex. efter 30d budget-reset) → kan larma på nytt.
if [ "$over" = "1" ] && [ "$prev" != "1" ]; then
  MSG="FormA(I) budget-larm: LiteLLM-spend \$$SPEND har passerat tröskeln \$$THRESHOLD (tak \$200, 30d auto-reset). Bevaka takten — överväg att tillfälligt sänka öppna lanen från Opus till formai-cloud om det skenar. ($TS)"
  echo "ALERT $MSG" >> "$LOG"

  # (2) Obslog/admin-vy. Inifrån nätet → ingen Cloudflare-auth, ingen admin-nyckel (som frontend).
  docker compose exec -T -e MSG="$MSG" app-sandbox python -c "
import os, httpx
try:
    httpx.post('http://localhost:8090/clientlog',
               json={'level': 'error', 'stage': 'budget.alert', 'message': os.environ['MSG'], 'app_id': None},
               timeout=10)
except Exception:
    pass
" >/dev/null 2>&1 || true

  # (3) Valfri push-webhook (Teams Workflows / Slack / e-post-gateway).
  if [ -n "$WEBHOOK" ]; then
    docker compose exec -T -e WEBHOOK="$WEBHOOK" -e MSG="$MSG" app-sandbox python -c "
import os, httpx
try:
    httpx.post(os.environ['WEBHOOK'], json={'text': os.environ['MSG']}, timeout=15)
except Exception:
    pass
" >/dev/null 2>&1 || true
  fi
fi
