#!/usr/bin/env bash
# Självläkning (2026-11-21, LOGG #166): startar om en container som Docker själv har markerat
# som `unhealthy`.
#
# Varför: `restart: unless-stopped` hjälper bara när en container DÖR. Presidio kunde fastna i
# ett dödläge vid start (#157/#158): containern körde men svarade aldrig, och maskningen föll.
# Docker märker det via hälsokontrollen (unhealthy) men gör inget åt det.
#
# Varför ett skript på värden och inte i hälsovakten: hälsovakten körs i policy, som med flit
# saknar Docker-åtkomst (#139). Att ge policy eller en "autoheal"-container skrivrätt till
# docker.sock vore en försvagning. Det här skriptet körs av cron som samma användare som backupen.
#
# Gränser:
#   * bara containrar i compose-projektet ($PROJEKT) och bara de som Docker kallar `unhealthy`
#     (alltså bara tjänster MED hälsokontroll; övriga rörs aldrig),
#   * aldrig oauth2-redis (sessionerna ligger bara i minnet: en omstart loggar ut alla) eller
#     postgres (databasen; startas om av restart-policyn om den dör),
#   * högst MAX_PER_TIMME omstarter per container och timme; därefter ger skriptet upp och
#     loggar det, och hälsovaktens mejllarm får ta över.
#   * TORRKORNING=1 loggar vad som skulle göras men startar inte om något.
#
# Cron (var 2:a minut):  */2 * * * * /opt/formai/scripts/sjalvlakning.sh >> /opt/formai/sjalvlakning.log 2>&1
set -euo pipefail

PROJEKT="${PROJEKT:-formai}"
MAX_PER_TIMME="${MAX_PER_TIMME:-3}"
TILLSTAND="${TILLSTAND:-/opt/formai/.sjalvlakning_state}"   # i .gitignore, som de andra vakternas
TORRKORNING="${TORRKORNING:-0}"
ALDRIG="${ALDRIG:-oauth2-redis postgres}"

logg() { echo "[$(date '+%F %T')] sjalvlakning: $*"; }

touch "$TILLSTAND"
nu=$(date +%s)
# Behåll bara omstarter från den senaste timmen.
awk -v gr=$((nu - 3600)) '$2 >= gr' "$TILLSTAND" > "$TILLSTAND.tmp" && mv "$TILLSTAND.tmp" "$TILLSTAND"

docker ps --filter "label=com.docker.compose.project=$PROJEKT" --filter health=unhealthy \
  --format '{{.Names}} {{.Label "com.docker.compose.service"}}' |
while read -r namn tjanst; do
  [ -n "$namn" ] || continue
  for a in $ALDRIG; do
    if [ "$tjanst" = "$a" ]; then logg "$namn är unhealthy men startas aldrig om automatiskt ($tjanst)"; continue 2; fi
  done
  antal=$(awk -v n="$namn" '$1 == n' "$TILLSTAND" | wc -l)
  if [ "$antal" -ge "$MAX_PER_TIMME" ]; then
    logg "$namn är unhealthy men har redan startats om $antal gånger senaste timmen – ger upp (larmet tar över)"
    continue
  fi
  if [ "$TORRKORNING" = "1" ]; then
    logg "TORRKÖRNING: skulle starta om $namn (omstart $((antal + 1)) av $MAX_PER_TIMME denna timme)"
    continue
  fi
  logg "$namn är unhealthy – startar om (omstart $((antal + 1)) av $MAX_PER_TIMME denna timme)"
  if docker restart -t 20 "$namn" >/dev/null; then
    echo "$namn $nu" >> "$TILLSTAND"
    logg "$namn omstartad"
  else
    logg "FEL: omstarten av $namn misslyckades"
  fi
done
