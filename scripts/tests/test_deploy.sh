#!/usr/bin/env bash
# Prov för scripts/deploy.sh. Kör: bash scripts/tests/test_deploy.sh
# - Torrkörningen visar compose-filerna i exakt rätt ordning, med sso-filen sist, och kör ingenting.
# - Med låtsas-docker/-git på PATH: rätt slutkod vid lyckad körning, vid forma-ui-prod med fel
#   middleware-kedja (LOGG #222), vid andra avvikande traefik-etiketter, vid byggfel och pull-fel.
#   $ i containern mot $$ i config räknas som lika.
# - Med riktig `docker compose config` (om docker finns): skriptets ordning ger SSO-kedjan, och
#   ordningen från 2026-12-03 (sso före cutover) ger bara strip-identity – ordningen är skyddet.
set -uo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
SKRIPT="$REPO/scripts/deploy.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

GODKANDA=0 FEL=0
ok()  { echo "ok   $1"; GODKANDA=$((GODKANDA + 1)); }
nej() { echo "FEL  $1"; FEL=$((FEL + 1)); }
lika() { if [ "$2" = "$3" ]; then ok "$1"; else nej "$1 (väntade '$3', fick '$2')"; fi; }
innehaller() { if grep -qF -- "$3" <<<"$2"; then ok "$1"; else nej "$1 (saknar '$3')"; fi; }

RATT_KEDJA='strip-identity@docker,sso@docker,sso-headers@docker,training-gate@docker'
RATT_F='-f docker-compose.yml -f deploy/skapa/compose.skapa.yml -f deploy/cutover/compose.forma-ui.yml -f deploy/felfixare/compose.felfixare.yml -f deploy/lyssna/compose.lyssna.yml -f deploy/sso/compose.sso.yml'

# --- låtsas-docker och -git ---------------------------------------------------------------------
STUB="$TMP/stub"; mkdir -p "$STUB/bin"
cat > "$STUB/bin/docker" <<'SH'
#!/usr/bin/env bash
echo "docker $*" >> "$STUB/logg"
case " $* " in
  *" config --format json "*) cat "$STUB/config.json" ;;
  *" ps -q "*) echo "id-${@: -1}" ;;
  " inspect "*) cat "$STUB/inspect-$2.json" ;;
  *" build "*) [ -z "${STUB_BYGGFEL:-}" ] || exit 1 ;;
  *" up "*) : ;;
  *) echo "okänt docker-anrop: $*" >&2; exit 99 ;;
esac
SH
cat > "$STUB/bin/git" <<'SH'
#!/usr/bin/env bash
echo "git $*" >> "$STUB/logg"
[ -z "${STUB_GITFEL:-}" ] || exit 1
if [ "$1" = diff ] && [ -n "${STUB_LOKAL_ANDRING:-}" ]; then exit 1; fi
exit 0
SH
cat > "$STUB/bin/sudo" <<'SH'
#!/usr/bin/env bash
echo "sudo $*" >> "$STUB/logg"
[ -z "${STUB_SUDOFEL:-}" ] || exit 1
[ "$1" = -n ] && [ "$2" = install ] && cp "${@: -2:1}" "${@: -1}"
SH
chmod +x "$STUB/bin/docker" "$STUB/bin/git" "$STUB/bin/sudo"

# Katalog med compose-filerna (tomma) men utan scripts/deploy.sh, så att skriptet inte exec:ar om sig.
KAT="$TMP/katalog"; mkdir -p "$KAT/deploy/skapa" "$KAT/deploy/cutover" "$KAT/deploy/felfixare" "$KAT/deploy/lyssna" "$KAT/deploy/sso"
for f in docker-compose.yml deploy/skapa/compose.skapa.yml deploy/cutover/compose.forma-ui.yml \
         deploy/felfixare/compose.felfixare.yml deploy/lyssna/compose.lyssna.yml deploy/sso/compose.sso.yml; do
  : > "$KAT/$f"
done

config() { # $1 = forma-ui-prod middlewares i config
  cat > "$STUB/config.json" <<JSON
{"name": "formai", "services": {
  "forma-ui": {"labels": {"traefik.enable": "true",
    "traefik.http.routers.forma-ui-prod.middlewares": "$1",
    "traefik.http.routers.forma-ui-prod.rule": "Host(\`forma.formai.example\`)",
    "com.example.ovrigt": "rörs inte"}},
  "app-sandbox": {"labels": {"traefik.enable": "true",
    "traefik.http.routers.apps-ursprung.rule": "HostRegexp(\`^[a-z0-9-]+-app\\\\.formai.example\$\$\`)"}}
}}
JSON
}
inspect() { # $1 = tjänst, $2 = JSON-objekt med etiketter
  echo "[{\"Name\": \"/formai-$1-1\", \"Config\": {\"Labels\": $2}}]" > "$STUB/inspect-id-$1.json"
}
FORMA_RATT="{\"traefik.enable\": \"true\", \"traefik.http.routers.forma-ui-prod.middlewares\": \"$RATT_KEDJA\", \"traefik.http.routers.forma-ui-prod.rule\": \"Host(\`forma.formai.example\`)\", \"com.docker.compose.service\": \"forma-ui\"}"
SANDBOX_RATT='{"traefik.enable": "true", "traefik.http.routers.apps-ursprung.rule": "HostRegexp(`^[a-z0-9-]+-app\\.formai.example$`)"}'   # JSON \\ = ett \ som i config

kor_stub() { # kör skriptet skarpt mot låtsasverktygen; sätter UT och KOD
  rm -f "$STUB/logg"
  UT="$(env STUB="$STUB" PATH="$STUB/bin:$PATH" FORMAI_KATALOG="${KATALOG_PROV:-$KAT}" FORMAI_DEPLOY_DRAGIT= \
        FORMAI_FELFIXARKOPIA="$TMP/sbin/formai-deploy" FORMAI_FELFIXARKOPIA_SSH="$TMP/sbin/felfixare-deploy" \
        bash "$SKRIPT" "$@" 2>&1)"
  KOD=$?
}

# --- 1. torrkörning ----------------------------------------------------------------------------
rm -f "$STUB/logg"
UT="$(env STUB="$STUB" PATH="$STUB/bin:$PATH" bash "$SKRIPT" --torr forma-ui policy 2>&1)"; KOD=$?
lika "torr: slutkod 0" "$KOD" 0
innehaller "torr: build med filerna i rätt ordning" "$UT" "+ docker compose $RATT_F build forma-ui policy"
innehaller "torr: up -d --no-deps med filerna i rätt ordning" "$UT" "+ docker compose $RATT_F up -d --no-deps forma-ui policy"
innehaller "torr: git pull --ff-only först" "$(head -2 <<<"$UT")" "+ git pull --ff-only"
innehaller "torr: kontrollen visas" "$UT" "config --format json"
if [ -e "$STUB/logg" ]; then nej "torr: kör ingenting (låtsasverktygen anropades)"; else ok "torr: kör ingenting"; fi
sista_f="$(grep -m1 ' up -d ' <<<"$UT" | grep -oE -- '-f [^ ]+' | tail -1)"
lika "torr: sso-filen är sista -f" "$sista_f" "-f deploy/sso/compose.sso.yml"

UT="$(bash "$SKRIPT" --torr 2>&1)"; KOD=$?
lika "utan tjänst: slutkod 2" "$KOD" 2
UT="$(bash "$SKRIPT" --okand forma-ui 2>&1)"; KOD=$?
lika "okänd flagga: slutkod 2" "$KOD" 2

# --- 2. lyckad körning, $ mot $$ ---------------------------------------------------------------
config "$RATT_KEDJA"; inspect forma-ui "$FORMA_RATT"; inspect app-sandbox "$SANDBOX_RATT"
kor_stub forma-ui app-sandbox
lika "lyckad: slutkod 0" "$KOD" 0
innehaller "lyckad: kedjan rapporteras" "$UT" "OK   formai-forma-ui-1: traefik.http.routers.forma-ui-prod.middlewares=$RATT_KEDJA"
innehaller "lyckad: \$\$ i config = \$ i containern" "$UT" "OK   formai-app-sandbox-1: 2 traefik-etiketter stämmer"
anrop="$(cat "$STUB/logg")"
innehaller "lyckad: git pull --ff-only kördes" "$anrop" "git pull --ff-only"
innehaller "lyckad: up med rätt ordning" "$anrop" "docker compose $RATT_F up -d --no-deps forma-ui app-sandbox"
bygg_rad="$(grep -n ' build ' "$STUB/logg" | cut -d: -f1)"; up_rad="$(grep -n ' up ' "$STUB/logg" | cut -d: -f1)"
if [ -n "$bygg_rad" ] && [ "$bygg_rad" -lt "$up_rad" ]; then ok "lyckad: bygget före up"; else nej "lyckad: bygget före up"; fi

kor_stub --kontrollera forma-ui
lika "--kontrollera: slutkod 0" "$KOD" 0
if grep -qE 'git pull| build | up ' "$STUB/logg"; then nej "--kontrollera: bara läsning"; else ok "--kontrollera: bara läsning"; fi

# --- 3. händelsen 2026-12-03: kedjan blev bara strip-identity ----------------------------------
inspect forma-ui "{\"traefik.enable\": \"true\", \"traefik.http.routers.forma-ui-prod.middlewares\": \"strip-identity@docker\", \"traefik.http.routers.forma-ui-prod.rule\": \"Host(\`forma.formai.example\`)\"}"
kor_stub app-sandbox
lika "fel kedja: slutkod 10 (även när forma-ui inte startades om)" "$KOD" 10
innehaller "fel kedja: tydligt STOPP" "$UT" "STOPP: traefik.http.routers.forma-ui-prod.middlewares på formai-forma-ui-1"
innehaller "fel kedja: varnar för öppen forma" "$UT" "ÖPPEN UTAN INLOGGNING"
if grep -qE ' (up|stop|down|rm) ' <(grep -v 'up -d --no-deps app-sandbox' "$STUB/logg"); then nej "fel kedja: ingen återställning"; else ok "fel kedja: ingen återställning"; fi

# --- 4. annan traefik-etikett avviker / saknas -------------------------------------------------
inspect forma-ui "$FORMA_RATT"
inspect app-sandbox '{"traefik.enable": "true", "traefik.http.routers.apps-ursprung.rule": "HostRegexp(`fel`)"}'
kor_stub app-sandbox
lika "avvikande etikett: slutkod 11" "$KOD" 11
innehaller "avvikande etikett: nyckeln visas" "$UT" "traefik.http.routers.apps-ursprung.rule"
inspect app-sandbox '{"traefik.enable": "true"}'
kor_stub app-sandbox
lika "saknad etikett: slutkod 11" "$KOD" 11
innehaller "saknad etikett: (saknas) visas" "$UT" "container: (saknas)"

# --- 5. bygg- och pull-fel ----------------------------------------------------------------------
inspect app-sandbox "$SANDBOX_RATT"
STUB_BYGGFEL=1 kor_stub app-sandbox
lika "byggfel: slutkod 4" "$KOD" 4
if grep -q ' up ' "$STUB/logg"; then nej "byggfel: ingen up"; else ok "byggfel: ingen up"; fi
STUB_GITFEL=1 kor_stub app-sandbox
lika "pull-fel: slutkod 3" "$KOD" 3
if grep -q '^docker' "$STUB/logg"; then nej "pull-fel: ingen docker"; else ok "pull-fel: ingen docker"; fi

# --- 6. felfixarens root-ägda kopior hålls i takt (LOGG #226) ----------------------------------
# Katalog MED skripten: efter pullen installeras en kopia som skiljer sig, sedan exec:ar skriptet
# om sig (FORMAI_DEPLOY_DRAGIT=1) och kör vidare som vanligt.
KAT2="$TMP/katalog2"; cp -R "$KAT" "$KAT2"; mkdir -p "$KAT2/scripts" "$KAT2/agent-fixer/scripts" "$TMP/sbin"
cp "$SKRIPT" "$KAT2/scripts/deploy.sh"
echo "felfixare ny" > "$KAT2/agent-fixer/scripts/felfixare_deploy.sh"
inspect app-sandbox "$SANDBOX_RATT"
echo "gammal" > "$TMP/sbin/formai-deploy"; echo "felfixare gammal" > "$TMP/sbin/felfixare-deploy"
KATALOG_PROV="$KAT2" kor_stub app-sandbox
lika "kopior: slutkod 0" "$KOD" 0
if cmp -s "$SKRIPT" "$TMP/sbin/formai-deploy"; then ok "kopior: formai-deploy = main"; else nej "kopior: formai-deploy = main"; fi
lika "kopior: felfixare-deploy = main" "$(cat "$TMP/sbin/felfixare-deploy")" "felfixare ny"
innehaller "kopior: säger att den installerat om" "$UT" "installerad om (scripts/deploy.sh ändrades i main)"
pull_rad="$(grep -n 'git pull' "$STUB/logg" | cut -d: -f1)"; sudo_rad="$(grep -n '^sudo' "$STUB/logg" | head -1 | cut -d: -f1)"
if [ -n "$sudo_rad" ] && [ "$pull_rad" -lt "$sudo_rad" ]; then ok "kopior: efter pullen"; else nej "kopior: efter pullen"; fi

KATALOG_PROV="$KAT2" kor_stub app-sandbox
if grep -q '^sudo' "$STUB/logg"; then nej "kopior: lika → ingen sudo"; else ok "kopior: lika → ingen sudo"; fi

echo "gammal" > "$TMP/sbin/formai-deploy"
STUB_LOKAL_ANDRING=1 KATALOG_PROV="$KAT2" kor_stub app-sandbox
if grep -q '^sudo' "$STUB/logg"; then nej "kopior: lokal ändring → ingen install"; else ok "kopior: lokal ändring → ingen install"; fi
innehaller "kopior: lokal ändring varnas" "$UT" "VARNING: scripts/deploy.sh har lokala ändringar"

STUB_SUDOFEL=1 KATALOG_PROV="$KAT2" kor_stub app-sandbox
lika "kopior: sudo-fel stoppar inte driftsättningen" "$KOD" 0
innehaller "kopior: sudo-fel ger kommandot" "$UT" "sudo install -o root -g root -m 755"

rm -f "$TMP/sbin/formai-deploy" "$TMP/sbin/felfixare-deploy"
KATALOG_PROV="$KAT2" kor_stub app-sandbox
if grep -q '^sudo' "$STUB/logg" || [ -e "$TMP/sbin/formai-deploy" ]; then nej "kopior: saknas → skapas inte"; else ok "kopior: saknas → skapas inte"; fi

# Felfixarens väg (FORMAI_DEPLOY_DRAGIT satt utifrån) rör aldrig kopiorna.
echo "gammal" > "$TMP/sbin/formai-deploy"; rm -f "$STUB/logg"
env STUB="$STUB" PATH="$STUB/bin:$PATH" FORMAI_KATALOG="$KAT2" FORMAI_DEPLOY_DRAGIT=1 \
  FORMAI_FELFIXARKOPIA="$TMP/sbin/formai-deploy" bash "$SKRIPT" app-sandbox >/dev/null 2>&1
if grep -qE '^sudo|git pull' "$STUB/logg"; then nej "kopior: felfixarens väg rör dem inte"; else ok "kopior: felfixarens väg rör dem inte"; fi

# --- 7. riktig compose config: ordningen är skyddet -------------------------------------------
if command -v docker >/dev/null && docker compose version >/dev/null 2>&1 && command -v python3 >/dev/null; then
  for v in $(cat "$REPO"/docker-compose.yml "$REPO"/deploy/*/compose.*.yml | grep -oE '\$\{[A-Z0-9_]+:?\?' | grep -oE '[A-Z0-9_]+' | sort -u); do
    export "$v=prov"   # obligatoriska variabler får låtsasvärden; inget läses från en riktig .env
  done
  kedja() { # $@ = -f-argument
    (cd "$REPO" && docker compose --env-file /dev/null "$@" config --format json 2>/dev/null) \
      | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["forma-ui"]["labels"].get("traefik.http.routers.forma-ui-prod.middlewares",""))'
  }
  read -r -a SKRIPTETS_F <<<"$(bash "$SKRIPT" --torr forma-ui | grep -m1 ' up -d ' | sed -e 's/^+ docker compose //' -e 's/ up -d .*//')"
  lika "compose: skriptets ordning ger SSO-kedjan" "$(kedja "${SKRIPTETS_F[@]}")" "$RATT_KEDJA"
  lika "compose: ordningen 2026-12-03 (sso före cutover) ger bara strip-identity" \
    "$(kedja -f docker-compose.yml -f deploy/skapa/compose.skapa.yml -f deploy/sso/compose.sso.yml -f deploy/cutover/compose.forma-ui.yml -f deploy/felfixare/compose.felfixare.yml -f deploy/lyssna/compose.lyssna.yml)" \
    "strip-identity@docker"
else
  echo "hoppar  riktig compose config (docker compose eller python3 saknas)"
fi

echo
echo "$GODKANDA godkända, $FEL fel"
[ "$FEL" = 0 ]
