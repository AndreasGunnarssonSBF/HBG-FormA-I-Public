#!/usr/bin/env bash
# =============================================================================
#  FormA(I) – installation för en kommun eller region
#
#    ./install.sh                     frågar efter det som behövs, skriver .env och startar
#    ./install.sh --utan-start        skriver bara .env och konfigurationen
#    ./install.sh --icke-interaktiv   tar svaren ur miljön (FORMAI_DOMAIN=… ./install.sh …)
#
#  Kan köras om: värden som redan finns i .env behålls, bara tomma och "byt-mig" fylls i.
#  Läs INSTALLATION.md först. Inget här skickar något utanför servern, utom att Docker
#  hämtar images och att ollama hämtar den lokala modellen.
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")"

INTERAKTIV=1
STARTA=1
for arg in "$@"; do
  case "$arg" in
    --icke-interaktiv) INTERAKTIV=0 ;;
    --utan-start) STARTA=0 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Okänt argument: $arg (se --help)" >&2; exit 2 ;;
  esac
done

rod() { printf '\033[31m%s\033[0m\n' "$*"; }
gron() { printf '\033[32m%s\033[0m\n' "$*"; }
rubrik() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
stopp() { rod "STOPP: $*" >&2; exit 1; }

# ---------------------------------------------------------------------------
rubrik "1. Förutsättningar"
command -v docker >/dev/null || stopp "docker saknas (Docker Engine 24 eller senare)."
docker compose version >/dev/null 2>&1 || stopp "docker compose (v2) saknas."
CV=$(docker compose version --short | sed 's/^v//')
case "$CV" in 1.*|2.[0-9].*|2.1[0-9].*|2.2[0-3].*) stopp "docker compose $CV är för gammal – minst 2.24 krävs." ;; esac
command -v openssl >/dev/null || stopp "openssl saknas."
docker info >/dev/null 2>&1 || stopp "når inte Docker-daemonen (är du i gruppen docker?)."
GPU=0
if command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1; then GPU=1; fi
gron "docker compose $CV · GPU: $([ $GPU = 1 ] && nvidia-smi -L | head -1 || echo 'ingen – provläge på CPU')"

# ---------------------------------------------------------------------------
rubrik "2. .env"
[ -f .env ] || { cp env.example .env; gron "skapade .env från env.example"; }
chmod 600 .env

hamta() {  # hamta VAR → värdet i .env (utan citattecken)
  grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//" || true
}
satt() {  # satt VAR VÄRDE → skriver alltid
  local var="$1" val="$2" tmp
  tmp=$(mktemp)
  if grep -qE "^$var=" .env; then
    awk -v v="$var" -v n="$val" 'BEGIN{FS=OFS="="} $1==v && !klar {print v"="n; klar=1; next} {print}' .env >"$tmp"
  else
    cat .env >"$tmp"; printf '%s=%s\n' "$var" "$val" >>"$tmp"
  fi
  cat "$tmp" >.env; rm -f "$tmp"
}
tom() {  # sant om värdet saknas eller är en platshållare
  local v; v=$(hamta "$1")
  [ -z "$v" ] || [[ "$v" == *byt-mig* ]] || [ "$v" = "formai.example" ] || [ "$v" = "kommun.example" ] \
    || [ "$v" = "Exempelby kommun" ] || [ "$v" = "Exempelby" ]
}
fraga() {  # fraga VAR "Fråga" [förval] → sätter VAR om den är tom
  local var="$1" text="$2" forval="${3:-}" svar=""
  tom "$var" || return 0
  if [ $INTERAKTIV = 1 ]; then
    read -r -p "$text${forval:+ [$forval]}: " svar
  else
    svar="${!var:-}"
  fi
  svar="${svar:-$forval}"
  [ -n "$svar" ] || stopp "$var behövs ($text)."
  satt "$var" "$svar"
}
hemlig() {  # hemlig VAR [prefix] → slumpar om den är tom
  tom "$1" && satt "$1" "${2:-}$(openssl rand -hex 32)"
  return 0
}

echo "Plattformens adresser blir forma.<domän>, skapa.<domän>, utbildning.<domän>, fix.<domän>,"
echo "formaapi.<domän> och <etikett>-app.<domän>. Ange en domän ni styr DNS för, t.ex. ai.kommun.se."
fraga FORMAI_DOMAIN "Domän för FormA(I)"
fraga FORMAI_ORG_NAMN "Organisationens namn i löptext (t.ex. Exempelby kommun, Region Exempel)"
fraga FORMAI_ORG_ORT "Orten (för texter som \"i Exempelby\")"
fraga FORMAI_MEJLDOMANER "Era mejldomäner, kommaseparerade (de som får logga in)"
fraga ADMIN_EMAILS "Permanenta administratörer (e-post, kommaseparerade)"

echo
echo "Inloggning (OIDC). Entra ID: ange tenant-GUID. Annan leverantör: ange issuer-URL."
if tom OIDC_ISSUER_URL; then
  T=$(hamta ENTRA_TENANT_ID)
  if [ -z "$T" ]; then
    if [ $INTERAKTIV = 1 ]; then read -r -p "Tenant-GUID eller issuer-URL: " T; else T="${OIDC_ISSUER_URL:-${ENTRA_TENANT_ID:-}}"; fi
  fi
  [ -n "$T" ] || stopp "inloggningen behöver en tenant eller en issuer – FormA(I) startar aldrig utan inloggning."
  if [[ "$T" =~ ^[0-9a-fA-F-]{36}$ ]]; then
    satt ENTRA_TENANT_ID "$T"
    satt OIDC_ISSUER_URL "https://login.microsoftonline.com/$T/v2.0"
    tom OIDC_EMAIL_CLAIM && satt OIDC_EMAIL_CLAIM preferred_username
  else
    satt OIDC_ISSUER_URL "$T"
    tom OIDC_EMAIL_CLAIM && satt OIDC_EMAIL_CLAIM email
  fi
fi
fraga OAUTH2_PROXY_CLIENT_ID "Klient-id (client ID) från app-registreringen"
fraga OAUTH2_PROXY_CLIENT_SECRET "Klienthemlighet (client secret)"

# Hemligheterna mellan tjänsterna – slumpas, hittas aldrig på
hemlig POSTGRES_PASSWORD
satt DATABASE_URL "postgresql://formai:$(hamta POSTGRES_PASSWORD)@postgres:5432/formai"
hemlig LITELLM_MASTER_KEY sk-
hemlig BOLT_VIRTUAL_KEY sk-
hemlig LLM_USER_SALT
hemlig FORMAI_DATA_MASTER_KEY
hemlig APP_SANDBOX_MASTER_KEY
hemlig BUILD_RUNNER_TOKEN
hemlig OAUTH2_REDIS_PASSWORD
tom OAUTH2_PROXY_COOKIE_SECRET && satt OAUTH2_PROXY_COOKIE_SECRET "$(openssl rand -hex 16)"
mkdir -p vendor certifikat
satt VENDOR_HOST_DIR "$(pwd)/vendor"
satt FORMAI_REPO_DIR "$(pwd)"

# ---------------------------------------------------------------------------
rubrik "3. TLS och compose-filer"
TLS="${FORMAI_TLS:-}"
if [ -z "$TLS" ]; then
  if [ -f certifikat/fullchain.pem ] && [ -f certifikat/privkey.pem ]; then TLS=egen
  elif [ $INTERAKTIV = 1 ]; then
    echo "TLS: 'egen' = ert wildcardcertifikat för *.<domän> i certifikat/ (Traefik avslutar TLS)."
    echo "     'proxy' = en tunnel eller proxy framför servern avslutar TLS (t.ex. Cloudflare Tunnel)."
    read -r -p "TLS-läge [egen/proxy]: " TLS
  fi
fi
case "${TLS:-}" in
  egen)
    [ -f certifikat/fullchain.pem ] && [ -f certifikat/privkey.pem ] \
      || stopp "lägg certifikatet i certifikat/fullchain.pem och nyckeln i certifikat/privkey.pem."
    mkdir -p deploy/tls/dynamisk
    cat > deploy/tls/dynamisk/tls.yml <<'YML'
# Skriven av install.sh: ert eget certifikat som Traefiks standardcertifikat.
tls:
  stores:
    default:
      defaultCertificate:
        certFile: /certifikat/fullchain.pem
        keyFile: /certifikat/privkey.pem
YML
    ;;
  proxy) ;;
  *) stopp "välj TLS-läge: egen eller proxy (FORMAI_TLS=egen|proxy)." ;;
esac

FILER="docker-compose.yml"
[ "$TLS" = egen ] && FILER="$FILER:deploy/tls/compose.tls.yml"
[ $GPU = 0 ] && FILER="$FILER:deploy/cpu/utan-gpu.yml"
FILER="$FILER:deploy/skapa/compose.skapa.yml:deploy/cutover/compose.forma-ui.yml:deploy/felfixare/compose.felfixare.yml"
[ "${FORMAI_LYSSNA:-nej}" = ja ] && FILER="$FILER:deploy/lyssna/compose.lyssna.yml"
FILER="$FILER:deploy/sso/compose.sso.yml"   # SIST: ersätter forma-ui:s etiketter (inloggningen)
satt COMPOSE_FILE "$FILER"
satt COMPOSE_PROJECT_NAME formai
gron "COMPOSE_FILE=$FILER"

# Konfiguration som inte läser .env: renderas från en orörd mall (.mall sparas första gången)
rendera() {  # rendera FIL → FIL ur FIL.mall med domän och mejldomäner
  local fil="$1"
  [ -f "$fil.mall" ] || cp "$fil" "$fil.mall"
  local dom maildom lista
  dom=$(hamta FORMAI_DOMAIN); maildom=$(hamta FORMAI_MEJLDOMANER)
  lista=$(printf '%s' "$maildom" | tr -d ' ' | awk -F, '{for(i=1;i<=NF;i++) printf "%s\"%s\"", (i>1?", ":""), $i}')
  sed -e "s/formai\.example/$dom/g" -e "s/^email_domains = .*/email_domains = [$lista]/" "$fil.mall" > "$fil"
}
rendera deploy/sso/oauth2-proxy.cfg
rendera forma-ui/nginx.conf

# Vakterna, gallringen och säkerhetskopian körs av cron på värden. Förslaget skrivs här;
# läs det och lägg in det med `crontab crontab.forslag` (se DRIFT.md). Skripten antar
# /opt/formai som standard – REPO och BACKUP_DIR nedan pekar på den här katalogen.
R=$(pwd)
[ "$R" = /opt/formai ] || echo "OBS: installationen ligger i $R, inte /opt/formai – crontab.forslag sätter REPO."
cat > crontab.forslag <<CRON
# FormA(I) – cron på värden. Skriven av install.sh $(date +%F). Lägg in: crontab crontab.forslag
REPO=$R
BACKUP_DIR=$R/backup/natt
TILLSTAND=$R/.sjalvlakning_state
STATE=$R/.gpu_vakt_state
BACKUP_AGE_MOTTAGARE=$R/config/backup_age_mottagare.txt
30 2 * * *     $R/scripts/backup.sh >> $R/backup.log 2>&1
15 3 * * *     $R/scripts/livscykelvakt.sh >> $R/livscykel.log 2>&1
30 3 * * *     $R/scripts/gallring.sh >> $R/gallring.log 2>&1
0 6,18 * * *   $R/scripts/integritetsvakt.sh >> $R/integritet.log 2>&1
*/2 * * * *    $R/scripts/sjalvlakning.sh >> $R/sjalvlakning.log 2>&1
*/15 * * * *   $R/scripts/paminnelser.sh --kor >> $R/paminnelser.log 2>&1
45 6 * * 1     $R/scripts/beroendegranskning.sh >> $R/beroendegranskning.log 2>&1
CRON
[ $GPU = 1 ] && echo "* * * * *      $R/scripts/gpu_vakt.sh >> $R/gpu_vakt.log 2>&1" >> crontab.forslag
# Byggen och serverfunktioner kör främmande kod: deras nät får inte öppna anslutningar till
# värden (t.ex. SSH). iptables-regler, alltså root. Lägg in: sudo cp formai-byggnat.cron /etc/cron.d/formai-byggnat
cat > formai-byggnat.cron <<CRON
# /etc/cron.d/formai-byggnat – skriven av install.sh. Byggnätet och serverfunktionernas nät når inte värden.
@reboot      root  sleep 90 && $R/scripts/byggnat_brandvagg.sh && NAT=formai_fn-net MARK=formai-fnnat $R/scripts/byggnat_brandvagg.sh
*/5 * * * *  root  $R/scripts/byggnat_brandvagg.sh >/dev/null 2>&1
*/5 * * * *  root  NAT=formai_fn-net MARK=formai-fnnat $R/scripts/byggnat_brandvagg.sh >/dev/null 2>&1
CRON
chmod +x scripts/*.sh

MODELL="${FORMAI_LOKAL_MODELL:-}"
if [ -z "$MODELL" ]; then MODELL=$([ $GPU = 1 ] && echo "qwen3.8:27b" || echo "qwen3:4b"); fi
[ -f litellm/config.yaml.mall ] || cp litellm/config.yaml litellm/config.yaml.mall
# Lokalt läge: utan molnnyckel pekar formai-cloud/formai-frontier (öppna spåret) på den lokala
# modellen, så att öppen information också fungerar – och stannar på servern. Med nyckel i .env
# och en ny körning av install.sh går de till molnet igen (bara för öppen klass, se BESLUT.md).
OA=$(hamta OPENAI_API_KEY); AN=$(hamta ANTHROPIC_API_KEY)
# Utan GPU får gatewayen vänta längre på första token (se deploy/cpu/utan-gpu.yml).
STROM=$([ $GPU = 1 ] && echo 300 || echo 1200)
sed -e "s#openai/qwen3\.8:27b\$#openai/$MODELL#" -e "s#openai/qwen3\.8:27b  #openai/$MODELL  #" \
    -e "s#stream_timeout: 300\$#stream_timeout: $STROM#" -e "s#stream_timeout: 300 #stream_timeout: $STROM #" \
    litellm/config.yaml.mall \
  | awk -v m="$MODELL" -v oa="$OA" -v an="$AN" '
      /^  - model_name: /{blk=$3}
      (blk=="formai-cloud" && oa=="") || (blk=="formai-frontier" && an=="") {
        if ($1=="model:") { print "      model: openai/" m "   # LOKALT LÄGE (install.sh): ingen molnnyckel i .env"
                            print "      api_base: http://ollama:11434/v1"; next }
        if ($1=="api_key:") { print "      api_key: \"dummy\""; next }
      }
      {print}' > litellm/config.yaml
gron "lokal modell: $MODELL$([ $GPU = 0 ] && echo ' (CPU – bara för att prova, långsamt)')"
# Gränssnittet och bevakningen läser öppna spårets modell ur FORMAI_OPEN_MODEL (via /profil).
if [ -z "$OA" ]; then
  satt FORMAI_OPEN_MODEL formai-coder
  gron "inga molnnycklar: öppna spåret använder också den lokala modellen (lokalt läge)"
elif [ "$(hamta FORMAI_OPEN_MODEL)" = formai-coder ]; then
  satt FORMAI_OPEN_MODEL ""     # nyckel finns nu: tillbaka till standard (molnmodellen, bara öppen klass)
fi

if [ $STARTA = 0 ]; then
  gron "Klart: .env och konfigurationen är skrivna. Starta med: ./install.sh (eller docker compose up -d)."
  exit 0
fi

# ---------------------------------------------------------------------------
rubrik "4. Bygg och starta"
docker build -q -t forma-buildbox:local ./build-runner/buildbox >/dev/null
docker build -q -t forma-fnbox:local ./build-runner/fnbox >/dev/null
docker compose build

# Ägarskap i de namngivna volymerna. Tjänsterna kör utan root (policy 10003 med grupp 1000,
# app-sandbox och felfixaren 1000, training 10001, whisper 1000), men en ny volym blir
# root-ägd. Samma läge som i drift: projekt-roten root:1000 med sticky-bit (1775), så att
# policy och app-sandbox båda kan skapa appkataloger men inte radera varandras filer.
# Bara volymernas rotkatalog ändras – befintligt innehåll rörs inte. Säkert att köra igen.
agarskap() {  # agarskap TJÄNST "kommandon"
  docker compose run --rm --no-deps -T --user 0 --cap-add CHOWN --cap-add FOWNER \
    --entrypoint sh "$1" -c "$2" >/dev/null 2>&1 \
    || echo "  varning: kunde inte sätta ägarskap i $1 (verifiera.sh visar om något inte går att skriva)"
}
agarskap policy      'chown 10003:10003 /app/rag'
agarskap training    'chown 10001:10001 /app/data'
agarskap whisper     'chown 1000:1000 /data'
agarskap agent-fixer 'chown 1000:1000 /data'

docker compose up -d
# Gatewayen läser litellm/config.yaml bara vid start, och up -d startar inte om en container
# vars compose-definition är oförändrad. Utan omstart slår t.ex. ett modellbyte inte igenom.
docker compose restart litellm >/dev/null
for _ in $(seq 1 60); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q litellm)" 2>/dev/null)" = healthy ] && break
  sleep 3
done

# projekt-volymen delas med app-sandbox. Docker kopierar app-sandbox-imagens ägare till en tom
# volym när containern skapas, så roten sätts först när alla containrar finns.
agarskap policy      'chown root:1000 /app/projekt && chmod 1775 /app/projekt'
gron "volymernas ägarskap satt"

printf 'väntar på policy-tjänsten'
for _ in $(seq 1 90); do
  if docker compose exec -T policy python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" >/dev/null 2>&1; then
    echo " – uppe"; break
  fi
  printf '.'; sleep 5
done

rubrik "5. Lokal modell och nycklar"
docker compose exec -T ollama ollama pull "$MODELL"
# Byggvägens virtuella nyckel registreras i LiteLLM (en okänd nyckel nekas av gatewayen).
docker compose exec -T -e NYCKEL="$(hamta BOLT_VIRTUAL_KEY)" -e MASTER="$(hamta LITELLM_MASTER_KEY)" policy python - <<'PY'
import json, os, urllib.error, urllib.request
req = urllib.request.Request(
    "http://litellm:4000/key/generate",
    data=json.dumps({"key": os.environ["NYCKEL"], "key_alias": "byggvagen"}).encode(),
    headers={"Authorization": "Bearer " + os.environ["MASTER"], "Content-Type": "application/json"})
try:
    urllib.request.urlopen(req, timeout=30)
    print("byggvägens nyckel registrerad i LiteLLM")
except urllib.error.HTTPError as e:
    text = e.read().decode(errors="replace")
    if "exist" in text.lower() or "unique" in text.lower():
        print("byggvägens nyckel fanns redan")
    else:
        raise SystemExit(f"LiteLLM svarade {e.code}: {text[:300]}")
PY

# Första starten hämtar modeller (embeddings ~2 GB från Hugging Face, whisper). Under tiden
# rapporterar tjänsterna "starting" eller "unhealthy" – vänta tills hälsokontrollerna är gröna
# (högst 30 min) i stället för att kontrollen ska fela på en tjänst som bara laddar ner.
printf 'väntar på att alla tjänster blir friska (första gången hämtas modeller)'
for _ in $(seq 1 180); do
  VANTAR=$(docker compose ps --format '{{.Service}} {{.Health}}' 2>/dev/null | awk '$2=="starting"||$2=="unhealthy"{print $1}' | tr '\n' ' ')
  [ -z "$VANTAR" ] && { echo " – alla friska"; break; }
  printf '.'; sleep 10
done
[ -n "$VANTAR" ] && echo " – fortfarande inte friska efter 30 min: $VANTAR"

rubrik "6. Kontroll"
./verifiera.sh || stopp "kontrollen hittade fel – se ovan. Släpp inte in användare förrän den är grön."

D=$(hamta FORMAI_DOMAIN)
rubrik "Nästa steg"
cat <<TXT
1. DNS: peka forma.$D, skapa.$D, utbildning.$D, fix.$D, formaapi.$D och *.$D mot servern
   (eller mot tunneln/proxyn om ni valde TLS-läget proxy).
2. I app-registreringen hos er OIDC-leverantör: lägg till omdirigerings-URI:erna
   https://forma.$D/oauth2/callback  https://skapa.$D/oauth2/callback
   https://utbildning.$D/oauth2/callback  https://fix.$D/oauth2/callback
3. Läs BESLUT.md – klassning, molnmodeller, gallring och utbildningstexterna är era beslut.
4. Byt utbildningen, förbindelsen och kunskapstestet mot era egna (de är exempel) innan ni
   släpper in användare. Logotyp och färger: config/profil/.
5. Cron på värden (vakter, gallring, säkerhetskopia, brandväggen för byggnätet):
   crontab crontab.forslag && sudo cp formai-byggnat.cron /etc/cron.d/formai-byggnat
   Läs DRIFT.md om säkerhetskopian först – den behöver en mottagarnyckel och en kopia utanför servern.
TXT
