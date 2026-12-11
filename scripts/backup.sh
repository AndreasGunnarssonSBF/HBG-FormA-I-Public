#!/usr/bin/env bash
# =============================================================================
#  Nattlig backup av FormA(I):s data (kodgenomgången 2026-11-21, F-DRI-01).
#
#  Före detta fanns INGEN backup-rutin för volymerna (SUPPORT_UNDERLAG: "ingen rutin
#  är beskriven"). Det här skriptet tar en konsistent kopia av allt som inte går att
#  återskapa och sparar den i $BACKUP_DIR/<datum>/:
#
#    * <volym>.tgz  för varje datavolym. SQLite-filer (*.db, *.sqlite) kopieras med
#      SQLite:s eget backup-API – en vanlig filkopia av en databas som skrivs i kan bli
#      trasig. Allt annat kopieras som det är.
#    * postgres.sql.gz  via pg_dump (LiteLLM:s nycklar, budgetar, kostnadsloggar).
#    * MANIFEST.txt  med sha256 och storlek per fil – används av aterstall.sh --kontroll.
#
#  Hoppas över (går att ladda ned/bygga igen): models, ollama, buildwork, och pgdata som
#  rå volym (pg_dump ersätter den).
#
#  Cron (på servern, som ubuntu):
#     30 2 * * *  /opt/formai/scripts/backup.sh >> /opt/formai/backup.log 2>&1
#
#  ⚠️ En backup på samma disk skyddar mot misstag och trasiga databaser, INTE mot att
#  servern försvinner. Sätt BACKUP_KOPIA (rsync-mål, t.ex. en annan volym eller
#  en lagringsyta hos organisationen) – annars skriver skriptet en varning varje natt.
#  Återställning: scripts/aterstall.sh, se RUNBOOK_backup_aterstallning.md.
#  Provat lokalt 2026-11-21: SQLite i WAL-läge + filer → backup → --kontroll → återställning.
# =============================================================================
set -euo pipefail

PROJEKT="${PROJEKT:-formai}"
BACKUP_DIR="${BACKUP_DIR:-/opt/formai/backup/natt}"
BEHALL_DAGAR="${BEHALL_DAGAR:-14}"
VOLYMER="${VOLYMER:-appdata felfixare-data lyssnadata n8ndata projekt rag trainingdata}"
PG_CONTAINER="${PG_CONTAINER:-${PROJEKT}-postgres-1}"
PY_IMAGE="${PY_IMAGE:-python:3.12-slim}"      # finns redan på servern (basimage för tjänsterna)
DATUM="$(date +%F)"
MAL="$BACKUP_DIR/$DATUM"

logg() { echo "[$(date '+%F %T')] backup: $*"; }
mkdir -p "$MAL"
logg "start → $MAL"

# Kopiera en volym till en tgz. Körs i en engångscontainer utan nät.
read -r -d '' KOPIERA <<'PY' || true
import os, shutil, sqlite3, sys, tarfile, tempfile
src, dst = "/v", sys.argv[1]
tmp = tempfile.mkdtemp()
DB = (".db", ".sqlite", ".sqlite3")
klara = set()
# 1) Databaserna först, med SQLite:s backup-API (konsistent även mitt i en skrivning).
for rot, _, filer in os.walk(src):
    for f in filer:
        if f.endswith(DB):
            a = os.path.join(rot, f)
            b = os.path.join(tmp, os.path.relpath(a, src))
            os.makedirs(os.path.dirname(b), exist_ok=True)
            try:
                with sqlite3.connect(a) as k, sqlite3.connect(b) as m:
                    k.backup(m)
                klara.add(a)
            except sqlite3.Error as e:
                print(f"  varning: {a} gick inte att läsa som SQLite ({e}) – kopieras som fil med -wal/-shm")
# 2) Allt annat. -wal/-shm hoppas bara över för databaser som backup-API:t klarade.
for rot, _, filer in os.walk(src):
    for f in filer:
        a = os.path.join(rot, f)
        if a in klara:
            continue
        if f.endswith(("-wal", "-shm")) and a.rsplit("-", 1)[0] in klara:
            continue
        b = os.path.join(tmp, os.path.relpath(a, src))
        os.makedirs(os.path.dirname(b), exist_ok=True)
        shutil.copy2(a, b)
# 3) Ägare och rättigheter som i volymen (2026-12-10). copy2 och backup-API:t skriver som root,
#    och utan detta blev allt root:root i arkivet. Efter en återställning kunde app-sandbox
#    (uid 1000) då inte skriva i /apps (första riktiga återställningen, testservern).
import stat
for rot, mappar, filer in os.walk(src):
    for n in [""] + mappar + filer:
        a = os.path.join(rot, n) if n else rot
        b = os.path.join(tmp, os.path.relpath(a, src))
        if not os.path.lexists(b):
            continue
        s = os.lstat(a)
        os.chown(b, s.st_uid, s.st_gid, follow_symlinks=False)
        if not stat.S_ISLNK(s.st_mode):
            os.chmod(b, stat.S_IMODE(s.st_mode))
with tarfile.open(dst, "w:gz") as t:
    t.add(tmp, arcname=".")
print(f"  {len(klara)} SQLite-databaser via backup-API")
PY

fel=0
for v in $VOLYMER; do
  vol="${PROJEKT}_${v}"
  if ! docker volume inspect "$vol" >/dev/null 2>&1; then
    logg "hoppar över $vol (finns inte)"; continue
  fi
  # Utan :ro – SQLite i WAL-läge måste kunna skapa -shm även för att läsa. Inget annat skrivs.
  if docker run --rm --network none -v "$vol:/v" -v "$MAL:/b" "$PY_IMAGE" \
       python -c "$KOPIERA" "/b/$v.tgz"; then
    logg "ok $v ($(du -h "$MAL/$v.tgz" | cut -f1))"
  else
    logg "FEL $v"; fel=1
  fi
done

if docker inspect "$PG_CONTAINER" >/dev/null 2>&1; then
  if docker exec "$PG_CONTAINER" sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > "$MAL/postgres.sql.gz"; then
    logg "ok postgres ($(du -h "$MAL/postgres.sql.gz" | cut -f1))"
  else
    logg "FEL postgres"; fel=1
  fi
else
  logg "hoppar över postgres ($PG_CONTAINER kör inte)"
fi

( cd "$MAL" && for f in *; do [ "$f" = MANIFEST.txt ] || printf '%s  %s  %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$(stat -c %s "$f")" "$f"; done ) > "$MAL/MANIFEST.txt"

# Gallring av gamla nätter (bara kataloger som ser ut som datum).
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -name '20??-??-??' -mtime +"$BEHALL_DAGAR" -exec rm -rf {} + || true

if [ -n "${BACKUP_KOPIA:-}" ]; then
  rsync -a --delete "$BACKUP_DIR/" "$BACKUP_KOPIA/" && logg "kopierad till $BACKUP_KOPIA" || { logg "FEL kopiering till $BACKUP_KOPIA"; fel=1; }
fi

# Krypterad kopia för hämtning till organisationens OneDrive (2026-11-21, LOGG #140).
# Servern kan inte nå M365; en administratörs dator hämtar i stället den krypterade filen
# (tools/hamta_backup.ps1, schemalagd varje morgon). Krypterat med age mot en PUBLIK
# nyckel – den privata finns aldrig på servern, så en läckt kopia är oläsbar.
# Innehållet har personuppgifter (förbindelser, transkript, appdata): okrypterat lämnar
# det aldrig servern. Sparar 3 nätter här; OneDrive-sidan sparar 7.
MOTTAGARE="${BACKUP_AGE_MOTTAGARE:-/opt/formai/config/backup_age_mottagare.txt}"
KRYPT_DIR="${KRYPT_DIR:-$(dirname "$BACKUP_DIR")/krypterad}"
if [ -f "$MOTTAGARE" ] && command -v age >/dev/null 2>&1; then
  mkdir -p "$KRYPT_DIR"
  ut="$KRYPT_DIR/formai-backup-$DATUM.tar.age"
  if tar -C "$BACKUP_DIR" -cf - "$DATUM" | age -R "$MOTTAGARE" -o "$ut.tmp" && mv "$ut.tmp" "$ut"; then
    logg "krypterad kopia: $ut ($(du -h "$ut" | cut -f1))"
  else
    rm -f "$ut.tmp"; logg "FEL krypterad kopia"; fel=1
  fi
  find "$KRYPT_DIR" -name 'formai-backup-*.tar.age' -mtime +3 -delete || true
elif [ -z "${BACKUP_KOPIA:-}" ]; then
  logg "VARNING: varken BACKUP_KOPIA eller krypterad kopia – backupen ligger bara på samma server"
fi

logg "klart (fel=$fel)"
exit "$fel"
