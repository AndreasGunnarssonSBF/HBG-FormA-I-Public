#!/usr/bin/env bash
# =============================================================================
#  Intranät-synk — indexerar om intranätet (Exempelby kommuns intranät) i RAG.
#
#  Körs av cron på VÄRDEN en gång per dygn (natten, när ingen bygger):
#     0 4 * * *  /opt/formai/scripts/intranat_sync.sh >> /opt/formai/intranat_sync.log 2>&1
#
#  `app.intranat sync` gör en REN omindexering (full=True → _clear_project först),
#  så DB:n bloatar inte och inga dubbletter uppstår. Skriver till den durabla
#  volymen formai_rag (/app/rag/portalen.db). Frågevägen (sok_intranat)
#  påverkas bara under de ~2-3 min omindexeringen pågår — därför natten.
#
#  Kräver att policy får nå intranat.kommun.example (egress). Bekräftat OK i #93.
#  Motsvarar DoD-punkten "n8n schemalägger synka_intranat": vi kör den som
#  värd-cron i stället, samma mönster som gallring/integritetsvakt — policy har
#  redan direkt egress, så n8n behövs inte som mellanhand.
#
#  Exitkod: 0 = ok · annat = fel (syns i loggen).
# =============================================================================
set -uo pipefail

REPO="${REPO:-/opt/formai}"
POLICY="${POLICY:-formai-policy-1}"

cd "$REPO" || { echo "hittar inte $REPO"; exit 1; }

echo "=== intranät-synk $(date -Iseconds) ==="
docker exec -i "$POLICY" python -m app.intranat sync
rc=$?
echo "=== klar (rc=$rc) ==="
exit $rc
