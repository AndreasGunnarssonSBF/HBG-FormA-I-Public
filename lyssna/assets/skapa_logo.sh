#!/bin/sh
# Bygger den bild boten visar som "kamera" i Teams.
#
# BAKGRUND: Chromium startas med --use-fake-device-for-media-stream, som utan
# vidare instruktion sänder testbilden — en grön ruta med en roterande
# cirkelsektor. Den syntes som en stor snurrande cirkel i mötet och var
# påfallande störande. Att bara stänga av kameran hade dolt problemet; i stället
# visar boten NU vad den är. Det stärker regel 2: boten ska säga vad den gör,
# inte gömma sig.
#
# Bilden byggs här i stället för att checkas in som en binär fil, så att den går
# att läsa, granska och ändra i en diff.
#
# Resultatet är en Y4M-fil eftersom det är det enda format Chromium tar emot via
# --use-file-for-fake-video-capture. Filen loopas av webbläsaren.
set -e

UT="${1:-/app/assets/lyssna.y4m}"
TMP="$(mktemp -d)"
FONT_B=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
FONT_R=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf

# FormA(I):s färger, samma som i gränssnittet: navy-bakgrund, teal logotyp.
BG=0x1B2A38
TEAL=0x0E9594

# 640x360 räcker gott. Teams skalar ändå ned deltagarrutor, och varje extra
# pixel är CPU som ska delas med whisper på samma sex kärnor.
ffmpeg -y -loglevel error -f lavfi -i "color=c=${BG}:s=640x360:d=1" -frames:v 1 \
  -vf "\
drawtext=fontfile=${FONT_B}:text='( FormA\\(I\\) )':fontcolor=${TEAL}:fontsize=64:x=(w-text_w)/2:y=96,\
drawtext=fontfile=${FONT_B}:text='Transkriberar mötet':fontcolor=white:fontsize=30:x=(w-text_w)/2:y=186,\
drawtext=fontfile=${FONT_R}:text='Texten stannar på organisationens egen server':fontcolor=0xB8C6D0:fontsize=21:x=(w-text_w)/2:y=232" \
  "${TMP}/logo.png"

# Några sekunder stillbild vid låg bildfrekvens. Chromium loopar filen, så det
# blir en stillastående ruta i mötet — ingen animation som drar CPU.
ffmpeg -y -loglevel error -loop 1 -i "${TMP}/logo.png" -t 4 -r 5 \
  -pix_fmt yuv420p -f yuv4mpegpipe "${UT}"

rm -rf "${TMP}"
echo "skrev ${UT} ($(wc -c < "${UT}") byte)"
