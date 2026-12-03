#!/usr/bin/env bash
# Kör TTS-generering i app-sandbox på servern och kopierar ut klippen. Se README.md.
#
# Användning (på /opt/formai):
#   bash run_tts.sh [röst] [rundtur ...]     röst default: nova, rundtur default: alla
#   bash run_tts.sh nova skapa publicera     bara två rundturer
set -e
cd /opt/formai
CF='-f docker-compose.yml -f deploy/skapa/compose.skapa.yml -f deploy/cutover/compose.forma-ui.yml'
KEY=$(grep -E '^LITELLM_MASTER_KEY=' .env | head -1 | cut -d= -f2-)
KEY="${KEY%\"}"; KEY="${KEY#\"}"; KEY="${KEY%\'}"; KEY="${KEY#\'}"
VOICE="${1:-nova}"; shift || true

# Texten kommer från repots tours.json — samma fil som appen läser, så rösten kan inte
# spela in en text som inte längre visas.
docker compose $CF cp gen_tts.py app-sandbox:/tmp/gen_tts.py >/dev/null
docker compose $CF cp forma-ui/src/tours.json app-sandbox:/tmp/tours.json >/dev/null
docker compose $CF exec -T -e TTSKEY="$KEY" -e TTSVOICE="$VOICE" \
  app-sandbox python /tmp/gen_tts.py /tmp/tour-audio "$@"

rm -rf _tour_audio_out
docker compose $CF cp app-sandbox:/tmp/tour-audio ./_tour_audio_out >/dev/null
echo "--- filer i _tour_audio_out ---"
find _tour_audio_out -name '*.mp3' | sort
