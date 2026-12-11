#!/usr/bin/env bash
# =============================================================================
#  GPU-vakt — upptäcker att ollama tappat GPU:n och startar om den.
#
#  Körs av cron på VÄRDEN varje minut (sedan 2026-11-30, tidigare var 5:e), med
#  flock så att två körningar aldrig överlappar:
#     * * * * *  flock -n /tmp/gpu_vakt.lock /opt/formai/scripts/gpu_vakt.sh >> /opt/formai/gpu_vakt.log 2>&1
#
#  ORSAK TILL TAPPEN (hittad 2026-11-30, LOGG #210): systemd laddade om sina
#  enhetsfiler vid apt/snap-uppdateringar. Med Dockers cgroup-driver `systemd`
#  räcker det för att containern ska tappa GPU-enheterna. Docker kör sedan
#  2026-11-30 med `native.cgroupdriver=cgroupfs` (/etc/docker/daemon.json).
#  Vakten finns kvar som skyddsnät.
#
#  BAKGRUND: ollama-containern har tre gånger (2026-08-28, 2026-09-06, och en gång
#  dessförinnan) tappat kontakten med L4:an. Symptomet är tyst: containern lever,
#  API:t svarar, men modellen laddas om till CPU och 27B-modellen går från ~12 tok/s
#  till någon enstaka. 2026-09-06 upptäcktes det först efter ETT DYGN — hela
#  plattformen kröp under tiden och latensfelsökningen letade på fel ställe.
#  Med hundratals användare är ett sådant dygn inte en irritation utan ett haveri.
#
#  TVÅ OBEROENDE SIGNALER, endera räcker (båda är entydiga i vår uppsättning —
#  modellen ska ALLTID ligga på GPU):
#    1. NVML svarar inte inne i containern  → `nvidia-smi -L` misslyckas
#    2. En laddad modell körs på CPU        → `ollama ps` visar "% CPU"
#
#  ÅTGÄRD: `docker compose restart ollama`. Notera att `restart` INTE läser om
#  compose-filerna och alltså inte kan råka nollställa Traefik-labels — därför
#  behövs inte hela fem-filers-uppsättningen här (jfr forma-ui-incidenten).
#
#  SKYDD MOT OMSTARTSLOOP: lyckas inte omstarten larmar vi i stället för att
#  fortsätta starta om varje minut. Räknaren nollställs så fort GPU:n är frisk.
#
#  Exitkod: 0 = friskt · 1 = var trasigt, omstart gjord · 2 = trasigt OCH omstart
#  hjälpte inte (kräver människa).
# =============================================================================
set -uo pipefail

REPO="${REPO:-/opt/formai}"
OLLAMA="${OLLAMA:-formai-ollama-1}"
STATE="${STATE:-/opt/formai/.gpu_vakt_state}"
MAX_FORSOK="${MAX_FORSOK:-3}"        # så många omstarter i rad innan vi ger upp och larmar
TS="$(date -Is)"

cd "$REPO" || { echo "$TS hittar inte $REPO"; exit 1; }

# En STOPPAD container är inte en container som tappat GPU:n (2026-12-10). Utan den här raden
# gav `docker exec` på en stoppad ollama "NVML svarar inte", och vakten gjorde `restart` — som
# också STARTAR en container som någon stoppat med avsikt (underhåll, modellprovet på testservern, där
# ollama då tog GPU:n bredvid vLLM). Kraschar ollama tar restart-policyn (unless-stopped) hand
# om den; vakten gäller bara en container som är igång. Räknaren lämnas orörd.
if [ "$(docker inspect -f '{{.State.Running}}' "$OLLAMA" 2>/dev/null)" != "true" ]; then
  exit 0
fi

# --- diagnos ---------------------------------------------------------------
# Tom sträng = friskt. Annars en kort orsakstext.
diagnos() {
  if ! docker exec "$OLLAMA" nvidia-smi -L >/dev/null 2>&1; then
    echo "NVML svarar inte i containern"
    return
  fi
  # `ollama ps` listar bara laddade modeller. Ingen laddad modell = inget att döma om.
  local ps_ut
  ps_ut="$(docker exec "$OLLAMA" ollama ps 2>/dev/null)" || { echo ""; return; }
  if echo "$ps_ut" | grep -q "% CPU"; then
    echo "modellen kor pa CPU: $(echo "$ps_ut" | awk 'NR==2 {print $1, $4, $5}')"
    return
  fi
  echo ""
}

larma() {  # larma <meddelande>
  local msg="$1"
  echo "$TS ALERT $msg"
  # Syns i admin-vyn för fel (samma väg som budget_watch). Inifrån nätet → ingen auth.
  docker compose -f docker-compose.yml exec -T -e MSG="$msg" app-sandbox python -c "
import os, httpx
try:
    httpx.post('http://localhost:8090/clientlog',
               json={'level': 'error', 'stage': 'gpu.vakt', 'message': os.environ['MSG'], 'app_id': None},
               timeout=10)
except Exception:
    pass
" >/dev/null 2>&1 || true
}

FEL="$(diagnos)"
FORSOK="$(cat "$STATE" 2>/dev/null || echo 0)"

if [ -z "$FEL" ]; then
  [ "$FORSOK" != "0" ] && echo "$TS GPU frisk igen — nollstaller raknaren"
  echo 0 > "$STATE"
  exit 0
fi

# Trasigt. Har vi redan försökt för många gånger? Sluta loopa, larma i stället.
if [ "$FORSOK" -ge "$MAX_FORSOK" ]; then
  echo "$TS TRASIGT ($FEL) — $FORSOK omstarter har inte hjalpt, startar inte om igen"
  # Larma EN gång (räknaren går förbi taket), inte varje minut tills någon åtgärdar.
  if [ "$FORSOK" -eq "$MAX_FORSOK" ]; then
    larma "FormA(I): ollama har tappat GPU:n och $FORSOK omstarter har INTE hjalpt ($FEL). Kraver manuell atgard — kontrollera nvidia-drivrutin/host och 'docker exec $OLLAMA nvidia-smi'. ($TS)"
    echo $((FORSOK + 1)) > "$STATE"
  fi
  exit 2
fi

echo "$TS TRASIGT ($FEL) — startar om ollama (forsok $((FORSOK + 1)) av $MAX_FORSOK)"
echo $((FORSOK + 1)) > "$STATE"
docker compose -f docker-compose.yml restart ollama >/dev/null 2>&1

# Ge containern tid att komma upp och åter-attachera GPU:n innan vi dömer.
sleep 25
EFTER="$(diagnos)"

if [ -z "$EFTER" ]; then
  echo "$TS OK — GPU ater attacherad efter omstart"
  echo 0 > "$STATE"
  larma "FormA(I): ollama hade tappat GPU:n ($FEL) och startades om automatiskt — GPU ater i drift. Ingen atgard kravs, men aterkommande fall bor utredas. ($TS)"
  exit 1
fi

echo "$TS FORTFARANDE TRASIGT efter omstart ($EFTER)"
exit 1
