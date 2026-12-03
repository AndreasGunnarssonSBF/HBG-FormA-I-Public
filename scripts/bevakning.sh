#!/usr/bin/env bash
# =============================================================================
#  Omvärldsbevakning — kör bevakningsmotorn (policy/app/bevakning.py) för alla
#  aktiva profiler i config/bevakning/ vars kadens gäller i dag.
#
#  Körs av cron på VÄRDEN varje morgon:
#     30 6 * * *  /opt/formai/scripts/bevakning.sh >> /opt/formai/bevakning.log 2>&1
#
#  Direktnotisen (sedan 2026-10-01) — varje timme 07–18 på vardagar, bara profiler med
#  direkt_troskel. Rör inte morgonens utskick; morgonen återanvänder bedömningarna:
#     5 7-18 * * 1-5  /opt/formai/scripts/bevakning.sh --direkt >> /opt/formai/bevakning-direkt.log 2>&1
#
#  Ersätter n8n-flödet "Omvärldsbevakning EVENT" (FormaiEvents0001). Kör aldrig båda
#  samtidigt — då kommer varje träff två gånger. Övertagandet gjordes så här:
#     1. scripts/bevakning.sh --profil=event --fro   (allt n8n redan skickat = sett)
#     2. avaktivera n8n-flödet, lägg in cron-raden ovan
#
#  Felsök utan att något skickas:
#     scripts/bevakning.sh --profil=event --torr --alla-poster
#
#  Varför på värden och inte som en tråd i policy-tjänsten? Samma skäl som för
#  livscykelvakten och gallringen: ett utskick till riktiga människor ska inte
#  kunna triggas av en webbförfrågan.
#
#  Exitkod: 0 = utan anmärkning · 2 = kräver en människa (larm, död källa, leverans
#  som inte gick fram, trasig profilfil) · 1 = kunde inte köra.
# =============================================================================
set -uo pipefail

REPO="${REPO:-/opt/formai}"
POLICY="${POLICY:-formai-policy-1}"

cd "$REPO" || { echo "hittar inte $REPO"; exit 1; }

echo "=== bevakning $(date -Iseconds) ==="
docker exec -i "$POLICY" python -m app.bevakning_kor "$@"
rc=$?

if [ $rc -eq 2 ]; then
  echo "ANMÄRKNING — se listan ovan (larm, död källa eller leverans som inte gick fram)"
fi
exit $rc
