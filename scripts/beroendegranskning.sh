#!/usr/bin/env bash
# Veckans beroendegranskning (2026-11-23): kända sårbarheter i plattformens låsfiler.
#
#   cron (ubuntu): 45 6 * * 1 /opt/formai/scripts/beroendegranskning.sh >> /opt/formai/beroendegranskning.log 2>&1
#
# - pip-audit på varje requirements.lock (samma anrop som CI: --no-deps --disable-pip).
# - npm audit --package-lock-only, höga och kritiska, för forma-ui, supportportalen och byggboxens verktyg.
# Båda körs i slängbara containrar med images som redan är låsta till digest i våra Dockerfiler,
# som vår egen användare och med repot skrivskyddat. Bara paketnamn och versioner skickas ut
# (till PyPI/OSV och npm-registret), ingen kod och inga data.
#
# Resultatet går till policy (`python -m app.beroendegranskning`), och Driftläget visar
# kontrollen "Sårbarheter i beroendena". Den blir fel om granskningen uteblir i mer än 8 dagar.
set -u
cd "$(dirname "$0")/.." || exit 1
POLICY="${POLICY:-formai-policy-1}"
PIP_AUDIT_VERSION="2.10.1"
PY_IMG="$(grep -m1 -oE 'python:3\.12-slim@sha256:[0-9a-f]{64}' policy/Dockerfile)"
NODE_IMG="$(grep -m1 -oE 'node:22-alpine@sha256:[0-9a-f]{64}' "Överlämning/support-portal/Dockerfile")"
NPM_KATALOGER=(forma-ui "Överlämning/support-portal" build-runner/buildbox/toolchain)

# TORR=1: skriv ut rapporten i stället för att skicka den till policy (för prov).
skicka() { if [ "${TORR:-0}" = 1 ]; then cat; echo; else docker exec -i "$POLICY" python -m app.beroendegranskning; fi; }

UT="$(mktemp -d)"
trap 'rm -rf "$UT"' EXIT
echo "$(date -Is) beroendegranskning startar (python: ${PY_IMG:0:30}…, node: ${NODE_IMG:0:28}…)"
if [ -z "$PY_IMG" ] || [ -z "$NODE_IMG" ]; then
  echo '{"granskade": ["(inga)"], "fel": ["hittade inte de låsta imagenamnen i Dockerfilerna"]}' | skicka
  exit 1
fi

ANV="$(id -u):$(id -g)"
# --- Python: en container för alla låsfiler
find . -name requirements.lock -not -path '*/node_modules/*' | sed 's|^\./||' | sort > "$UT/pip-lista.txt"
docker run --rm --user "$ANV" -e HOME=/tmp -v "$PWD:/repo:ro" -v "$UT:/ut" -w /repo "$PY_IMG" sh -c '
  python -m venv /tmp/v >/ut/pip-install.log 2>&1 &&
  /tmp/v/bin/pip install -q --disable-pip-version-check "pip-audit==$0" >>/ut/pip-install.log 2>&1 || { echo installation > /ut/pip-trasig; exit 0; }
  while read -r l; do
    n=$(echo "$l" | tr "/" "_")
    /tmp/v/bin/pip-audit -r "$l" --no-deps --disable-pip --progress-spinner off -f json -o "/ut/pip_$n.json" >"/ut/pip_$n.log" 2>&1
    echo "$l $?" >> /ut/pip-status.txt
  done < /ut/pip-lista.txt' "$PIP_AUDIT_VERSION"

# --- npm: en container per katalog (svaret är JSON på stdout)
for d in "${NPM_KATALOGER[@]}"; do
  n=$(echo "$d" | tr '/' '_')
  if [ ! -f "$d/package-lock.json" ]; then echo "$d saknas" >> "$UT/npm-saknas.txt"; continue; fi
  docker run --rm --user "$ANV" -e HOME=/tmp -e npm_config_update_notifier=false -v "$PWD:/repo:ro" -w "/repo/$d" "$NODE_IMG" \
    npm audit --package-lock-only --json > "$UT/npm_$n.json" 2> "$UT/npm_$n.log"
  echo "$d $?" >> "$UT/npm-status.txt"
done

# --- Sammanställ och skicka in (stdlib; värden har python3)
python3 - "$UT" "${NPM_KATALOGER[@]}" <<'PY' | skicka
import json, os, sys
ut, npm_kataloger = sys.argv[1], sys.argv[2:]
granskade, fynd, fel = [], [], []

def las(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

if os.path.exists(os.path.join(ut, "pip-trasig")):
    fel.append("pip-audit gick inte att installera (se pip-install.log i körningen)")
else:
    status = {}
    if os.path.exists(os.path.join(ut, "pip-status.txt")):
        for rad in open(os.path.join(ut, "pip-status.txt"), encoding="utf-8"):
            fil, _, kod = rad.strip().rpartition(" ")
            status[fil] = kod
    for fil in open(os.path.join(ut, "pip-lista.txt"), encoding="utf-8").read().split():
        d = las(os.path.join(ut, "pip_" + fil.replace("/", "_") + ".json"))
        if not isinstance(d, dict):
            logg = os.path.join(ut, "pip_" + fil.replace("/", "_") + ".log")
            sista = open(logg, encoding="utf-8", errors="replace").read().strip().splitlines()[-1:] if os.path.exists(logg) else []
            fel.append(f"pip-audit {fil} (kod {status.get(fil, '?')}): {(sista or ['inget svar'])[0][:200]}")
            continue
        granskade.append(fil)
        for dep in d.get("dependencies", []):
            for v in dep.get("vulns", []):
                fynd.append({"fil": fil, "paket": dep.get("name"), "version": dep.get("version"),
                             "id": v.get("id"), "allvar": "", "fix": ",".join(v.get("fix_versions") or [])})

for kat in npm_kataloger:
    n = kat.replace("/", "_")
    if not os.path.exists(os.path.join(ut, f"npm_{n}.json")):
        continue
    d = las(os.path.join(ut, f"npm_{n}.json"))
    if not isinstance(d, dict) or "vulnerabilities" not in d:
        fel.append(f"npm audit {kat}: {str((d or {}).get('error', {}).get('summary', 'inget giltigt svar'))[:200]}")
        continue
    granskade.append(f"{kat}/package-lock.json")
    for namn, v in sorted(d["vulnerabilities"].items()):
        if v.get("severity") in ("high", "critical"):
            via = [x.get("source") or x.get("url") for x in v.get("via", []) if isinstance(x, dict)]
            fynd.append({"fil": f"{kat}/package-lock.json", "paket": namn, "version": v.get("range", ""),
                         "id": str(via[0]) if via else "", "allvar": v["severity"],
                         "fix": "ja" if v.get("fixAvailable") else "nej"})

if os.path.exists(os.path.join(ut, "npm-saknas.txt")):
    fel += [f"package-lock.json saknas: {r.strip()}" for r in open(os.path.join(ut, "npm-saknas.txt"), encoding="utf-8")]
print(json.dumps({"granskade": granskade or ["(inga)"], "fynd": fynd, "fel": fel}, ensure_ascii=False))
PY
KOD=${PIPESTATUS[1]}
echo "$(date -Is) beroendegranskning klar (kod $KOD: 0 = rent, 2 = fynd eller verktygsfel, 1 = trasig indata)"
exit "$KOD"
