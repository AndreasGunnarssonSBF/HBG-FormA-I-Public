#!/usr/bin/env bash
# =============================================================================
#  Livscykelvakt — påminner ägaren om appar ingen använder, och avvecklar dem
#  till slut. RADERAR ALDRIG: efter fristen blir appen avvecklad i AI-registret
#  och slutar vara publik. Koden och innehållet ligger kvar tills en beslutad
#  gallringsfrist säger annat (config/gallring.yaml, arkivbeslut krävs).
#
#  Körs av cron på VÄRDEN en gång per dygn, före gallringen:
#     15 3 * * *  /opt/formai/scripts/livscykelvakt.sh >> /opt/formai/livscykel.log 2>&1
#
#  TVÅ STEG, precis som gallringen:
#    1. Lägg in cron-raden NU utan flaggor → ren rapport i loggen varje natt.
#       Då ser man exakt vilka appar som skulle få brev, innan ett enda skickas.
#    2. När rapporten ser rimlig ut: sätt LIVSCYKEL_AKTIVERAD=true i .env och
#       lägg till --verkstall sist på cron-raden. BÅDA krävs för att något ska ske.
#
#  Frister (dygn, valfria i .env):
#     LIVSCYKEL_PAMINN_DAGAR=30     LIVSCYKEL_AVVECKLA_DAGAR=90
#
#  Varför på värden och inte som en tråd i policy-tjänsten? Samma skäl som för
#  integritetsvakten och gallringen: ett utskick till riktiga människor ska inte
#  kunna triggas av en webbförfrågan.
#
#  Exitkod: 0 = utan anmärkning · 2 = kräver en människa (app utan ägare, eller
#  mejl som inte gick fram) · 1 = kunde inte köra.
# =============================================================================
set -uo pipefail

REPO="${REPO:-/opt/formai}"
POLICY="${POLICY:-formai-policy-1}"

cd "$REPO" || { echo "hittar inte $REPO"; exit 1; }

docker exec -i "$POLICY" python -m app.livscykel_kor "$@"
rc=$?

if [ $rc -eq 2 ]; then
  echo "ANMÄRKNING — se listan ovan (app utan ägare eller mejl som inte gick fram)"
fi
exit $rc
