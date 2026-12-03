#!/bin/sh
# Körs i /work/<job> (buildbox-container, tom env, eget nät, non-root, read-only rootfs).
# Skriver "STAGE=<x>" sist på varje fas så runnern vet var det stod.
# Runtime-fel från rök-testet skrivs som "SMOKE-ERROR: <text>" (parsas av app-sandbox).
set -e
# bun-exporter (t.ex. Google AI Studio) kan ha avslutande kommatecken i package.json, som npm
# och vite 8 inte accepterar. Lagas i jobbkatalogens kopia, bara i filer som är ogiltig JSON.
node /opt/toolchain/laga_package_json.mjs || true
# Google AI Studio-exporter: AI Studios eget skript och Tailwind som AI Studio tillhandahåller
# själv. Lagas i kopian, bara under snäva villkor (se ai_studio.mjs).
node /opt/toolchain/ai_studio.mjs || true
# Exporter från andra vibe coding-plattformar (2026-11-23): Create React App och Next.js (t.ex. v0)
# byggs med vite. Bara i kopian och bara när appen saknar egen vite.config (se plattformar.mjs).
node /opt/toolchain/plattformar.mjs || true
echo "STAGE=deps-dry-run"
# --ignore-scripts MÅSTE med även här: npm kör annars rotprojektets postinstall redan
# vid --package-lock-only (verifierat 2026-06-22). Utan detta körs appens egna skript.
#
# Peer-krockar (ERESOLVE): appar från andra verktyg (t.ex. Google AI Studio, som använder bun)
# kan låsa ett beroende som krockar med ett VALFRITT peer-beroende, t.ex. esbuild ^0.25 mot
# vite 8 (peerOptional esbuild ^0.27 || ^0.28). bun och äldre npm installerar ändå; npm 7+
# vägrar. Då görs ett nytt försök med --legacy-peer-deps – BARA vid ERESOLVE, så appar som
# redan går igenom installeras exakt som förut. Samma registry, proxy och --ignore-scripts.
PEER=""
if ! npm install --package-lock-only --ignore-scripts --no-audit --no-fund --no-progress 2>/tmp/npm-fel.log; then
  if grep -q ERESOLVE /tmp/npm-fel.log; then
    echo "npm: peer-krock (ERESOLVE) – nytt försök med --legacy-peer-deps"
    PEER="--legacy-peer-deps"
    npm install --package-lock-only --ignore-scripts --no-audit --no-fund --no-progress $PEER \
      || { cat /tmp/npm-fel.log >&2; exit 1; }
  else
    cat /tmp/npm-fel.log >&2
    exit 1
  fi
fi
echo "STAGE=npm-install"
npm install --ignore-scripts --no-audit --no-fund --no-progress $PEER    # inga livscykelskript
# npm-cachen ligger i jobbkatalogen (npm_config_cache) och behövs inte efter installationen.
# Tailwind 4 letar klassnamn i ALLA filer i projektet som inte står i .gitignore, och läste
# därför in ord ur cachens paketdata (t.ex. `.italic`, `.grow`) som skräpklasser i appens CSS.
# Innehållet berodde på npm-versionen, så samma app gav olika CSS (2026-11-23, T-1-provet).
rm -rf .npm-cache
echo "STAGE=vite-build"
# Som standard byggs appen med plattformens vite (/opt/toolchain, NODE_PATH/PATH). En app som
# begär vite 8 eller nyare – en ny generation (rolldown) som t.ex. @vitejs/plugin-react 6 och
# Google AI Studio-exporter bygger för – får sin EGEN vite, så att den får det den ber om. Faller
# det bygget görs ett nytt försök med plattformens vite, så appen blir byggd i alla fall. Appar
# som begär vite 4–7 (86 st 2026-11-22) byggs exakt som förut.
VITE_EGEN_FRAN=8
TC=$(vite --version 2>/dev/null | sed -n 's|^vite/\([0-9]*\).*|\1|p')
EGEN=$(node -p "require('./node_modules/vite/package.json').version.split('.')[0]" 2>/dev/null || true)
if [ -x node_modules/.bin/vite ] && [ "${EGEN:-0}" -ge "$VITE_EGEN_FRAN" ] 2>/dev/null \
   && [ "${EGEN:-0}" -gt "${TC:-0}" ]; then
  echo "vite: appens egen vite $EGEN (plattformens är ${TC:-?})"
  if ! ./node_modules/.bin/vite build --base=./; then
    echo "vite: appens vite $EGEN föll – nytt försök med plattformens vite ${TC:-?}"
    rm -rf dist
    vite build --base=./
  fi
else
  vite build --base=./          # vite/plugin-react/esbuild från /opt/toolchain (NODE_PATH)
fi
echo "STAGE=smoke-test"
# Serverfunktioner (server/*.js, 2026-11-22) körs i Deno på servern, inte här. Syntaxen prövas
# ändå, så att ett skrivfel fäller bygget och inte första anropet. Kopian får .mjs eftersom
# node annars läser .js som CommonJS; --check kör ingenting, den bara tolkar filen.
# Bara när app-sandbox lagt märket (ägaren har funktionen); annars rörs en server/-katalog inte.
if [ -f .formai-serverfunktioner ] && [ -d server ]; then
  mkdir -p /tmp/serverkoll
  for f in server/*.js; do
    [ -f "$f" ] || continue
    cp "$f" "/tmp/serverkoll/$(basename "$f" .js).mjs"
    if ! node --check "/tmp/serverkoll/$(basename "$f" .js).mjs" 2>/tmp/serverkoll.fel; then
      echo "SMOKE-ERROR: $f gar inte att tolka: $(grep -m1 -E 'Error' /tmp/serverkoll.fel)"
      exit 1
    fi
  done
fi
node /opt/toolchain/smoke.mjs   # laddar dist/ huvudlöst; exit≠0 vid runtime-fel
# Sårbarhetsskanning (T-2, 2026-11-23): `npm audit` körs här, där lockfilen redan finns och npm
# når registret via npm-proxy, i stället för i app-sandbox. app-sandbox (depscan.py) läser
# rapporten ur jobbkatalogen. `>` skriver alltid över filen, så en fil med samma namn i appens
# källkod kan inte ge en falsk verdikt. Best-effort: fel och tidsgräns stoppar aldrig bygget
# (depscan visar då EJ_KÖRD). npm_config_audit=false i miljön gäller bara `npm install`.
timeout 90 npm audit --json > .formai-audit.json 2>/dev/null || true
echo "STAGE=ok"
