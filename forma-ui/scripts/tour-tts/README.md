# Rundturernas röst (TTS) — regenerering

Berättarrösten är **förinspelad** via FormA(I)-gatewayen med OpenAI:s TTS
(`formai-tts` = `gpt-4o-mini-tts`, röst **`nova`**). Klippen ligger i
`forma-ui/public/tour-audio/<rundtur>/tour-<steg>.mp3`. Saknas en fil faller rundturen
tillbaka på webbläsarens taluppläsning (svensk röst, t.ex. Bengt på Windows).

## Rundturer och var de startas
| id | Var | Startas från |
|----|-----|--------------|
| `kom-igang` | Startsidan | knapp "Visa mig hur — rundtur (1 min)" |
| `skapa` | Startsidan | knapp "Rundtur: Skapa (öppet läge)" |
| `publicera` | Mina appar | knapp i sidhuvudet (visas när du har minst en app) |
| `ds-admin` | Tillåtna domäner (admin) | knapp i sidhuvudet |
| `transkript` | `/transkript` (policy-tjänsten) | knapp under ingressen |
| `klassning` | `/classification` (DS-Admin) | knapp i sidhuvudet |
| `gallring` | `/gallring` (DS-Admin) | knapp i sidhuvudet |
| `skyddsracken` | `/bakom-kulisserna` | knapp i sidhuvudet |

## Texten bor på ETT ställe
`forma-ui/src/tours.json`. Den läses av:
- React-komponenterna via `src/lib/tours.ts` (`buildTour`),
- transkript-sidan via `/tours.json` (publiceras av vite-pluginen i `vite.config.ts`),
- detta script när rösten spelas in.

Ändrar du en text eller lägger till ett steg: **kör om TTS för den rundturen**, annars
säger rösten fortfarande den gamla texten. Komponenten bidrar bara med `target`/`onEnter`
— antalet steg i koden måste matcha antalet i JSON (annars varnar `buildTour` i konsolen).

## Så regenererar du (kräver serveråtkomst — gatewayen finns bara där)
Gatewayen (`litellm`, modell `formai-tts`) nås bara inifrån serverns docker-nät. Kör därför på
servern (se `reference_server_ssh` i minnet: `ubuntu@<serverns-ip>`, PowerShell + `.pem`).

```bash
# 1. Kopiera scripten till servern (tours.json hämtas ur repot av run_tts.sh):
scp -i ~/.ssh/formai.pem forma-ui/scripts/tour-tts/gen_tts.py ubuntu@<serverns-ip>:/opt/formai/gen_tts.py
scp -i ~/.ssh/formai.pem forma-ui/scripts/tour-tts/run_tts.sh  ubuntu@<serverns-ip>:/opt/formai/run_tts.sh

# 2. På servern (git pull först så tours.json är aktuell):
cd /opt/formai && git pull --ff-only
bash run_tts.sh nova                    # alla rundturer
bash run_tts.sh nova skapa publicera    # bara utvalda

# 3. Hämta hem klippen till repot och committa:
scp -i ~/.ssh/formai.pem -r 'ubuntu@<serverns-ip>:/opt/formai/_tour_audio_out/*' forma-ui/public/tour-audio/

# 4. Städa på servern: rm -rf gen_tts.py run_tts.sh _tour_audio_out
# 5. Committa mp3:erna, pusha, bygg om forma-ui på servern (se HANDOVER-doc).
```

## Byta röst / språkton
- Röst: `bash run_tts.sh shimmer` (alloy, nova, shimmer, onyx, echo, sage, verse …).
- Ton/uttal: ändra `INSTR` i `gen_tts.py` (gpt-4o-mini-tts lyder `instructions`).
- Modell: `formai-tts` är definierad i `litellm/config.yaml`. Byt till `tts-1-hd` för högre
  kvalitet (dyrare) genom att peka om aliaset där och starta om `litellm`.

## Viktigt (dataskydd)
`formai-tts` går till OpenAI (USA). Skicka **bara fast, publik text utan personuppgifter** hit —
rundturernas manus är sådant. Använd ALDRIG denna väg för användarinnehåll.
