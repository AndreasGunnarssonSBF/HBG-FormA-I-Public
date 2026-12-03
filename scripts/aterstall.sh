#!/usr/bin/env bash
# =============================================================================
#  Återställ en volym från backup.sh (kodgenomgången 2026-11-21, F-DRI-01).
#
#    scripts/aterstall.sh --kontroll <datum>            kontrollera MANIFEST (sha256)
#    scripts/aterstall.sh <datum> <volym>               återställ till NY volym <volym>_aterstalld
#    scripts/aterstall.sh <datum> <volym> --skriv-over  skriv över den riktiga volymen
#                                                       (stoppa tjänsten först!)
#    scripts/aterstall.sh <datum> postgres              läs in postgres.sql.gz (skriver över)
#
#  Standard är att återställa till en NY volym, så att man kan titta innan man byter.
#  Se RUNBOOK_backup_aterstallning.md för hela förloppet.
# =============================================================================
set -euo pipefail
PROJEKT="${PROJEKT:-formai}"
BACKUP_DIR="${BACKUP_DIR:-/opt/formai/backup/natt}"
PG_CONTAINER="${PG_CONTAINER:-${PROJEKT}-postgres-1}"
PY_IMAGE="${PY_IMAGE:-python:3.12-slim}"

if [ "${1:-}" = "--kontroll" ]; then
  K="$BACKUP_DIR/${2:?datum}"
  ( cd "$K" && while read -r sum _ f; do
      [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$sum" ] && echo "ok   $f" || { echo "FEL  $f"; exit 1; }
    done < MANIFEST.txt )
  exit 0
fi

DATUM="${1:?datum (YYYY-MM-DD)}"; VOL="${2:?volym}"; LAGE="${3:-}"
K="$BACKUP_DIR/$DATUM"

if [ "$VOL" = "postgres" ]; then
  echo "Läser in $K/postgres.sql.gz i $PG_CONTAINER (skriver över LiteLLM:s databas)."
  gunzip -c "$K/postgres.sql.gz" | docker exec -i "$PG_CONTAINER" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -q'
  exit 0
fi

if [ "$LAGE" = "--skriv-over" ]; then MALVOL="${PROJEKT}_${VOL}"; else MALVOL="${PROJEKT}_${VOL}_aterstalld"; fi
docker volume create "$MALVOL" >/dev/null
docker run --rm --network none -v "$MALVOL:/v" -v "$K:/b:ro" "$PY_IMAGE" python -c "
import tarfile, os, shutil
for n in os.listdir('/v'):
    p = os.path.join('/v', n)
    shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
with tarfile.open('/b/$VOL.tgz') as t:
    t.extractall('/v', filter='data')
print('återställd:', sum(len(f) for _, _, f in os.walk('/v')), 'filer')"
echo "Klart: $MALVOL"
[ "$LAGE" = "--skriv-over" ] || echo "Titta i volymen, och byt sedan enligt RUNBOOK_backup_aterstallning.md."
