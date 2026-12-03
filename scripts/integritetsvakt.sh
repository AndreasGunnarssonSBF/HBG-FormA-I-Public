#!/usr/bin/env bash
# =============================================================================
#  Integritetsvakt — tar ett fingeravtryck av plattformens kod och konfiguration
#  och lämnar det till policy-tjänsten, som jämför mot den godkända baslinjen.
#
#  Körs av cron på VÄRDEN två gånger om dygnet:
#     0 6,18 * * *  /opt/formai/scripts/integritetsvakt.sh >> /opt/formai/integritet.log 2>&1
#
#  Varför på värden och inte i policy-containern? Bara värden ser docker-images,
#  container-labels och .env. Att montera docker.sock i en webbexponerad tjänst är
#  en container-escape-väg vi inte vill ha. Rapporten skickas in via `docker exec`
#  på stdin → ingen ny port, ingen ny nyckel, inget nytt nätverk.
#
#  Vi skickar HASHAR, aldrig innehåll: .env och config-filer kan innehålla
#  hemligheter, och en integritetslogg ska inte bli ett nytt läckage.
#
#  Exitkod: 0 = oförändrat · 2 = AVVIKELSE · 1 = fel. Mejlet skickas av policy-tjänsten
#  (FIXER_SMTP_* i .env); värden har ingen MTA, så cron-MAILTO ger inget.
# =============================================================================
set -uo pipefail

REPO="${REPO:-/opt/formai}"
POLICY="${POLICY:-formai-policy-1}"
KALLA="$(hostname)"

cd "$REPO" || { echo "hittar inte $REPO"; exit 1; }

h() {  # sha256 av stdin, kort form
  sha256sum | cut -c1-16
}

# PII-larmen bor i app-sandbox (apps-volymen). Hämta dem FÖRE rapporten byggs, så ett
# fel här inte hamnar mitt i JSON-strömmen och gör hela rapporten osynlig.
SANDBOX="${SANDBOX:-formai-app-sandbox-1}"
LARM_JSON="$(docker exec "$SANDBOX" python -c 'import json,sys; sys.path.insert(0,"/app"); from app import larm; from app.config import settings; print(json.dumps(larm.flaggade(settings.apps_dir), ensure_ascii=False))' 2>/dev/null)"
case "$LARM_JSON" in
  \[*) : ;;                       # ser ut som en JSON-lista → använd den
  *)   LARM_JSON='[]' ;;          # tomt/fel → tom lista, aldrig trasig JSON
esac

{
  echo '{'
  echo "  \"kalla\": \"$KALLA\","
  echo "  \"tid\": \"$(date -Is)\","
  echo '  "poster": {'

  first=1
  post() {  # post <namn> <varde>
    [ $first -eq 1 ] && first=0 || echo ','
    printf '    "%s": "%s"' "$1" "$2"
  }

  # 1) Koden: vilken commit är utrullad, och finns ospårade/ändrade filer?
  #    En ändrad fil i en driftsatt katalog är den tydligaste manipulationssignalen
  #    vi har — allt legitimt går via git pull.
  post "git.commit" "$(git rev-parse HEAD 2>/dev/null || echo saknas)"
  post "git.gren" "$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo saknas)"
  post "git.andrade_filer" "$(git status --porcelain 2>/dev/null | h)"
  post "git.antal_andrade" "$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')"

  # 2) Konfigurationsfiler (hash — innehållet kan vara känsligt)
  for f in docker-compose.yml docker-compose.local.yml litellm/config.yaml \
           forma-ui/nginx.conf deploy/cutover/compose.forma-ui.yml \
           deploy/skapa/compose.skapa.yml deploy/felfixare/compose.felfixare.yml \
           deploy/sso/compose.sso.yml; do
    if [ -f "$f" ]; then
      post "fil.$f" "$(h < "$f")"
    else
      post "fil.$f" "saknas"
    fi
  done
  post "katalog.config" "$(find config -type f -exec sha256sum {} + 2>/dev/null | sort | h)"
  post "katalog.policy_app" "$(find policy/app -name '*.py' -exec sha256sum {} + 2>/dev/null | sort | h)"
  post "fil.env" "$([ -f .env ] && h < .env || echo saknas)"
  post "fil.env.rader" "$([ -f .env ] && grep -c . .env || echo 0)"
  # `git status` ser INTE filer som matchar .gitignore (*.tmp, *.log, .env.bak.* …).
  # Verifierat vid driftsättningen: en `.tmp`-fil i repot gav ingen avvikelse. Därför
  # fingeravtryck av filnamnen i repo-roten också — då syns även en ignorerad fil som
  # någon lagt dit. (config/ och policy/app/ täcks redan av find-hasharna ovan.)
  post "repo.rotfiler" "$(ls -A . | sort | h)"
  post "repo.antal_rotfiler" "$(ls -A . | wc -l | tr -d ' ')"

  # 3) Vad som FAKTISKT kör: image-digest + labels per container. Fångar en bytt
  #    image eller en ändrad Traefik-regel även om filerna på disk ser orörda ut.
  for c in $(docker ps --format '{{.Names}}' | sort); do
    post "container.$c.image" \
      "$(docker inspect -f '{{.Image}}' "$c" 2>/dev/null | cut -c8-23)"
    post "container.$c.labels" \
      "$(docker inspect -f '{{json .Config.Labels}}' "$c" 2>/dev/null | h)"
    # OBS: hasha INTE `{{json .Mounts}}` rakt av — docker ger listan i olika ORDNING
    # mellan två inspect-anrop, så fingeravtrycket ändrades varje körning och vakten
    # larmade i onödan (upptäckt vid driftsättningen 2026-08-31). Rendera fälten och
    # sortera → stabilt värde som ändå fångar en ny/ändrad montering.
    post "container.$c.mounts" \
      "$(docker inspect \
           -f '{{range .Mounts}}{{.Type}}:{{.Name}}:{{.Source}}:{{.Destination}}:{{.RW}}
{{end}}' "$c" 2>/dev/null | sort | h)"
  done
  post "docker.antal_containrar" "$(docker ps -q | wc -l | tr -d ' ')"
  post "docker.publicerade_portar" "$(docker ps --format '{{.Ports}}' | sort | h)"

  echo
  echo '  },'
  # PII-larm (2026-09-10): appar som är klassade öppen/intern men skickat
  # personuppgifter mot molnet. De är INTE fingeravtryck och ligger därför utanför
  # "poster" — de går inte att godkänna bort som en ny baslinje. Vakten bara bär dem
  # vidare så att de kommer med i 06/18-mejlet i stället för att ligga och vänta på
  # att någon öppnar en admin-sida.
  #
  # Läses via `docker exec` av samma skäl som allt annat här: ingen ny port, ingen ny
  # nyckel. Går det inte skickar vi en tom lista — vakten ska aldrig falla på det här.
  printf '  "pii_larm": %s\n' "$LARM_JSON"
  echo '}'
} | docker exec -i "$POLICY" python -m app.integrity_ingest
rc=$?

if [ $rc -eq 2 ]; then
  echo "AVVIKELSE — se https://forma.${FORMAI_DOMAIN:-formai.example}/integritet"
fi
exit $rc
