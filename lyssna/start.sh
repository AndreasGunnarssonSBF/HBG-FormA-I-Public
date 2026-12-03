#!/bin/sh
# Startordning: skärm → ljud → API. De två första är förutsättningar för att
# inspelningen ska bli något annat än tystnad, så de startas EN gång här och
# kontrolleras sedan av /halsa (fältet "sink").
set -e

SINK="${LYSSNA_SINK:-mote}"

# Osynlig skärm åt Chromium.
Xvfb :99 -screen 0 1280x720x24 -nolisten tcp &

# PulseAudio med en null-sink. `--exit-idle-time=-1` så att servern inte stänger
# ljudlagret mellan möten — då hade första segmentet i nästa möte blivit tyst.
pulseaudio --start --exit-idle-time=-1 \
  --load="module-null-sink sink_name=${SINK} sink_properties=device.description=${SINK}" \
  >/dev/null 2>&1 || true
sleep 1
pactl set-default-sink "${SINK}" >/dev/null 2>&1 || true

exec uvicorn app.main:app --host 0.0.0.0 --port 8100
