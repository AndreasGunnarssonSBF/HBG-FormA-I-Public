# Genererar rundturernas berättarröst via FormA(I)-gatewayen (formai-tts = OpenAI gpt-4o-mini-tts).
# Körs INNE i app-sandbox-containern (når http://litellm:4000 direkt). Nyckel via env TTSKEY.
#
# Texten läses från tours.json — SAMMA fil som React-komponenterna och transkript-sidan
# använder. Därför kan text och röst inte glida isär: ändrar du en text, kör om detta script
# för den rundturen. Filerna hamnar i <ut>/<rundtur>/tour-<steg>.mp3 och ska kopieras till
# forma-ui/public/tour-audio/<rundtur>/. Se README.md i denna mapp.
#
# Texten är FAST, publik produkttext utan personuppgifter → klass öppen, ok mot USA-modell.
#
# Användning:  python gen_tts.py [ut-katalog] [rundtur ...]     (utan rundtur = alla)
import json
import os
import sys
import urllib.request

OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/tour-audio"
VALDA = sys.argv[2:]                                # tomt = alla rundturer i tours.json
KEY = os.environ["TTSKEY"]
URL = "http://litellm:4000/v1/audio/speech"
VOICE = os.environ.get("TTSVOICE", "nova")          # alloy/nova/shimmer/onyx/echo/sage/…
ALIAS = os.environ.get("TTSMODEL", "formai-tts")       # litellm-alias → väljer OpenAI-nyckel
INSTR = ("Tala tydlig, vänlig och professionell svenska i lugnt, inbjudande tempo. "
         "Detta är en guidad rundtur för kommunala medarbetare.")

# tours.json ligger i forma-ui/src/. På servern körs scriptet ensamt i containern, så vi
# letar på flera ställen: bredvid scriptet, i repots layout, och i /tmp (kopierad dit).
KANDIDATER = [
    os.environ.get("TOURSJSON", ""),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "tours.json"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src", "tours.json"),
    "/tmp/tours.json",
]
for kandidat in KANDIDATER:
    if kandidat and os.path.exists(kandidat):
        TOURS_PATH = kandidat
        break
else:
    sys.exit("Hittar inte tours.json. Kopiera forma-ui/src/tours.json till /tmp/tours.json "
             "eller peka ut den med TOURSJSON=<sökväg>.")

with open(TOURS_PATH, encoding="utf-8") as f:
    TOURS = {k: v for k, v in json.load(f).items() if not k.startswith("_")}


def synth(text, path):
    body = json.dumps({"model": ALIAS, "input": text, "voice": VOICE,
                       "response_format": "mp3", "instructions": INSTR}).encode("utf-8")
    req = urllib.request.Request(URL, data=body, method="POST",
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    with open(path, "wb") as fh:
        fh.write(data)
    return len(data)


rundturer = VALDA or list(TOURS)
print(f"Källa: {TOURS_PATH}  röst={VOICE}  modell={ALIAS}")
totalt = klart = 0
for tour in rundturer:
    if tour not in TOURS:
        print(f"HOPPAR ÖVER okänd rundtur: {tour}")
        continue
    katalog = os.path.join(OUT, tour)
    os.makedirs(katalog, exist_ok=True)
    steg = TOURS[tour]["steg"]
    print(f"\n== {tour} ({len(steg)} steg) ==")
    for i, s in enumerate(steg):
        totalt += 1
        mal = os.path.join(katalog, f"tour-{i}.mp3")
        try:
            print(f"  {tour}/tour-{i}.mp3  {synth(s['text'], mal)} bytes")
            klart += 1
        except Exception as e:
            msg = e.read()[:200] if hasattr(e, "read") else b""
            print(f"  {tour}/tour-{i}.mp3  FEL: {e} {msg}")
            break

print(f"\nKLART: {klart}/{totalt} klipp i {OUT} (röst={VOICE}, modell={ALIAS})")
