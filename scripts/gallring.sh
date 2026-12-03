#!/usr/bin/env bash
# =============================================================================
#  Gallring — verkställer beslutade gallringsfrister och rapporterar vad som
#  saknar beslut.
#
#  Körs av cron på VÄRDEN en gång per dygn (natten, när ingen bygger):
#     30 3 * * *  /opt/formai/scripts/gallring.sh >> /opt/formai/gallring.log 2>&1
#
#  TVÅ STEG: lägg in raden ovan NU (ren rapport). När fristerna är beslutade och
#  `aktiverad: true` är satt i config/gallring.yaml — lägg då till `--verkstall`
#  sist på cron-raden. Båda spärrarna krävs för att något ska raderas.
#
#  Regelverket ligger i config/gallring.yaml. Så länge `aktiverad: false` står
#  kvar där är varje körning en TORRKÖRNING — skriptet kan alltså läggas in i
#  cron redan innan fristerna är beslutade, och börjar gallra först när någon
#  medvetet slår på det. Det är själva poängen: rapporten syns i loggen och på
#  /gallring från dag ett, så att man ser VAD som skulle gallras innan det sker.
#
#  Varför på värden och inte som en tråd i policy-tjänsten? Samma skäl som för
#  integritetsvakten: bara värden ser gatewayens konfiguration, och en radering
#  ska inte kunna triggas av en webbförfrågan.
#
#  Exitkod: 0 = utan anmärkning · 2 = AVVIKELSE · 1 = fel.
# =============================================================================
set -uo pipefail

REPO="${REPO:-/opt/formai}"
POLICY="${POLICY:-formai-policy-1}"

cd "$REPO" || { echo "hittar inte $REPO"; exit 1; }

# DRIFTFAKTA om de lager som gallras av ANDRA tjänster. Policy-tjänsten ser dem
# inte själv — den har medvetet varken databasåtkomst eller gatewayens config.
# Saknas en inställning trots att en frist är beslutad blir det en avvikelse.

# Gatewayens händelselogg (LiteLLM spend logs i postgres).
LITELLM_FRIST="$(grep -E '^[[:space:]]*maximum_spend_logs_retention_period:' \
                   litellm/config.yaml 2>/dev/null \
                 | head -1 | sed 's/.*: *//' | tr -d '"'"'"' ')"

# n8n:s körningshistorik (rensas av n8n själv när PRUNE är på).
N8N_PRUNE="$(grep -E '^[[:space:]]*-?[[:space:]]*EXECUTIONS_DATA_PRUNE' \
               docker-compose.yml deploy/*/*.yml 2>/dev/null \
             | grep -i 'true' | head -1 | sed 's/.*EXECUTIONS_DATA_/EXECUTIONS_DATA_/')"

{
  echo '{'
  printf '  "handelselogg_llm": "%s",\n' "${LITELLM_FRIST:-}"
  printf '  "n8n": "%s"\n' "${N8N_PRUNE:-}"
  echo '}'
} | docker exec -i "$POLICY" python -m app.gallring_kor "$@"
rc=$?

if [ $rc -eq 2 ]; then
  echo "AVVIKELSE — se https://forma.${FORMAI_DOMAIN:-formai.example}/gallring"
fi
exit $rc
