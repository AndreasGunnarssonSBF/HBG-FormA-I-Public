#!/usr/bin/env bash
# =============================================================================
#  FormA(I) – kontroll efter installation och efter varje uppdatering
#
#    ./verifiera.sh           tjänsterna, modellen och inloggningsspärren
#    ./verifiera.sh --bygg    dessutom ett riktigt app-bygge från början till slut (några minuter)
#
#  Slutkod 0 = allt grönt. Allt annat: släpp inte in användare förrän felet är förstått.
# =============================================================================
set -uo pipefail
cd "$(dirname "$0")"
BYGG=0; [ "${1:-}" = "--bygg" ] && BYGG=1

FEL=0
ok()  { printf '  \033[32mOK\033[0m   %s\n' "$*"; }
nej() { printf '  \033[31mFEL\033[0m  %s\n' "$*"; FEL=$((FEL+1)); }
hamta() { grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' || true; }

[ -f .env ] || { echo "Ingen .env – kör ./install.sh först."; exit 1; }
D=$(hamta FORMAI_DOMAIN)
echo "Kontrollerar FormA(I) på $D"

echo "1. Tjänsterna"
FORVANTADE="traefik litellm policy training ollama postgres formai-data app-sandbox build-runner forma-ui oauth2-proxy"
IGANG=$(docker compose ps --status running --services 2>/dev/null)
for s in $FORVANTADE; do
  if grep -qx "$s" <<<"$IGANG"; then ok "$s körs"; else nej "$s körs inte (docker compose logs $s)"; fi
done
OHALSA=$(docker compose ps --format '{{.Service}} {{.Health}}' 2>/dev/null | awk '$2=="unhealthy"{print $1}')
[ -z "$OHALSA" ] && ok "ingen tjänst är unhealthy" || nej "unhealthy: $OHALSA"

echo "2. Policy, gatewayen och den lokala modellen"
if docker compose exec -T policy python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)" >/dev/null 2>&1; then
  ok "policy svarar på /health"
else
  nej "policy svarar inte på /health"
fi
SVAR=$(docker compose exec -T -e NYCKEL="$(hamta BOLT_VIRTUAL_KEY)" policy python - <<'PY' 2>&1
import json, os, urllib.request
req = urllib.request.Request(
    "http://litellm:4000/v1/chat/completions",
    data=json.dumps({"model": "formai-coder", "max_tokens": 20,
                     "messages": [{"role": "user", "content": "Svara bara med ordet hej."}]}).encode(),
    headers={"Authorization": "Bearer " + os.environ["NYCKEL"], "Content-Type": "application/json"})
d = json.load(urllib.request.urlopen(req, timeout=300))
print("SVAR:" + (d["choices"][0]["message"].get("content") or "").strip()[:40])
PY
)
if grep -q '^SVAR:' <<<"$SVAR"; then ok "lokala modellen svarar via gatewayen (${SVAR#SVAR:})"; else nej "lokala modellen svarar inte: $(tail -1 <<<"$SVAR")"; fi

echo "3. Inloggningsspärren (inget får svara 200 utan inloggning)"
TLS=0; grep -q 'deploy/tls/compose.tls.yml' <<<"$(hamta COMPOSE_FILE)" && TLS=1
for h in forma skapa utbildning fix; do
  if [ $TLS = 1 ]; then
    KOD=$(curl -sk -o /dev/null -w '%{http_code}' --resolve "$h.$D:443:127.0.0.1" "https://$h.$D/" || echo 000)
  else
    KOD=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $h.$D" "http://127.0.0.1/" || echo 000)
  fi
  case "$KOD" in
    2??) nej "$h.$D svarar $KOD UTAN INLOGGNING – stoppa och kontrollera COMPOSE_FILE (sso-filen sist)" ;;
    000) nej "$h.$D svarar inte alls (Traefik?)" ;;
    *)   ok "$h.$D kräver inloggning ($KOD)" ;;
  esac
done
if docker compose config 2>/dev/null | grep -qE 'forma-ui-prod\.middlewares.*sso@docker'; then
  ok "forma-ui-prod har sso-middlewaren i den sammanslagna konfigurationen"
else
  nej "forma-ui-prod saknar sso@docker – compose-filerna i fel ordning?"
fi

if [ $BYGG = 1 ]; then
  echo "4. Ett riktigt app-bygge (generera, bygga, servera)"
  docker compose cp scripts/e2e_suite.py app-sandbox:/tmp/e2e_suite.py >/dev/null
  if docker compose exec -T -w /app -e PYTHONPATH=/app -e AK="$(hamta APP_SANDBOX_MASTER_KEY)" app-sandbox python /tmp/e2e_suite.py; then
    ok "bygget gick hela vägen"
  else
    nej "bygget föll – se utskriften ovan"
  fi
fi

echo
if [ $FEL = 0 ]; then printf '\033[32mAllt grönt.\033[0m\n'; else printf '\033[31m%d fel.\033[0m\n' "$FEL"; fi
exit $(( FEL > 0 ))
