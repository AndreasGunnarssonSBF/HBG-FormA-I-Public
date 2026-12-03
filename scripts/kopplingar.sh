#!/usr/bin/env bash
# =============================================================================
#  Kopplingar — hämtar statistik från externa källor (Matomo, Search Console,
#  Ungapped …) till appars ./data. Bara kopplingar med `aktiv: true` i
#  config/kopplingar.yaml körs. Motor: app-sandbox/app/kopplingar.py.
#
#  Körs av cron på VÄRDEN varje natt:
#     15 5 * * *  /opt/formai/scripts/kopplingar.sh >> /opt/formai/kopplingar.log 2>&1
#
#  Prova en koppling utan att skriva något:
#     scripts/kopplingar.sh --koppling=kf-matomo --torr
#
#  Exitkod: 0 = ok · 2 = någon koppling misslyckades / konfigfel · 1 = kunde inte köra.
# =============================================================================
set -uo pipefail
REPO="${REPO:-/opt/formai}"
SANDBOX="${SANDBOX:-formai-app-sandbox-1}"
cd "$REPO" || { echo "hittar inte $REPO"; exit 1; }
echo "=== kopplingar $(date -Iseconds) ==="
# Utan -i: CLI:t läser ingen indata, och -i åt upp resten av ett skript som körde det (2026-10-05).
docker exec "$SANDBOX" python -m app.kopplingar_kor "$@"
