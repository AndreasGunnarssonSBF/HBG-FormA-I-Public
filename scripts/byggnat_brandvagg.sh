#!/usr/bin/env bash
# Byggnätet får inte öppna anslutningar till värden (2026-11-22, LOGG #179).
#
# Varför: build-net är `internal: true` sedan #172, så byggen når inte internet. Men nätets
# gateway är värden själv, och från en buildbox gick det fortfarande att nå värdens SSH (22),
# mätt 2026-11-22. Ett bygge kör främmande kod (npm-paketens install-skript), och den koden
# ska inte kunna knacka på värdens tjänster.
#
# Regeln: allt NYTT från byggnätets subnät till värden (INPUT) släpps inte. Svar på
# anslutningar som värden själv öppnat påverkas inte (de är ESTABLISHED). npm-proxyns väg ut
# går via npm-ut-net och FORWARD, inte INPUT, och påverkas inte heller.
#
# Subnätet är inte låst i compose och kan bytas när nätet skapas om. Därför läses det varje
# gång, och regler för gamla subnät tas bort. Skriptet är idempotent och körs som root från
# /etc/cron.d/formai-byggnat vid omstart och var femte minut (iptables sparas inte vid omstart).
#
# Rollback: ta bort cron-filen och kör  BORT=1 scripts/byggnat_brandvagg.sh
#
# Serverfunktionernas nät (2026-11-22) får samma spärr med ett eget märke, så att de två
# körningarna inte tar bort varandras regler:
#   NAT=formai_fn-net MARK=formai-fnnat scripts/byggnat_brandvagg.sh
set -euo pipefail

NAT="${NAT:-formai_build-net}"
MARK="${MARK:-formai-byggnat}"

ta_bort_alla() {
  { iptables -S INPUT | grep -- "--comment $MARK" || true; } | sed 's/^-A /-D /' | while read -r r; do
    # shellcheck disable=SC2086
    iptables $r
  done
}

if [ "${BORT:-0}" = "1" ]; then
  ta_bort_alla
  echo "$(date -Is) byggnätets spärr borttagen"
  exit 0
fi

SUBNAT="$(docker network inspect "$NAT" --format '{{range .IPAM.Config}}{{.Subnet}} {{end}}' 2>/dev/null | awk '{print $1}')"
if [ -z "$SUBNAT" ]; then
  echo "$(date -Is) $NAT finns inte – inget att spärra"
  exit 0
fi

# Regler för ett tidigare subnät (nätet har skapats om) tas bort.
{ iptables -S INPUT | grep -- "--comment $MARK" | grep -v -- "-s $SUBNAT " || true; } | sed 's/^-A /-D /' | while read -r r; do
  # shellcheck disable=SC2086
  iptables $r
  echo "$(date -Is) gammal regel borttagen: $r"
done

REGEL=(-s "$SUBNAT" -m conntrack --ctstate NEW -m comment --comment "$MARK" -j DROP)
if ! iptables -C INPUT "${REGEL[@]}" 2>/dev/null; then
  iptables -I INPUT 1 "${REGEL[@]}"
  echo "$(date -Is) spärr satt: nya anslutningar från $SUBNAT till värden släpps inte"
fi
