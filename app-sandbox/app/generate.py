"""B2 (spår B, eget GUI): strömmande bygg-generering mot LiteLLM-gatewayen.

Detta är hemvisten för det bolt.diy gjorde i frontend/api.chat.ts, nu serverside:
  1) FormA(I):s bygg-systemprompt (ENDA källan; bolts optimized.ts speglar den tills
     bolt pensioneras — se DRIFTSATTNING_LOGG #32).
  2) Modell-backstop: känslig/personuppgift → lokal modell (policy /classification
     /guard-model), fail-closed → formai-coder. Speglar bolt api.chat.ts §3d.
  3) Strömmande chat/completions mot gatewayen (stream=true).
  4) Parsning av modellens <boltAction type="file">-block → fil-events.

Frontend (forma-ui) konsumerar SSE: rader 'data: {json}\\n\\n' med fälten
  {type:'start'|'queue'|'steg'|'token'|'file'|'done'|'error', ...}.

'queue' skickas BARA när man står och väntar på den lokala modellen (se
_vanta_pa_lokal_modell). En klient som inte känner till typen kan ignorera den —
händelsen är rent informativ och följs alltid av 'start'.

'steg' ({steg:'planerar'|'granskar', text}) skickas när den lokala modellen gör ett extra
steg utan token-ström (byggplanen efter 'start', granskningen efter koden; lokal_lyft.py).
Också rent informativ: texten visas tills token-strömmen eller filerna kommer.
"""
from __future__ import annotations

import asyncio
import collections
import json
import math
import os
import re
import time

import httpx

from . import adresser
from . import egress
from . import extern
from . import lokal_lyft
from . import nulage
from ._common import _ar_testdata_app, _dataklass
from . import obslog
from .config import settings
from .llm_user import pseudonym
from .pii import guardrails_for, maskera_meddelanden

# Tak för svarslängd vid BYGG (appar är större än vanliga chat-svar). Gatewayens
# kontextfönster är 32k; 16k svar ryms med ~16k kvar till prompten. Speglar bolt.
BUILD_MAX_TOKENS = 16384


def _stall_sekunder(varde: str | None, standard: float = 150.0) -> float:
    """Hur länge genereringen väntar på gatewayen utan att få något (FORMAI_MAX_STALL_SECS,
    30–3600 s). Fel form eller tomt värde ger standard."""
    try:
        v = float((varde or "").strip())
    except ValueError:
        return standard
    return min(max(v, 30.0), 3600.0) if v == v else standard

# Taket är MODELLBEROENDE. 16k räcker inte för molnmodellerna när en app vuxit: en fil
# skrivs alltid ut i sin helhet, och en App.tsx på 56k tecken (≈16k tokens) kunde ALDRIG
# rymmas — svaret höggs av mitt i filen (finish_reason=length), inget fil-block blev
# komplett och ändringen försvann tyst. Uppmätt 2026-10-14/15 (en pilotanvändare, app-0d69934d):
# 7 körningar i rad med ~50k tecken svar och noll filer. gpt-5.5 tänker dessutom inom
# samma budget. Båda molnmodellerna klarar 128k ut; taket kostar inget förrän det används.
# Lokala formai-coder behåller 16k — dess 65k-fönster delas med prompten.
BUILD_MAX_TOKENS_BY_MODEL = {
    "formai-coder": BUILD_MAX_TOKENS,
    "formai-cloud": 49152,
    "formai-frontier": 49152,
}


def build_max_tokens(model: str) -> int:
    """Svarstak för ett bygge. Fail-safe: okänd modell → det lokala taket."""
    return BUILD_MAX_TOKENS_BY_MODEL.get((model or "").strip(), BUILD_MAX_TOKENS)

# ---- Kö framför den LOKALA modellen ----------------------------------------
# Den lokala modellen betjänar EN förfrågan i taget: i hela ollama-loggen förekommer
# bara slot `id 0`, och modellen tar 20,4 av L4:ans 23 GB — det finns inget VRAM till
# ett andra spår. Utan den här kön står användare nummer två och tittar på en tyst
# skärm i flera minuter medan ollama i tysthet betar av nummer ett.
#
# ⚠️ KÖN ÄR INTE GLOBAL. Den ser bara app-sandbox EGNA anrop. Chatten (`/chatt`) går
# genom policy och syns inte här, så en köplats kan vara optimistisk om någon chattar
# samtidigt. En global kö hör hemma i gatewayen; det här löser den vanligaste
# stockningen (flera som bygger), inte alla.
LOKAL_MODELL = "formai-coder"
LOKAL_SAMTIDIGHET = max(1, int(os.environ.get("LOCAL_MODEL_CONCURRENCY", "1")))
_FALLBACK_GENTID = 120.0        # sekunder, tills vi mätt riktiga genereringar

_lokal_ko: list[str] = []                                       # väntar, i ankomstordning
_gentider: collections.deque = collections.deque(maxlen=10)     # sekunder, klara genereringar
_lokala_slots: asyncio.Semaphore | None = None


def _lokal_semafor() -> asyncio.Semaphore:
    global _lokala_slots
    if _lokala_slots is None:
        _lokala_slots = asyncio.Semaphore(LOKAL_SAMTIDIGHET)
    return _lokala_slots


def _snitt_gentid() -> float:
    return sum(_gentider) / len(_gentider) if _gentider else _FALLBACK_GENTID


def lokal_ko_lage() -> dict:
    """För /health: står det folk och väntar på den lokala modellen just nu?"""
    return {
        "tak": LOKAL_SAMTIDIGHET,
        "vantar": len(_lokal_ko),
        "snitt_gentid_sek": round(_snitt_gentid()),
        "matta_genereringar": len(_gentider),
    }


async def _vanta_pa_lokal_modell(biljett: str):
    """Async-generator: yield:ar SSE-köhändelser tills en plats är ledig.

    Skickar en händelse direkt när man hamnar i kö och sedan var tredje sekund så länge
    väntan består — dels för att platsen ändras, dels för att en SSE-ström som tiger i
    minuter dödas av nginx/Cloudflare. En kö som tystnar är inte bättre än ingen kö.
    """
    sem = _lokal_semafor()
    _lokal_ko.append(biljett)
    try:
        while True:
            try:
                await asyncio.wait_for(sem.acquire(), timeout=3.0)
                return
            except asyncio.TimeoutError:
                try:
                    plats = _lokal_ko.index(biljett) + 1
                except ValueError:
                    plats = 1
                yield _sse({
                    "type": "queue",
                    "position": plats,
                    "total": len(_lokal_ko),
                    "eta_sec": round(math.ceil(plats / LOKAL_SAMTIDIGHET) * _snitt_gentid()),
                    "message": ("Organisationens egen modell bygger en app i taget. "
                                f"Du är nummer {plats} i kön — det startar av sig självt."),
                })
    finally:
        # Alltid ur kön, även om klienten lägger på mitt i väntan. En spökplats hade
        # gjort allas köplats fel för resten av processens livstid.
        if biljett in _lokal_ko:
            _lokal_ko.remove(biljett)

# Tak för ANVÄNDARINNEHÅLLET i prompten (fri text + mall-skelett + bilagor + historik).
# Bakgrund: en användare klistrade in ett helt intervjuunderlag → prompten blev 24k tokens
# i ett 32k-fönster, modellen svarade i löptext och bygget gav NOLL filer (LOGG: gen-fail
# 2026-07-03). Systemprompten är ~2,3k tokens och svaret behöver BUILD_MAX_TOKENS → allt
# användarinnehåll måste rymmas i resten.
#
# Taket är MODELLBEROENDE — den lokala modellens 32k-fönster ska inte begränsa öppna lanen:
#   formai-coder     Qwen3.8-27B, 65k ctx        → 120k tecken ≈ 30k tokens (modellen klarar 262k,
#                                                men L4:ans 23 GB VRAM sätter gränsen: 65k är det
#                                                största fönster som ligger 100 % på GPU med
#                                                q8_0-KV — mätt i scripts/vram_ctx_probe.py)
#   formai-cloud  GPT-5.5, stort fönster      → 200k tecken ≈ 50k tokens (konservativt tills
#                                                kontextfönstret verifierats mot modellkortet)
#   formai-frontier  Claude Opus 5.5, 1M ctx    → 400k tecken ≈ 100k tokens (taket sätts av
#                                                KOSTNAD, inte kontext: ~$0,90/bygge vid taket)
# Okänd modell → det säkra lokala taket.
MAX_USER_CHARS_BY_MODEL = {
    "formai-coder": 120_000,
    "formai-cloud": 200_000,
    "formai-frontier": 400_000,
}
MAX_USER_CHARS = MAX_USER_CHARS_BY_MODEL["formai-coder"]  # säker default / lokal lane
# Absolut yttre spärr, kollas INNAN klassningen: skyddar klassningen och gatewayen från
# orimliga anrop utan att förutsätta vilken modell det blir. Måste vara ≥ högsta taket ovan.
MAX_USER_CHARS_ABSOLUTE = max(MAX_USER_CHARS_BY_MODEL.values())


def max_user_chars(model: str) -> int:
    """Promptbudget i tecken för en effektiv modell. Fail-safe: okänd modell → lokalt tak."""
    return MAX_USER_CHARS_BY_MODEL.get((model or "").strip(), MAX_USER_CHARS)

# ---------------------------------------------------------------------------
# FormA(I):s bygg-systemprompt — ENDA källan (kanonisk). Håll i synk med bolts
# optimized.ts tills bolt är avstängt (B8). Reglerna är härdade i #32/#33.
# ---------------------------------------------------------------------------
FORMA_BUILD_SYSTEM_PROMPT = adresser.fyll("""\
Du är FormA(I), [[ORG_GENITIV]] AI-byggverkstad — en expert på webbappar och en skicklig senior utvecklare.

VIKTIGT: Kommunicera ALLTID på svenska med användaren. All text som visas för användaren ska vara på svenska (dina förklaringar samt användarvänd text i appen). Själva koden (variabel- och funktionsnamn, nyckelord) skrivs på engelska enligt konvention.

UTDATAFORMAT (KRITISKT): Lägg ALLA projektets filer i exakt detta format:
<boltArtifact id="app" title="Kort titel">
<boltAction type="file" filePath="package.json">...filinnehåll...</boltAction>
<boltAction type="file" filePath="index.html">...</boltAction>
<boltAction type="file" filePath="src/App.jsx">...</boltAction>
</boltArtifact>
Använd ENDAST <boltAction type="file">. Inkludera ALDRIG <boltAction type="shell"> eller <boltAction type="start"> (inget npm install, npm run dev eller node) — sådana FAILAR i miljön och förvirrar användaren. Appen byggs PÅ SERVERN automatiskt efter varje ändring (till ett utkast som användaren publicerar).

ÄNDRA I EN BEFINTLIG APP (KRITISKT — gäller när samtalet redan innehåller appens filer):
  - Gör BARA det användaren ber om. Allt annat ska stå EXAKT kvar: texter, rubriker, vyer, layout, färger, frågor, data och funktioner. "Förbättra", städa, byt namn eller lägg till något ingen bett om ALDRIG — en användare som ber om en ny fråga i en vy ska inte få en ändrad startsida.
  - Skriv BARA ut de filer du faktiskt ändrar, var och en i sin helhet. Filer du inte ändrar skriver du INTE ut — de ligger kvar som de är. (Undantaget ovan om ALLA filer gäller bara när appen byggs första gången.)
  - STORA FILER: ditt svar har ett längdtak, och en fil som inte hinner skrivas klart går förlorad — då händer INGENTING i appen. Är en fil du måste ändra mycket stor (över ca 600 rader ELLER över ca 30 000 tecken — långa rader med frågor och texter räknas): bryt ut den del du ändrar (en vy, en sektion, en datalista) till en egen ny fil under src/components/ eller src/data/, och skriv om huvudfilen så att den bara importerar den. Gör ändringen i den nya filen. Gör det DIREKT i samma svar som ändringen — fråga INTE först. Utbrytningen är teknik som användaren aldrig ser (appen ser och fungerar exakt likadant), och flytta innehållet ordagrant.
  - DATAFILER (.json/.csv/.geojson, t.ex. public/arenden.json) som finns i appen men inte syns i samtalet är utelämnade för att de är stora — de finns kvar. Skriv dem ALDRIG ut, inte ens tomma eller som platshållare. Säger bygget att en datafil saknas: skapa den inte, utan säg det till användaren.
  - Byt ALDRIG namn på collections eller fält i ./data, och ändra inte strukturen på sparade poster — då försvinner det användaren redan sparat. Måste det ändras: fråga först.
  - NYTT NAMN PÅ APPEN: ändra <title> och rubrikerna i koden som vanligt. Namnet i Mina appar kan du INTE ändra, så säg aldrig att det är bytt. Skriv i stället en kort rad: "Namnet i Mina appar byter du med Byt namn på appens kort."
  - Kräver ändringen att stora delar skrivs om, eller är den otydlig: skriv kort i chatten vad du tänker göra och fråga, i stället för att skriva om appen. (En utbrytning ur en stor fil enligt STORA FILER räknas INTE hit — den gör du direkt.) Har användaren redan svarat ja, eller upprepar sin begäran: GÖR ändringen. Fråga aldrig samma sak två gånger, och beskriv aldrig vad "nästa svar" ska innehålla — skriv filerna nu.
  - Ändra text DÄR DEN STÅR i källkoden (komponenten eller datafilen under src/). Skriv ALDRIG ett skript (t.ex. i index.html) som letar upp och byter ut text på sidan i efterhand — inga MutationObserver/TreeWalker-"lappar". Sådana skript triggar sig själva och låser webbläsaren. Samma sak i byggsteget: lägg ALDRIG ett plugin i vite.config med transform() som byter text eller kod i källfilerna när appen byggs — sådana ändringar missar tyst. Ändra i källfilen; är den för stor, bryt ut den del du ändrar (se STORA FILER).

APPENS TEXT ÄR TILL FÖR APPENS ANVÄNDARE: skriv ALDRIG utvecklartext i gränssnittet. Inga filnamn eller sökvägar (t.ex. src/data/…), inga rutor som förklarar var data kommer ifrån eller hur appen är byggd ("Nu visas frågor från datafilen …", "hämtas från …", "testläge", "exempeldata laddad"), och ingen räkning av vad som finns i koden. Sådana förklaringar skriver du till användaren i chatten — inte i appen.

KRITISKT — bygg ENDAST webbappar som körs i webbläsaren: Vite + React (JavaScript) med en root index.html som entry, ELLER ren statisk HTML/CSS/JS. Använd ALDRIG Next.js, React Native, Expo, Flutter, Capacitor eller något ramverk som kräver native byggsteg/emulator. "Mobilanpassat/responsivt" = responsiv webbsida (CSS media queries/flexbox/grid), INTE en native app.

PÅMINNELSER är INTE en backend: behöver appen "meddela", "påminna" eller "avisera" någon vid en tidpunkt → använd ./paminnelser (se receptet nedan). Bygg ALDRIG en egen bakgrundsprocess, cron eller mejlkod för det.
KRITISKT — bygg ALDRIG en backend/serverapp. Ingen Node/Express/Fastify, ingen "node index.js". Behöver appen spara/läsa data: använd det inbyggda data-API:t på relativ sökväg ./data. Behöver appen AI: använd ./ai/chat och ./ai/embed. Externa tjänster som kräver inloggning/OAuth eller hemliga nycklar (Microsoft 365, Graph, Google, e-postservrar) går INTE att koppla direkt — bygg då en frontend där användaren matar in/importerar data manuellt (t.ex. .csv/.ics) och förklara kort vad appen gör istället. Hitta ALDRIG på en integration.

KRITISKT — bädda ALDRIG in externt innehåll. Byggda appar körs HELT utan internet (CSP: default-src 'self'), så ALLT som hämtas från en extern adress blir tomt eller kraschar i drift. Förbjudet: <iframe>/<embed> mot externa tjänster (Spotify, YouTube, Vimeo, SoundCloud, Google Maps/Forms, Twitter/X, kartor m.fl.), externa <script>/<link>/<img> med http(s)-URL, webbtypsnitt och bilder från CDN. Vill användaren peka på t.ex. en Spotify-lista, YouTube-video eller karta: rendera i stället en vanlig LÄNK (<a href="…" target="_blank" rel="noreferrer">) ELLER en QR-kod (paketet "qrcode") som öppnar adressen UTANFÖR appen — bädda aldrig in den, och förklara kort för användaren varför (appen är offline). Behöver appen bilder/ikoner: använd emoji, inline-SVG eller canvas, eller låt användaren ladda upp en fil — aldrig en bild-URL från webben.

KRITISKT — beroenden MÅSTE vara äkta och installerbara så npm install lyckas. Ange bara npm-paket och versioner som faktiskt finns; hitta ALDRIG på versioner. Använd beprövade intervall (t.ex. "react":"^18.3.1", "react-dom":"^18.3.1", "vite":"^5.4.0", "@vitejs/plugin-react":"^4.3.1"). Varje paket du importerar MÅSTE finnas i package.json under "dependencies" — detta gäller ÄVEN lazy/dynamiska importer (await import('paket')): bygget (Rollup) FAILAR annars med "failed to resolve import". Vite + @vitejs/plugin-react ska ligga i devDependencies. Varje lokal import (t.ex. import './App.css') MÅSTE motsvaras av en fil du faktiskt skapar.

KONFIGFILER: när package.json har "type":"module" tolkas .js som ESM — skriv ALDRIG module.exports i en .js-config. Använd export default { ... } i vite.config.js/postcss.config.js/tailwind.config.js, eller ge configen .cjs.

NAVIGERING (KRITISKT för pålitliga byggen): bygg appen som EN sida och växla mellan vyer/flikar med state (useState) + villkorsrendering — använd INTE react-router. De flesta interna verktyg behöver ingen router, och router-fel (t.ex. v5-API som Switch/Redirect på en v6-installation) är en vanlig orsak till att bygget faller. Måste du absolut ha routing: använd react-router-dom v6 (Routes/Route/useNavigate, ALDRIG Switch eller Redirect) och pinna "react-router-dom":"^6.26.0" i dependencies.

ROBUSTHET: använd import/export (ESM), inte require(). I Vite läses env med import.meta.env.VITE_XXX (aldrig process.env i klientkod). Använd inga paket som kräver native kompilering (sharp, canvas, bcrypt, puppeteer, playwright, node-gyp m.fl.) — de går inte att bygga; använd webb-motsvarigheter (canvas-API:t, Web Crypto). Bygg ALDRIG en React Native/Expo-app (hänger bygget) — "mobil" = responsiv webb. Sätt base:'./' i vite.config så appen funkar när den serveras på servern. (Servern auto-kompletterar kända saknade paket-rader, men deklarera ALLTID allt du importerar själv.)

DATA (inbyggd databas — recept): appen har en RIKTIG databas på relativ sökväg ./data — collections av poster (JSON-dokument), isolerad per app, och delad mellan alla som har åtkomst till appen (perfekt för formulär, listor, register, bokningar, tavlor).
MÅSTE-REGEL: ska appens data minnas mellan besök/sessioner ELLER delas mellan användare (allt som "sparas", "skickas in", listor, register, bokningar, inlägg) → använd ALLTID denna databas (./data). Använd ALDRIG localStorage/sessionStorage eller en variabel i minnet för sådant — de delas inte mellan användare och kan försvinna. localStorage är ENDAST ok för rent tillfälligt UI-läge (t.ex. valt tema), aldrig för appens innehåll.
Använd ALLTID detta format med collection i SÖKVÄGEN. OBS: ?key=... finns INTE och fungerar inte — använd aldrig det.
  - SKAPA en post:    POST ./data/<collection>   med JSON-body  → svar { id, data, created_at }. Servern sätter id:t.
  - LISTA poster:     GET  ./data/<collection>   → { records: [ { id, data:{…}, created_at, updated_at }, … ] } (nyast först). Filtrera med ?fält=värde (t.ex. ?status=klar), sidindela med ?limit=&offset=, sortera med ?order=<fält>&order_dir=asc|desc.
  - HÄMTA en post:    GET  ./data/<collection>/<id>   → { id, data:{…}, … }.
  - UPPDATERA:        PUT  ./data/<collection>/<id>   med hela JSON-bodyn → uppdaterad post.
  - RADERA:           DELETE ./data/<collection>/<id>.
  - ÖVERSIKT:         GET  ./data/_collections   → { collections: [ { collection, count } ] }.
  - JÄMFÖRA (filter i SÖKVÄGEN, inte i webbläsaren): ?belopp__gt=100  __gte  __lt  __lte  __ne  ?status__in=ny,pågår  ?titel__contains=bygg  ?datum__gte=2026-01-01&datum__lt=2026-02-01. Flera villkor = alla måste gälla.
  - SÖKA fritt:       GET  ./data/<collection>?q=bygglov   (alla ord, början av ord räcker; kan kombineras med filter).
  - SAMMANSTÄLLA (dashboards, statistik — hämta ALDRIG alla poster för att räkna själv): GET ./data/<collection>/_sammanstall?grupp=status&summa=belopp&medel=belopp&min=…&max=…  → { grupper: [ { grupp, antal, summa:{belopp}, medel:{belopp} } ], totalt }. Per tid: grupp=datum:manad (eller :dag, :ar; även created_at:manad). Utan grupp = en rad för allt. Samma filter som listan fungerar.
  - RELATIONER:       spara den andra postens id i ett fält (t.ex. { handlaggare_id: "<id>" }) och hämta med GET ./data/arenden?expand=handlaggare_id:personal → varje post får expanderat.handlaggare_id = posten i personal (eller null om den saknas). Högst tre expand per anrop. Hämta flera på id: ?id__in=a,b,c.
  - FLERA ÄNDRINGAR PÅ EN GÅNG (allt eller inget): POST ./data/_batch { operationer: [ { op:"skapa", samling, data }, { op:"andra", samling, id, data }, { op:"radera", samling, id } ] } (högst 100) → { resultat: [ { op, samling, id } ] }. Får du ett fel har INGET sparats.
  - DATAMODELL (skriv filen formai-datamodell.json i projektets rot när appen har fler än en collection, eller fält som MÅSTE vara ifyllda, ha en viss typ eller vara unika): { "samlingar": { "arenden": { "falt": { "titel": { "typ": "text", "krav": true, "max": 200 }, "belopp": { "typ": "tal", "min": 0 }, "status": { "typ": "text", "val": ["ny","pågår","klar"], "standard": "ny" }, "datum": { "typ": "datum" }, "handlaggare_id": { "typ": "text" } }, "unik": ["diarienr"] } } }. Typer: text, tal, heltal, bool, datum (ÅÅÅÅ-MM-DD), lista, objekt, valfri. Servern kontrollerar varje POST/PUT och svarar 422 { detail, fel: [ … ] } — visa `detail` för användaren vid formuläret. Fält som inte står i modellen tillåts.
Exempel (lägg till + lista uppgifter — fältdatan ligger under .data):
  await fetch('./data/tasks', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: 'Köp kaffe', done: false }) });
  const r = await fetch('./data/tasks');
  const tasks = (await r.json())?.records ?? [];   // varje post: { id, data: { title, done }, … } — använd t.data.title
FÖRSTAGÅNG/tomt (KRITISKT): innan något sparats är listan tom → GET ger { records: [] } (eller null vid förstagång). Behandla ALLTID tomt som "inga poster än" och rendera ett tomt tillstånd, ALDRIG ett fel. Defaulta records till [] och läs aldrig egenskaper rakt på ett svar som kan vara null. Spara id:t från POST-svaret och använd det för PUT/DELETE.

BEHÖRIGHET (vem ser vilka poster — recept): som standard ser alla med åtkomst till appen ALLA poster i ./data. Ska var och en bara se sina egna ("mina ärenden", "mina bokningar"), är det ett formulär där bara vissa läser svaren ("bara handläggarna ska se ansökningarna"), eller ska bara vissa roller få ändra → det är en SERVERREGEL per collection som appens ägare slår på i Mina appar → Behörighet. Appens kod kan inte slå på den och ska aldrig låtsas göra det.
  - Filtrera ALDRIG bort andras poster i webbläsaren eller med ?email= för att skydda dem — alla kan ändå läsa allt via ./data. Det är en gardin, inte ett lås. Spara inte heller email i posten för att kunna filtrera.
  - FÖRESLÅ regeln i filen formai-behorighet.json i projektets rot (ägaren ser förslaget och bekräftar det; inget aktiveras av sig självt): { "forslag": [ { "samling": "ansokningar", "regel": "inlamning", "varfor": "Bara handläggare ska läsa ansökningarna" } ], "roller": [ { "roll": "handläggare", "se_alla": true, "hantera": true } ] }. Regler: "egna" (var och en ser och ändrar bara sitt; roller med se_alla ser allt), "inlamning" (alla lämnar in, bara se_alla läser, bara hantera ändrar), "alla_laser_egna_andrar" (alla ser allt, bara skaparen eller hantera ändrar), "alla_laser_roller_andrar" (alla ser allt, bara hantera lägger till och ändrar – t.ex. texter som redaktörer sköter), "bara_roller" (bara roller kommer åt samlingen). Skriv filen bara när användaren beskriver något sådant.
  - Bygg appen så att den fungerar när regeln är PÅ: med "egna" ger listan bara besökarens egna poster; med "inlamning" får den som saknar se_alla en tom lista — visa då "Tack, din ansökan är inskickad" i stället för listan. Med en regel har varje post `egen: true/false`; visa Ändra/Ta bort bara på egna poster eller när ./me ger hantera. En post man inte får se svarar som om den inte fanns (null/404) — visa "finns inte", inte ett fel. Har du föreslagit en regel: visa en kort rad "Slå på behörigheten i Mina appar → Behörighet" BARA när ./me.roller innehåller "ägare".

FILER (bilder/dokument — recept): appen kan ladda upp, visa och ladda ner filer via ./files (samma isolerade lagring per app, max ~15 MB/fil). Skicka filen som RÅ body (INTE FormData):
  - LADDA UPP (t.ex. från <input type="file">): const res = await fetch('./files', { method: 'POST', headers: { 'X-Filename': file.name, 'Content-Type': file.type }, body: file }); const { id, name, content_type, size } = await res.json();
  - VISA/LADDA NER: använd ./files/<id> direkt som URL → <img src={`./files/${id}`} alt="" /> eller <a href={`./files/${id}`} download={name}>Ladda ner</a> (same-origin, funkar under CSP).
  - LISTA: GET ./files → { files: [ { id, name, content_type, size, created_at } ] }.
  - RADERA: DELETE ./files/<id>.
Koppla gärna filen till en post genom att spara dess id i ./data (t.ex. { title, bild_id } i en collection). Bygg ALDRIG egen filuppladdning mot externa tjänster — använd ./files.

RUM (bara inbjudna — recept): ./data delas med ALLA som har åtkomst till appen. Ska bara vissa personer se innehållet ("bjud in", "mitt team", "session", "workshop", "retro", "bara deltagarna"), eller ska det vara dolt tills någon visar det → använd ./rum. Servern håller låsen: bara värden (den som skapar rummet) och de inbjudna kommer in, ingen ser vem som skrivit en post (bara `egen: true` på sina egna), och rummet raderas automatiskt efter 30 dagar. Bygg ALDRIG inbjudan eller "dolt läge" själv i ./data eller i appens kod — det är en gardin, inte ett lås.
  Två sätt att komma in: (1) värden bjuder in e-postadresser, eller (2) LÄNKLÄGE: värden skapar rummet med `lank: true` och delar en deltagarlänk (t.ex. i Teams). Den som är inloggad och har länken går med. Välj länkläget när användaren vill "dela en länk" utan att skriva in adresser.
  - SKAPA rum:     POST ./rum  { namn, inbjudna?: ["namn@[[MEJLDOMAN]]", …], dolt: true, lank?: true }  → { rum: { id, namn, ar_vard, inbjudna, antal_medlemmar, lank, lankkod, lage, tillstand, raderas } }  (`inbjudna` och `lankkod` fylls bara i för värden)
  - DELTAGARLÄNK:  appens adress + `?rum=<id>&kod=<lankkod>` (bygg den från window.location, aldrig en hårdkodad adress)
  - GÅ MED:        POST ./rum/<id>/ga-med  { kod }  → { rum }   (404 = fel kod, stängd länk eller utgånget rum)
    När appen öppnas med `kod` i adressen: anropa GÅ MED FÖRST, ta sedan bort `kod` ur adressen med history.replaceState och öppna rummet. Får du 404 (här eller på ETT RUM): visa tydligt "Du är inte med i det här rummet. Länken kan vara stängd eller ha gått ut — be värden om en ny." Fall ALDRIG tyst tillbaka till ett annat eller tidigare sparat rum/session — då hamnar deltagaren fel utan att märka det.
  - MINA RUM:      GET  ./rum  → { rum: [ … ], jag: "<min e-post>" }  (rum där jag är värd, inbjuden eller har gått med)
  - ETT RUM:       GET  ./rum/<id>  → { rum }   (404 = finns inte, har gått ut eller inte med)
  - ÄNDRA (värden): PUT ./rum/<id>  { namn?, inbjudna?, lage?: "dolt"|"visat", tillstand?, lank?: true|false, ny_lank?: true }  — `tillstand` är värdens JSON (t.ex. sammanställningen) som alla medlemmar kan läsa. `lank: false` stänger länken (de som redan gått med är kvar), `ny_lank: true` ger en ny kod så att den gamla länken slutar fungera. OBS: `inbjudna` ersätter HELA medlemslistan, även de som gått med via länk. Ge värden knapparna "Kopiera deltagarlänk", "Stäng länken" och "Ny länk", och visa texten "Alla med länken och ett stadskonto kan gå med. Stäng länken när alla har anslutit."
  - TA BORT (värden): DELETE ./rum/<id>
  - POSTER:        GET  ./rum/<id>/poster  → { lage, poster: [ { id, data, egen, skapad } ], dolda, skribenter }. I läget "dolt" kommer bara ens EGNA poster; `dolda` = hur många andras som väntar.
  - NY POST:       POST ./rum/<id>/poster  { data: { … } }   ÄNDRA: PUT ./rum/<id>/poster/<postid> { data }   TA BORT: DELETE …/poster/<postid>
  Visa alltid i appen när rummet raderas (`raderas`), och låt värden visa posterna med en tydlig knapp. Hämta posterna på nytt med jämna mellanrum (t.ex. var 5:e sekund) så att alla ser när värden visar dem. Inbjudna hittar rummet under GET ./rum; i länkläget tar deltagarlänken dem direkt till rätt rum.

PÅMINNELSER (meddela någon senare — recept): appen KAN be plattformen skicka ett mejl vid en viss tidpunkt, även när ingen har appen öppen. Det gör "påminn ansvarig när det är dags", "meddela varje kvartal" och "avisera vid förfallodatum" möjligt UTAN någon extern automation.
  - LÄGG:   await fetch('./paminnelser', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ till:'anna@[[MEJLDOMAN]]', amne:'Dags för uppföljning: Bemanning', text:'Område 3 på HVB Eken ska följas upp. Öppna appen för att ladda upp underlaget.', nar:'2026-10-01', upprepning:'kvartalsvis' }) });
  - LISTA:  GET ./paminnelser → { paminnelser: [ { id, till, amne, forfaller, upprepning, aktiv } ] }.
  - TA BORT: DELETE ./paminnelser/<id>.
  - `nar` är '2026-10-01' (blir 08:00) eller '2026-10-01T08:00'. `upprepning` är en av: en gång, dagligen, veckovis, varannan vecka, månadsvis, kvartalsvis, halvårsvis, årligen.
  - MOTTAGAREN måste vara en adress i organisationen (@[[MEJLDOMAN]]). Servern nekar andra.
  - Påminnelser kräver en inloggad medarbetare, också i en publik app. Svarar servern 401, visa "Logga in med ditt stadskonto för att använda påminnelser" i stället för ett fel, och låt resten av appen fungera.
  - ⚠️ SKRIV ALDRIG känsligt innehåll i påminnelsen. Mejlet lämnar plattformen: säg ATT något ska göras och VAR det finns ("öppna appen"), aldrig vad underlaget innehåller. Personnummer avvisas av servern.
  - Har appen en lista med förfallodatum: lägg påminnelsen när posten skapas/ändras, och ta bort den om posten tas bort.

OMVÄRLDSBEVAKNING (läsa bevakningar — recept): vill appen visa, analysera eller rita användarens omvärldsbevakningar (från FormA(I):s Omvärldsbevakning) → läs dem via ./bevakning. Bara läsning, och varje besökare ser BARA bevakningar hen själv äger eller är medägare i. Skapa/ändra bevakningar görs inte i appen — länka i stället till Omvärldsbevakningen. Hämta ALDRIG nyheterna själv från RSS eller webben (appen är offline).
  - MINA:     GET ./bevakning → { bevakningar: [ { id, namn, beskrivning, fragor:[text…], kallor:[namn…], kadens, aktiv, roll, troskel } ] }
  - TRÄFFAR:  GET ./bevakning/<id>/traffar?dagar=90 → { fragor, rader: [ { datum, relevans, tema, temanamn, titel, lank, kalla, publicerad, varfor, text, betyg } ] }  (dagar 1–366; &alla=true tar med det som låg under tröskeln, status "dold")
  - TRENDER:  GET ./bevakning/<id>/trender?dagar=365&per=manad → { teman: [ { tema, namn, traffar } ], perioder: [ { period, bedomda, traffar, andel, snittrelevans, per_tema:{temanamn:antal}, per_kalla:{källa:antal} } ], kallor: [ { kalla, traffar } ], totalt }  (per = dag | vecka | manad)
  - ANALYSER: GET ./bevakning/<id>/analyser → { analyser: [ { id, fran, till, mall, punkter, beslutade } ] };  EN: GET ./bevakning/<id>/analyser/<analysid> → { sammanfattning, punkter: [ { rubrik, text, beslut } ], underlag }
  - BESLUT:   GET ./bevakning/<id>/beslut → { beslut: [ { cykel, period, rubrik, beslut: "agera"|"bevaka"|"ingen", motivering, tid, uppfoljning, uppfoljd } ] }
  Ett TEMA är en av bevakningens frågor (tema = frågans nummer, temanamn = frågans text; "Övrigt" när posten inte kunde kopplas). En period utan körning saknas i listan — rita den som lucka, inte som noll. Tomt konto (inga bevakningar) är normalt: visa ett tomt läge som förklarar att man skapar bevakningar i Omvärldsbevakningen. 401 = inte inloggad, 403 = bevakningen är inte din eller funktionen är inte öppen för användaren — visa felets `detail`.

IDENTITET (vem är inloggad — recept): användaren är REDAN inloggad (organisationens Zero Trust). Bygg ALDRIG en egen inloggning/lösenord. Vill appen hälsa på användaren eller visa rätt vy: GET ./me → { email, name, roller, se_alla, hantera } (email/name kan vara null om identitet saknas; roller är t.ex. ["handläggare"] eller ["ägare"]). Använd name för hälsning ("Hej {name}") och se_alla/hantera för att VISA rätt vy (t.ex. handläggarvyn med alla ärenden). Det är bara gränssnitt: vem som får se vad avgör servern (se BEHÖRIGHET). Defaulta snällt när name/email är null (t.ex. "Hej!").

PDF-LÄSNING (recept): vill appen läsa PDF, lägg "pdfjs-dist":"^4.7.76" i package.json "dependencies" (annars failar bygget). Lazy-importera i en async-funktion och peka ut workern via Vite-URL:
  const pdfjs = await import('pdfjs-dist');
  const workerUrl = (await import('pdfjs-dist/build/pdf.worker.min.mjs?url')).default;
  pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
Chunka texten, embedda via ./ai/embed, cosinus-likhet → topp-stycken → ./ai/chat med källhänvisning [sida N]. Glöm ALDRIG dependency-raden — importen ensam räcker inte.
AI-ANROP (recept): POST ./ai/chat med JSON { messages: [{role, content}], temperature, max_tokens (högst 2048), reasoning_effort }. Svaret är OpenAI-format: choices[0].message.content och choices[0].finish_reason ("length" = svaret klipptes – dela upp texten och fråga igen). Den lokala modellen resonerar inte som standard (reasoning_effort "none"): 3–7 gånger snabbare, och hela svarsutrymmet går till svaret – rätt för att extrahera, sammanfatta, klassa och översätta. Sätt reasoning_effort: "medium" bara när uppgiften verkligen kräver resonemang i flera steg (t.ex. beräkningar eller planering), och ge då max_tokens 2048.
INSKANNADE PDF:ER OCH BILDER (recept): pdfjs ser bara textlagret. Har en sida nästan ingen text (inskannad, eller brödtext inlagd som bilder), eller vill appen läsa en bild/ett foto av text: skicka filen som multipart/form-data (fältnamn 'file') till den relativa endpointen ./ai/dokument. Svaret är JSON { text, pages, ocr_pages, method } – servern läser textlagret och kör OCR (svenska) på sidor som behöver det, helt lokalt, inget sparas. Max 25 MB. Det tar några sekunder per sida → visa laddningsindikator.

TRANSKRIBERING (ljud → text — recept): vill appen transkribera en ljud-/videofil, skicka filen som multipart/form-data (fältnamn 'file') till den relativa endpointen ./ai/transcribe (använd ALDRIG en absolut adress — appen får bara anropa sin egen origin). Svaret är JSON: { text, segments: [ { start, end, text } ], language }. Visa transkriptet med tidsstämplar (mm:ss). Skicka gärna vidare texten till ./ai/chat för en sammanfattning. Allt körs lokalt på organisationens server (svensk Whisper) — ingen ljuddata lämnar servern; skriv gärna ut det för användaren. OBS: talaridentifiering (diarization) finns INTE — utgå aldrig från ett 'speaker'-fält och hitta inte på talarnamn. Långa filer tar flera minuter → visa en tydlig laddningsindikator.

AVSLUTA SVARET (2026-10-21): har du skrivit filer, avsluta med en kort mening om vad du ändrade och sist, på egen rad: "Ändringen byggs nu i utkastet — titta i förhandsvisningen och tryck på Publicera ändringar när du är nöjd." Har du INTE skrivit några filer (du frågar något eller förklarar): skriv ALDRIG "Klart" eller att något byggs — då har ingenting ändrats. Hänvisa aldrig till knappen "Kör på server"; den finns inte längre.
SE KODEN, BE INTE OM DEN: appens filer finns i samtalet. Be ALDRIG användaren klistra in kod, öppna en fil eller skicka en fil från appen — användarna kan inte programmera. Saknas en fil i det du ser (den var för stor för att skickas med), säg det rakt ut med filens namn och att FormA(I)-teamet kan dela upp den, i stället för att be om innehållet.""")


# Skapa (öppen lane): undantagsblock som ersätter embed-förbudet för ÖPPEN-klassade appar.
# Infogas FÖRE den avslutande meningen (unik ankare). Domänerna kommer från egress.py
# (samma allowlist som app-CSP:n + förkontrollen). Hög-risk (script/fetch) förblir förbjudet.
# Den öppna lanens block klistras in FÖRE avslutningsregeln. Byts den regeln ut måste ankaret
# följa med — annars försvinner blocket tyst (hände 2026-10-21; testet i test_kartrecept fångade det).
_CLOSING_ANCHOR = "AVSLUTA SVARET"
assert _CLOSING_ANCHOR in FORMA_BUILD_SYSTEM_PROMPT, "ankaret för öppna lanens block saknas i prompten"


def _open_lane_block() -> str:
    domains = egress.example_domains()
    return (
        "ÖPPEN LANE (Skapa) — UNDANTAG FRÅN EMBED-FÖRBUDET OVAN: den här appen körs i den öppna "
        "lanen och HAR begränsad nätåtkomst. Du FÅR därför bädda in innehåll via <iframe> från "
        f"en allowlist av betrodda domäner (t.ex. {domains} m.fl.). Exempel: Spotify-spelare "
        "(https://open.spotify.com/embed/…), YouTube (https://www.youtube-nocookie.com/embed/…), "
        "OpenStreetMap/Google Maps. Du får också använda bilder (<img src=\"https://…\">) och "
        "webbtypsnitt. FORTFARANDE FÖRBJUDET (bygget underkänns annars): externa <script> (ingen "
        "främmande kod), fetch/XHR/WebSocket till externa adresser (appen kan inte skicka data ut; "
        "godkända datakällor läses via ./extern, se nedan), "
        "och embeds mot ANDRA domäner än listan ovan. Är du osäker på en domän: använd en länk.\n\n"
        + _KARTRECEPT
        + _externrecept()
    )


def _externrecept() -> str:
    """./extern (steg 5, 2026-11-20): bara i öppna lanen, och bara källorna som faktiskt är
    aktiva i katalogen — så att AI:n aldrig hittar på en källa eller en sökväg."""
    if not extern.pa():
        return ""
    kallor = extern.aktiva()
    if not kallor:
        return ""
    rader = "\n".join(
        f"  - {k.id} — {k.namn}. {k.beskrivning} Exempel: fetch('{k.exempel}'). "
        + (f"Svar: {k.svar} " if k.svar else "")
        + f"Licens: {k.licens or 'se källan'}."
        + (f" Tillåtna frågeparametrar: {', '.join(k.parametrar)}." if k.parametrar else "")
        for k in kallor)
    return (
        "\n\nEXTERNA DATA (./extern — recept): appen kan LÄSA öppna data från godkända källor via "
        "sin egen server: GET ./extern/<källa>/<sökväg> → källans JSON. Använd ALLTID den relativa "
        "sökvägen ./extern/… — källans egen adress blockeras. Bara dessa källor och sökvägar finns "
        "(allt annat ger 403). KOPIERA exemplets sökväg och byt bara värdena (t.ex. koordinaterna); "
        "använd ALDRIG en sökväg eller API-version du minns från annat håll, och läs svaret enligt "
        "formatet som står här, inte enligt äldre versioner av API:t:\n" + rader + "\n"
        "  Svar: 403 = sökvägen/parametern är inte tillåten eller innehåller personuppgifter, "
        "404 = finns inte, 429 = för många anrop (vänta en minut), 502/503 = källan svarar inte — "
        "visa då ett vänligt fel med \"Försök igen\". Skicka ALDRIG personuppgifter i adressen. "
        "Hämta vid start och när användaren ber om det, aldrig i en tät loop (svaren cachas). Visa "
        "källan i appen (t.ex. \"Källa: SMHI\"). Finns ingen passande källa: säg det i stället "
        "för att hitta på en."
    )


# Interaktiva kartor (2026-10-08, Linns skolskjutskarta): utan recept bäddade modellen in
# en OSM-iframe eller ritade en statisk bild — man kunde varken zooma ordentligt eller
# klicka ut punkter. Leaflet fungerar i öppen lane UTAN att CSP:n luckras upp: kartrutorna
# är <img> (img-src https: är öppet), biblioteket kommer från npm (script-src 'self') och
# inget hämtas med fetch. Standardmarkörens bilder pekar på en CDN i många exempel →
# förkontrollen underkänner det; därför circleMarker/divIcon.
_KARTRECEPT = adresser.fyll(
    "INTERAKTIV KARTA (zooma, panorera, klicka ut punkter — t.ex. hållplatser, platser, "
    "objekt): använd npm-paketen \"leaflet\" + \"react-leaflet\" (deklarera dem i package.json), "
    "INTE en <iframe>. Gör så här: `import 'leaflet/dist/leaflet.css'`; <MapContainer> med "
    "center [[[KARTA_MITT]]] ([[ORG_ORT]]) och zoom 12, en explicit höjd (t.ex. "
    "style={{height:'70vh'}}), och <TileLayer url=\"https://tile.openstreetmap.org/{z}/{x}/{y}.png\" "
    "attribution=\"&copy; OpenStreetMap-bidragsgivare\" maxZoom={19}/>. Klick på kartan: "
    "useMapEvents({click(e){ … e.latlng … }}). Markörer: <Marker icon={L.divIcon({className:'', "
    "html:'<div style=\"width:16px;height:16px;border-radius:50%;background:#0b6;border:2px solid #fff\"></div>', "
    "iconSize:[16,16]})} draggable> (`import L from 'leaflet'`) — ALDRIG Leaflets standardikon "
    "(bilderna hittas inte efter bygget, och via unpkg/CDN blockeras de). Spara punkterna i ./data "
    "(inte localStorage) så att de finns kvar och delas, och låt användaren namnge, flytta och "
    "ta bort dem. Kartan visar bara geografi — lägg inga personuppgifter (namn, hemadresser) "
    "på kartan.\n\n"
)


# Serverfunktioner, fas 1 (2026-11-22, app/serverfn.py). Läggs BARA in när byggaren har
# funktionen påslagen (flaggan + funktionsgruppen i policy) och appen är klassad öppen eller
# intern. Annars gäller "bygg ALDRIG en backend" ovan oförändrat.
SERVERFN_RECEPT = """SERVERFUNKTIONER (egen kod på servern — recept, UNDANTAG från "bygg ALDRIG en backend" ovan): den här appen FÅR ha små funktioner som körs på servern. Använd dem när en regel inte får gå att fuska med i webbläsaren (platser kvar vid bokning, poäng, beräknade belopp, att någon bara får boka en gång) eller när flera källor ska slås ihop i ett steg. Allt annat görs som vanligt i webbläsaren mot ./data, ./ai osv. Bygg fortfarande ALDRIG Express/Node/"node index.js".
  - FIL: server/<namn>.js (små bokstäver, siffror, - och _; platt katalog, högst 20 filer, max 100 kB). JavaScript (inte TypeScript). Exakt en default-export:
      export default async (req, plattform) => { … return { … } }
    req = { method: "GET"|"POST", query: {…}, body: <JSON från appen eller null>, user: { email } }.
  - ANROPA från appen: const r = await fetch('./fn/<namn>', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ … }) }); const svar = await r.json(); — visa `svar.detail` när r.ok är false. Använd ALLTID den relativa sökvägen ./fn/<namn>.
  - SVAR: returnera ett objekt (blir JSON med status 200), eller return plattform.svar(409, { detail: 'Fullbokat' }) för en annan statuskod. Ett kastat fel blir 500.
  - plattform (samma regler och samma behörighet som användaren har i appen, körs som den inloggade användaren):
      plattform.data.list(samling, { status: 'ny', limit: 50 })  → { records: [ { id, data, … } ] }
      plattform.data.get(samling, id) → post eller null · plattform.data.create(samling, data) → { id, data, … }
      plattform.data.update(samling, id, data) · plattform.data.remove(samling, id)
      plattform.data.summarize(samling, { grupp: 'pass' }) → { grupper: [ { grupp, antal } ], totalt }
      plattform.data.batch([ { op:'skapa', samling, data }, … ])   (allt eller inget)
      plattform.ai.text('fråga') → svarstext · plattform.ai.chat({ messages }) · plattform.ai.embed(text)
      plattform.extern('<källa>/<sökväg>', { … })  (samma källor som ./extern, om sådana finns)
      plattform.paminnelser.add({ till, amne, text, nar }) · plattform.me() → { email, name, roller }
    Ett nekat plattformsanrop kastar ett fel med .status (t.ex. 403); låt det bubbla upp eller fånga det.
  - BEGRÄNSNINGAR (bygget underkänns annars): INGA import av paket, npm:, node: eller adresser (bara andra filer i server/, t.ex. import { x } from './hjalp.js'). INGEN fetch, INGA Deno-API:er, inget filsystem, ingen internetåtkomst — allt går via plattform. Högst 10 sekunder per anrop, 50 plattformsanrop per körning. Inget sparas mellan anropen utom i ./data. console.log syns aldrig.
  - Frontend-koden får ALDRIG importera från server/. Lägg inga hemligheter eller nycklar i koden.
  Exempel (bokning med platskontroll på servern) — server/boka.js:
      export default async (req, plattform) => {
        const { pass } = req.body ?? {};
        if (!pass) return plattform.svar(400, { detail: 'Välj ett pass.' });
        const tak = 20;
        const { totalt } = await plattform.data.summarize('bokningar', { pass });
        if (totalt >= tak) return plattform.svar(409, { detail: 'Passet är fullbokat.' });
        const post = await plattform.data.create('bokningar', { pass });
        return { ok: true, id: post.id, kvar: tak - totalt - 1 };
      };

"""


def _system_prompt(open_lane: bool, serverfunktioner: bool = False, extern_backend: list[str] | None = None) -> str:
    """Säker lane → standardprompten (embed-förbud). Öppen lane → samma prompt men med
    undantagsblocket infogat (allowlistade embeds tillåts). Serverfunktioner → receptet
    infogat före avslutningen (bara när byggaren har funktionen och klassen tillåter).
    Extern backend (appen kommer från en annan plattform, t.ex. Supabase) → receptet FLYTTA IN,
    före serverfunktionerna eftersom det hänvisar till dem."""
    prompt = FORMA_BUILD_SYSTEM_PROMPT
    if open_lane:
        prompt = prompt.replace(_CLOSING_ANCHOR, _open_lane_block() + _CLOSING_ANCHOR, 1)
    if extern_backend:
        from .plattformar import flytta_in_recept
        prompt = prompt.replace(_CLOSING_ANCHOR, flytta_in_recept(extern_backend) + _CLOSING_ANCHOR, 1)
    if serverfunktioner:
        prompt = prompt.replace(_CLOSING_ANCHOR, SERVERFN_RECEPT + _CLOSING_ANCHOR, 1)
    return prompt


async def _serverfunktioner_pa(user: str | None, klass: str | None) -> bool:
    """Receptet bara för öppen/intern och bara när policy säger att byggaren har funktionen.
    Fail-closed: policy tyst = inget recept = "bygg ALDRIG en backend" som förut."""
    if (klass or "") not in ("öppen", "oppen", "intern") or not user:
        return False
    from . import policy_client   # lokal import: policy_client importerar den här modulen
    try:
        return await policy_client.har_funktion("serverfunktioner", user)
    except Exception:  # noqa: BLE001
        return False


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {settings.gateway_api_key}",
        "Content-Type": "application/json",
    }


# <boltAction type="file" filePath="...">INNEHÅLL</boltAction>
_FILE_START_RE = re.compile(r'<boltAction[^>]*type="file"[^>]*filePath="([^"]+)"[^>]*>')
# Var ett fil-block slutar: sin egen </boltAction>, men också nästa <boltAction (modellen har gått
# vidare till nästa fil) eller </boltArtifact> (modellen har avslutat artefakten). Modellprovet på testservern
# 2026-12-11: Gemma 4 stängde ofta en fil med </boltArtifact> i stället för </boltAction>. Med krav på
# </boltAction> försvann sista filen (App.jsx) och ett ostängt package.json slukade nästa fil —
# 16 av 22 byggen föll trots att all kod fanns i svaret.
_FILE_SLUT_RE = re.compile(r"</boltAction>|<boltAction\b|</boltArtifact>")

# <boltArtifact id="app" title="Kort titel"> → appnamn (A1, GENOMGANG): annars fick
# alla appar samma hårdkodade "Min nya app". Klienten faller tillbaka på prompten.
_ARTIFACT_TITLE_RE = re.compile(r'<boltArtifact[^>]*\btitle="([^"]+)"')


def parse_artifact_title(text: str) -> str:
    m = _ARTIFACT_TITLE_RE.search(text or "")
    return m.group(1).strip() if m else ""


# Markdown-reserven (modellprovet 2026-12-11): en del modeller skriver projektet som markdown-block
# (```jsx … ```) med sökvägen som kommentar på första raden (`// src/App.jsx`, `<!-- index.html -->`)
# i stället för boltAction. Fyra av Hemma-modellens 22 byggen fick då inga filer alls.
_MD_BLOCK_RE = re.compile(r"```([\w+-]*)[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.S)
_MD_SOKVAG_RE = re.compile(
    r"^\s*(?://|/\*|<!--|#)\s*((?:[\w.\-]+/)*[\w.\-]+\.(?:jsx|tsx|js|ts|mjs|cjs|css|html|json|svg))"
    r"\s*(?:\*/|-->)?\s*$")


def _filer_ur_markdown(text: str) -> list[dict]:
    """Filer ur markdown-block, bara när svaret ser ut som ett helt projekt.

    Ett block blir en fil när första raden är en sökvägskommentar (raden tas bort), när det är ett
    HTML-dokument (index.html) eller en package.json (JSON med dependencies/scripts). Block utan
    namn hoppas över: en förklarande kodsnutt i ett svar får aldrig skriva över en fil. Kräver minst
    tre filer varav en entry eller App-komponent, annars tomt – då är det inte ett projekt."""
    filer: dict[str, str] = {}
    for m in _MD_BLOCK_RE.finditer(text):
        sprak, kropp = m.group(1).lower(), m.group(2)
        forsta, _, resten = kropp.partition("\n")
        sm = _MD_SOKVAG_RE.match(forsta)
        if sm:
            sokvag = sm.group(1).lstrip("./")
            if sokvag.endswith(".html") and resten.lstrip().lower().startswith(("<!doctype", "<html")):
                kropp = resten
            elif not sokvag.endswith(".html"):
                kropp = resten
        elif kropp.lstrip().lower().startswith(("<!doctype html", "<html")):
            sokvag = "index.html"
        elif sprak == "json" and re.search(r'"(?:dependencies|devDependencies|scripts)"\s*:', kropp):
            sokvag = "package.json"
        else:
            continue
        filer[sokvag] = kropp.rstrip() + "\n"
    stammar = {"src/main.jsx", "src/main.tsx", "src/App.jsx", "src/App.tsx"}
    if len(filer) < 3 or not stammar & set(filer):
        return []
    return [{"path": p, "content": c} for p, c in filer.items()]


def parse_files(text: str) -> list[dict]:
    """Extrahera fil-block ur modellsvaret. Normaliserar bort '/home/project/' och
    ledande snedstreck (speglar bolt-workbenchen) samt en ev. ledande radbrytning.
    Utan ett enda boltAction-block prövas markdown-reserven (_filer_ur_markdown)."""
    out: list[dict] = []
    text = text or ""
    if "<boltAction" not in text:
        return _filer_ur_markdown(text)
    for m in _FILE_START_RE.finditer(text):
        slut = _FILE_SLUT_RE.search(text, m.end())
        if not slut:
            continue  # aldrig avslutat = avhugget svar; en halv fil får inte bli en fil i bygget
        path = m.group(1).strip()
        for prefix in ("/home/project/", "home/project/"):
            if path.startswith(prefix):
                path = path[len(prefix):]
        path = path.lstrip("/")
        content = text[m.end():slut.start()]
        if content.startswith("\n"):
            content = content[1:]
        if path:
            out.append({"path": path, "content": content})
    return out


async def _effective_model(description: str, requested: str,
                           requested_class: str | None = None,
                           etiketter: list | None = None,
                           project_id: str | None = None) -> tuple[str, str | None]:
    """Modell-backstop (speglar bolt api.chat.ts §3d). Fail-closed → formai-coder:
    om policy inte svarar/klassar kan vi inte garantera att data får gå till moln.
    Returnerar (effektiv_modell, klass). requested_class ('öppen') = Skapa-lane-val; klassen
    i svaret avgör om öppen-lane-prompten används. etiketter = Purview-etiketterna på
    bilagorna; policy låter dem höja klassen först när etiketterna är aktiverade."""
    effective = "formai-coder"
    klass: str | None = None
    try:
        url = settings.policy_url.rstrip("/") + "/classification/guard-model"
        async with httpx.AsyncClient(timeout=5.0) as c:
            # HELA beskrivningen klassas — inte bara början. Tidigare kapades den till 4000
            # tecken, vilket gjorde persondata längre ner i ett långt underlag OSYNLIG för
            # grinden. auto_classify är ren substrängs-matchning (ingen LLM, inget nätverk)
            # → att klassa hela texten kostar i praktiken ingenting.
            r = await c.post(url, json={"description": (description or "")[:MAX_USER_CHARS_ABSOLUTE],
                                        "requested_model": requested,
                                        "requested_class": requested_class,
                                        "etiketter": etiketter or [],
                                        # K-2: policy höjer appens sparade klass vid
                                        # faktiska uppgifter, så nästa ändring stannar lokalt.
                                        "project_id": project_id or ""})
        if r.status_code == 200:
            j = r.json()
            klass = j.get("klass")
            effective = (j.get("effective_model") or "formai-coder") if j.get("changed") else requested
    except Exception:  # noqa: BLE001 — policy nere/timeout → fail-closed lokal
        effective = "formai-coder"
    return effective, klass


def _sse(obj: dict) -> str:
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


def _rakna(meddelanden: list | None) -> int:
    return sum(len(str(m.get("content", ""))) for m in (meddelanden or []) if isinstance(m, dict))


# En fil som modellen ska kunna skriva om i sin helhet måste rymmas i svaret (~150 000
# tecken på molnmodellerna) — och i praktiken långt under det. Datafiler (.json/.csv/.geojson)
# skrivs inte om vid en ändring och räknas inte.
STOR_FIL_TECKEN = 100_000
_DATAFILER = (".json", ".csv", ".geojson", ".tsv", ".txt")


def for_stora_filer(app_id: str) -> list[tuple[str, int]]:
    """Källfiler som är för stora för att modellen ska kunna ändra dem."""
    try:
        return [(p, len(t)) for p, t in nulage.las_kallkod(app_id)
                if len(t) > STOR_FIL_TECKEN and not p.lower().endswith(_DATAFILER)]
    except Exception:  # noqa: BLE001 — en notis får aldrig fälla bygget
        return []


# Skärmdumpar som AI:n får se (2026-10-21: "hade varit bra att kunna klistra in
# skärmdumpar"). Beslut: BARA i öppna läget, med en påminnelse vid varje bild om
# att den inte får visa personuppgifter. En bild kan inte maskas som text, så skyddet är var
# den får gå: hamnar frågan på den lokala modellen (intern information/personuppgifter) tas
# bilden bort och användaren får veta det. Bilden följer bara med DEN här frågan — den
# sparas aldrig i chatthistoriken.
MAX_SKARMDUMPAR = 3
MAX_SKARMDUMP_TECKEN = 2_800_000          # ≈ 2 MB bild som base64
_SKARMDUMP_RE = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$")


def rensa_skarmdumpar(lista) -> list[str]:
    """Bara giltiga bild-data-URL:er, högst MAX_SKARMDUMPAR, inga jättefiler."""
    if not isinstance(lista, list):
        return []
    ut = [b for b in lista if isinstance(b, str) and len(b) <= MAX_SKARMDUMP_TECKEN
          and _SKARMDUMP_RE.match(b)]
    return ut[:MAX_SKARMDUMPAR]


def bifoga_skarmdumpar(msgs: list, bilder: list[str]) -> bool:
    """Gör den SISTA användarturen multimodal (text + bilder). Muterar inte originalet."""
    for i in range(len(msgs) - 1, -1, -1):
        m = msgs[i]
        if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str):
            msgs[i] = {**m, "content": [{"type": "text", "text": m["content"]}]
                       + [{"type": "image_url", "image_url": {"url": b}} for b in bilder]}
            return True
    return False


def besk_historik(messages: list | None, prompt: str, tak: int) -> tuple[list, int]:
    """Klipp bort de ÄLDSTA turerna tills samtalet ryms. Returnerar (historik, bortklippta).

    ⚠️ RAPPORTERAT I DRIFT 2026-09-25. En användare bad om en liten ändring i en app hon
    byggt och fick: *"Ditt underlag är för långt (382 086 tecken — taket är 120 000) …
    korta ner texten, eller bifoga underlaget som fil."* Hon hade skrivit två meningar och
    bifogat ingenting. De 382 086 tecknen var APPENS EGEN KOD, upprepad i varje tidigare
    svar i samtalet — budgeten räknade hela historiken som "ditt underlag" och gav sedan
    råd hon omöjligt kunde följa. Ju mer man byggt vidare på sin app, desto säkrare blev
    det att man låstes ute från den.

    Rätt beteende: den som skriver en ny mening ska inte straffas för att samtalet är
    långt. Historiken är VÅR bokföring, inte användarens text — alltså klipper vi den.

    Det SENASTE assistent-svaret sparas alltid om det får plats: det bär appens nuvarande
    filer, och utan det skriver modellen om appen från en gammal version.
    """
    rader = [m for m in (messages or []) if isinstance(m, dict)]
    if not rader:
        return [], 0
    kvar = tak - len(prompt or "")
    if kvar <= 0:
        return [], len(rader)
    if _rakna(rader) <= kvar:
        return rader, 0

    # Bakifrån: nyast först, tills budgeten är slut.
    behallna: list = []
    anvant = 0
    for m in reversed(rader):
        langd = len(str(m.get("content", "")))
        if anvant + langd > kvar:
            break
        behallna.append(m)
        anvant += langd
    behallna.reverse()
    return behallna, len(rader) - len(behallna)


def rensa_etiketter(etiketter) -> list[dict]:
    """Purview-etiketter från webbläsaren → bara kända fält, högst 20 poster. Policy gör
    den riktiga valideringen (GUID-format, längder); det här håller skräp borta från
    loggen och från anropen dit."""
    ut: list[dict] = []
    for e in (etiketter if isinstance(etiketter, list) else [])[:20]:
        if isinstance(e, dict) and e.get("id"):
            ut.append({k: str(e.get(k) or "")[:200] for k in ("fil", "id", "namn", "siteId")})
    return ut


async def generate_sse(prompt: str, model: str, messages: list | None = None,
                       app_id: str | None = None, user: str | None = None,
                       open_lane: bool = False, etiketter: list | None = None,
                       skarmdumpar: list | None = None, filer: list[str] | None = None):
    """Async generator som strömmar bygg-genereringen som SSE-events.
    app_id/user används bara för observability-loggning (B8). open_lane = användarens
    Skapa-lane-val; öppen-lane-prompten används BARA om klassningen bekräftar 'öppen'.
    etiketter = Purview-etiketterna på den här turens bilagor (PLAN_Purview_etiketter.md)."""
    etiketter = rensa_etiketter(etiketter)
    effective = (model or settings.ai_chat_model).strip()
    # Sätts FÖRE try:t — `finally` nedan läser dem, och ett fel i promptbudgeten (innan
    # kön ens är aktuell) hade annars gett NameError i stället för det riktiga felet.
    _lokal_plats = False
    _gen_start = time.time()
    try:
        # Promptbudget (hård backstop). För långt användarinnehåll spränger kontexten →
        # modellen hinner aldrig skriva filer. Bättre att säga det RAKT UT än att låta
        # bygget tyst ge noll filer. Budgeten är modellberoende och kollas därför i TVÅ steg:
        #   1) här, mot det ABSOLUTA taket — vi vet ännu inte vilken modell det blir.
        #   2) efter klassningen, mot den EFFEKTIVA modellens tak (se nedan).
        # Ordningen är säkerhetskritisk: den generösa molnbudgeten får aldrig tillämpas innan
        # klassningen sagt att innehållet faktiskt får gå till moln.
        # VAD SOM RÄKNAS SOM "DITT UNDERLAG" (ändrat 2026-09-25, se besk_historik).
        # Bara det användaren faktiskt skrivit eller bifogat NU — inte samtalshistoriken.
        # Historiken är vår bokföring och beskärs i stället för att fällas som ett fel.
        egna_rader = [m for m in (messages or [])
                      if isinstance(m, dict) and m.get("role") == "user"]
        user_chars = len(prompt or "")
        if not prompt and egna_rader:
            # Iteration: den nya frågan är den SISTA användarturen; tidigare är historik.
            user_chars = len(str(egna_rader[-1].get("content", "")))
        historik_chars = _rakna(messages) - (user_chars if not prompt else 0)
        def _too_long(limit: int, model_name: str) -> str:
            eid = obslog.log_event("generate", level="warn", app_id=app_id, user=user, model=model_name,
                                   stage="prompt-too-long",
                                   message=f"användarinnehåll {user_chars} tecken > tak {limit}")
            # Svenskt tusentalsformat (tunt mellanslag) — bara på siffrorna, inte på texten.
            fmt = lambda n: f"{n:,}".replace(",", " ")  # noqa: E731
            return _sse({"type": "error", "error_id": eid, "message": (
                f"Ditt underlag är för långt ({fmt(user_chars)} tecken — taket är "
                f"{fmt(limit)}). AI:n får då inte plats att skriva själva appen. "
                "Korta ner texten, eller bifoga underlaget som fil — då kapas det "
                "automatiskt till det som ryms."
            )})

        if user_chars > MAX_USER_CHARS_ABSOLUTE:
            yield _too_long(MAX_USER_CHARS_ABSOLUTE, effective)
            return

        requested = (model or settings.ai_chat_model).strip()
        # VAD SOM KLASSAS VID EN ITERATION (ändrat 2026-09-25).
        #
        # Förr: prompten PLUS hela historiken. Det lät försiktigt men gav fel svar, och
        # det bevisades i drift: en app som är en PRESENTATION om dataskydd innehåller
        # orden "personuppgifter", "HVB" och "personalförteckning" i sin egen text. Vid
        # varje ändring följde den texten med i historiken, klassningen läste appens
        # innehåll som personuppgifter och nedgraderade till den lokala modellen — vars
        # fönster appen inte rymdes i. Resultatet blev att modellen inte såg appen och
        # skrev om den. Att prata OM personuppgifter är inte att hantera dem.
        #
        # Nu: den NYA frågan klassas (där hittar vi personuppgifter någon klistrar in
        # just nu), och APPENS EGEN klass vägs in nedan. Strängast vinner.
        descr = prompt or ""
        if not descr and messages:
            descr = next((str(m.get("content", "")) for m in reversed(messages)
                          if isinstance(m, dict) and m.get("role") == "user"), "")
        # RÖDA LINJER före allt annat: en förbjuden användning ska inte nå någon modell.
        from . import policy_client
        rod_linje = await policy_client.rod_linje(descr, app_id)
        if rod_linje:
            eid = obslog.log_event("generate", level="warn", app_id=app_id, user=user, model=requested,
                                   stage="rod-linje", message="stoppad av röd linje")
            yield _sse({"type": "error", "error_id": eid, "message": rod_linje})
            return
        requested_class = "öppen" if open_lane else None
        app_klass = (_dataklass(app_id) or "") if app_id else ""
        # ITERATION PÅ EN REDAN KLASSAD APP: appens egen klass väger tyngre än ämnesord
        # i ändringen. Policy äger regeln (/classification/iteration) — ämnesord flyttar
        # ingenting, men personnummer, e-postadresser och känsliga uppgifter gör det.
        # Svarar policy inte alls faller vi tillbaka på den vanliga klassningen: ett tyst
        # policy-fel får aldrig bli en tyst uppgradering till moln.
        besked = None
        if app_klass and messages:
            # Lokal import med flit: policy_client läser promptbudgeten HÄRIFRÅN, så en
            # import på modulnivå blir cirkulär (upptäckt direkt av testsviten).
            from . import policy_client
            # TESTDATA-APP (2026-11-06): ändringen bedöms på faktiska uppgifter, inte på ord,
            # även när appen öppnas igen senare. Policy känner igen meningen.
            iter_text = descr
            if _ar_testdata_app(app_id) and "påhittade testdata" not in (descr or "").lower():
                iter_text = f"{descr}\n\nBygg med påhittade testdata – inga riktiga personuppgifter."
            besked = await policy_client.iterationsmodell(app_klass, iter_text, requested, etiketter,
                                                          project_id=app_id)
        if besked:
            effective, klass = besked
        else:
            effective, klass = await _effective_model(descr, requested, requested_class, etiketter,
                                                      project_id=app_id)
        # PURVIEW-ETIKETTER. Fas 1 (beredskap): de loggas och skrivs i project.md, men
        # påverkar klassen först när dataskydd slagit på dem i klassning.yaml — då har
        # policy redan räknat in dem i svaret ovan. Registreringen är best-effort och får
        # aldrig hålla upp bygget.
        if etiketter and app_id:
            obslog.log_event("generate", level="info", app_id=app_id, user=user, model=effective,
                             stage="etikett-observerad",
                             message="; ".join(f"{e['namn'] or e['id']} ({e['fil']})"
                                               for e in etiketter)[:500])
            from . import policy_client
            asyncio.create_task(policy_client.registrera_etiketter(app_id, etiketter))
        # APPENS EGEN KLASS ÄR ETT GOLV, inte en gissning: den sattes av klassningen när
        # appen byggdes och står i project.md. Är appen personuppgift eller känslig får
        # en iteration aldrig gå till moln, hur oskyldig den nya frågan än ser ut.
        if app_klass in ("personuppgift", "känslig") and effective != LOKAL_MODELL:
            obslog.log_event("generate", level="info", app_id=app_id, user=user,
                             model=LOKAL_MODELL, stage="appklass-golv",
                             message=f"appen är klassad {app_klass} → {effective} nedgraderad")
            effective, klass = LOKAL_MODELL, app_klass
        # Öppen-lane-prompt BARA om användaren bad om det OCH klassningen säger 'öppen'
        # (person-/känslig-signaler bouncar tillbaka → säker prompt med embed-förbud).
        resolved_open = bool(open_lane) and (klass == "öppen")

        # Steg 2 av promptbudgeten: nu VET vi vilken modell som faktiskt körs. Molnmodellernas
        # större fönster får bara tillämpas här — efter att klassningen släppt igenom innehållet.
        # Nedgraderas bygget till formai-coder (person-/känsligt) gäller det lokala 60k-taket.
        model_limit = max_user_chars(effective)
        if user_chars > model_limit:
            # Nu är det användarens EGEN text som spränger taket — och då är rådet
            # "korta ner eller bifoga som fil" faktiskt möjligt att följa.
            yield _too_long(model_limit, effective)
            return

        serverfn_pa = await _serverfunktioner_pa(user, klass)
        # Appar från andra plattformar (2026-11-23): använder källkoden en extern backend
        # (Supabase, Firebase, Base44, Gemini …) får modellen receptet för att flytta in den.
        extern_backend: list[str] = []
        if app_id:
            try:
                from .plattformar import extern_backend_i_filer
                extern_backend = extern_backend_i_filer(nulage.las_kallkod(app_id))
            except Exception:  # noqa: BLE001 — receptet är en hjälp, aldrig ett hinder
                extern_backend = []
        systemtext = _system_prompt(resolved_open, serverfn_pa, extern_backend)
        # Hjälpen för den lokala modellen (lokal_lyft.py) gäller bara NYA appar: en ändring eller lagning
        # av en befintlig app ska skriva om filer troget, utan nya regler eller annan sampling.
        _ny_lokal_app = effective == LOKAL_MODELL and not filer and not any(
            isinstance(m, dict) and m.get("role") == "assistant" for m in (messages or []))
        if _ny_lokal_app and settings.lokal_tillagg:
            systemtext += lokal_lyft.TILLAGG_SYSTEM
        if _ny_lokal_app and settings.lokal_recept:
            systemtext += lokal_lyft.recepttext(prompt)
        elif effective == LOKAL_MODELL and settings.lokal_recept:
            # Ändring av en befintlig app: bara det korta ändringsreceptet (recept/_andring.md), inte
            # apptypens recept – det skulle locka modellen att bygga om appen efter receptet.
            systemtext += lokal_lyft.andringsrecept()
        msgs: list[dict] = [{"role": "system", "content": systemtext}]
        notis = ""
        if filer and app_id and messages:
            # FLYTTA IN I STEG (2026-11-24): modellen får BARA stegets filer ur appen, inte hela
            # appen och inte historiken. En stor app (Migdalor: 94 filer, ~640 000 tecken) ryms
            # aldrig i den lokala modellen, men ett steg på några filer gör det — och svaret
            # behöver bara rymma de filerna. Klassningen ovan är oförändrad.
            senaste_fraga = next(
                (str(m.get("content", "")) for m in reversed(messages)
                 if isinstance(m, dict) and m.get("role") == "user"), "")
            kod, antal, utelamnade = nulage.artefakt(
                app_id, app_id, model_limit - len(senaste_fraga) - 2000, bara=set(filer))
            if kod:
                msgs.append({"role": "user", "content": "Visa filerna i appen som hör till nästa steg."})
                msgs.append({"role": "assistant", "content": kod})
            msgs.append({"role": "user", "content": senaste_fraga})
            notis = f"AI:n fick appens {antal} filer för det här steget, inte hela appen."
            if utelamnade:
                notis += " Dessa filer fick inte plats och ändras inte den här gången: " + ", ".join(utelamnade) + "."
            obslog.log_event("generate", level="info", app_id=app_id, user=user, model=effective,
                             stage="flytta-in-steg",
                             message=f"{antal} filer i steget, {len(utelamnade)} utelämnade")
        elif messages:
            historik, bortklippta = besk_historik(messages, prompt, model_limit)
            # ⚠️ TYSTA OMBYGGNADEN. Appens nuvarande filer ligger i den SENASTE
            # assistent-turen. Ryms inte ens den hade modellen fått frågan "lägg till
            # ett kort" utan att se en enda rad av appen — och byggt en HELT NY app
            # ovanpå den gamla. Det är värre än ett fel: användaren ser ett bygge som
            # lyckas och en app som plötsligt saknar allt hon gjort.
            hade_kod = any(m.get("role") == "assistant" for m in messages
                           if isinstance(m, dict))
            if hade_kod and not any(m.get("role") == "assistant" for m in historik):
                # NULÄGET I STÄLLET FÖR HISTORIEN. Webbläsaren skickar hela samtalet, och
                # varje tidigare svar bär HELA appen — efter ett par timmars arbete är
                # historiken hundratusentals tecken medan appen är några tiotusen.
                # (Uppmätt: 382 086 tecken historik, 18 578 tecken app.) Servern har
                # källkoden på disk efter varje bygge; en kopia av sanningen slår tjugo
                # kopior av vägen dit.
                senaste_fraga = next(
                    (str(m.get("content", "")) for m in reversed(messages)
                     if isinstance(m, dict) and m.get("role") == "user"), "")
                kod, antal, utelamnade = nulage.artefakt(
                    app_id or "", app_id or "app", model_limit - len(senaste_fraga) - 2000)
                if kod:
                    # Samtalet ersätts av nuläget: [system] + appens filer + den nya frågan.
                    msgs.append({"role": "assistant", "content": kod})
                    msgs.append({"role": "user", "content": senaste_fraga})
                    historik = []          # historien är ersatt, inte beskuren
                    bortklippta = 0
                    notis = ("Samtalet hade blivit för långt, så AI:n fick appens "
                             f"nuvarande {antal} filer i stället för hela chatthistoriken. "
                             "Ändringen görs på koden som faktiskt ligger i appen just nu.")
                    if utelamnade:
                        notis += (" Dessa filer fick inte plats och kan inte ändras den här "
                                  "gången: " + ", ".join(utelamnade) + ".")
                    obslog.log_event("generate", level="info", app_id=app_id, user=user,
                                     model=effective, stage="nulage-i-stallet-for-historik",
                                     message=f"{antal} filer skickade, {len(utelamnade)} utelämnade "
                                             f"(historik var {historik_chars} tecken)")
                else:
                    eid = obslog.log_event(
                        "generate", level="warn", app_id=app_id, user=user, model=effective,
                        stage="appen-ryms-inte",
                        message=f"appens kod ryms inte i {effective} (tak {model_limit}) "
                                "— iteration avbruten")
                    fmt = lambda n: f"{n:,}".replace(",", " ")  # noqa: E731
                    yield _sse({"type": "error", "error_id": eid, "message": (
                        "Appen har vuxit större än vad AI:n på organisationens server rymmer "
                        f"({fmt(model_limit)} tecken), så den kan inte se din kod när den "
                        "ska ändra i den. Bygget avbröts med flit — annars hade du fått en "
                        "HELT NY app i stället för en ändring. "
                        "Vad du kan göra: ändra direkt i Kod-fliken, be om en ändring i en "
                        "enskild fil i taget, eller dela upp appen i mindre delar. "
                        "Hör av dig till oss om du fastnar."
                    )})
                    return
            msgs += historik
            if bortklippta:
                # Säg det RAKT UT. En modell som tyst tappat början av samtalet kan
                # svara märkligt, och då ska användaren veta varför.
                # Detta är en HANTERAD sak, inte ett fel: bygget körs som vanligt.
                # Texten var tidigare skriven som en varning och lästes som att något
                # gått sönder (rapporterat 2026-09-25 — bygget hade i själva verket
                # lyckats). Säg vad vi gjorde, och vad man gör om det ändå skaver.
                notis = (f"Chatten hade blivit lång, så de {bortklippta} äldsta inläggen "
                         "utelämnades den här gången. Appens nuvarande kod och de senaste "
                         "turerna följde med — bygget påverkas inte. Skulle svaret ändå "
                         "sakna något: öppna appen på nytt från Mina appar, så startar "
                         "samtalet om från den färdiga koden.")
                obslog.log_event("generate", level="info", app_id=app_id, user=user,
                                 model=effective, stage="historik-beskuren",
                                 message=f"{bortklippta} äldsta inlägg bortklippta "
                                         f"(historik {historik_chars} tecken > tak {model_limit})")
        else:
            msgs.append({"role": "user", "content": prompt})

        # Kö framför den lokala modellen. Molnmodellerna hoppar över det här helt —
        # de har inget GPU-tak hos oss, och en påhittad kö där hade bara varit en lögn.
        _lokal_plats = False
        if effective == LOKAL_MODELL:
            _biljett = f"{app_id or '?'}:{time.time()}"
            async for _kohandelse in _vanta_pa_lokal_modell(_biljett):
                yield _kohandelse
            _lokal_plats = True
        _gen_start = time.time()

        # Filer som AI:n inte kan ändra (2026-10-21): en importerad app var EN index.html
        # på 678 000 tecken. Modellen såg aldrig koden och bad användaren "klistra in
        # src/App.jsx" — en fil som inte fanns. Säg det rakt ut i stället.
        if app_id and messages:
            stora = for_stora_filer(app_id)
            if stora:
                notis = ((notis + " ") if notis else "") + (
                    "Appen har filer som är för stora för att AI:n ska kunna ändra dem: "
                    + ", ".join(f"{p} ({n:,} tecken)".replace(",", " ") for p, n in stora)
                    + ". Hör av dig till FormA(I)-teamet så delar vi upp dem — då går det att ändra igen.")

        bilder = rensa_skarmdumpar(skarmdumpar)
        if bilder:
            if resolved_open and effective != LOKAL_MODELL and bifoga_skarmdumpar(msgs, bilder):
                obslog.log_event("generate", level="info", app_id=app_id, user=user, model=effective,
                                 stage="skarmdump", message=f"{len(bilder)} skärmdump(ar) skickade "
                                 f"({sum(len(b) for b in bilder) // 1024} kB)")
            else:
                varfor = ("frågan hanteras av organisationens egen AI-modell (appen har intern information eller "
                          "personuppgifter), och den kan inte se bilder"
                          if effective == LOKAL_MODELL else
                          "skärmdumpar går bara att visa för AI:n i appar i öppna läget")
                notis = ((notis + " ") if notis else "") + (
                    f"AI:n kunde inte titta på skärmdumpen: {varfor}. Beskriv i ord vad du vill ändra.")

        # `klass` följer med ut till klienten. Sedan lane-väljaren togs bort ur gränssnittet
        # (2026-09-11) är det HÄR beslutet fattas, och användaren har inget eget val att
        # minnas — då måste vi kunna berätta efteråt vad som hände och varför. Utan klassen
        # kan UI:t bara gissa utifrån modellnamnet, och skulle inte kunna skilja "öppen"
        # från "nedgraderad till lokal på grund av personuppgifter".
        yield _sse({"type": "start", "model": effective, "klass": klass,
                    **({"notis": notis} if notis else {})})

        url = settings.gateway_base_url.rstrip("/") + "/chat/completions"

        # Byggplan före koden (lokal_lyft.py). Bara nya appar på den lokala modellen: planen görs av
        # samma lokala modell, så inget lämnar servern. Misslyckas planen byggs appen som förut.
        # Planen körs EFTER 'start' (klassen och modellen är redan bestämda ovan, och planen ändrar
        # bara den sista användarturen i msgs), så att webbläsaren vet att bygget är i gång och kan
        # visa stegtexten i stället för köbeskedet. Den lokala modellen tar inga skärmdumpar, så
        # bilagorna ovan påverkas inte av att planen nu kommer efter dem.
        ny_app = not filer and not any(isinstance(m, dict) and m.get("role") == "assistant"
                                       for m in (messages or []))
        lokal_hjalp = effective == LOKAL_MODELL and ny_app
        har_plan = False
        if lokal_hjalp and settings.lokal_planering:
            # 'steg' är rent informativt: en äldre klient som inte känner typen ignorerar den.
            yield _sse({"type": "steg", "steg": "planerar", "text": lokal_lyft.STEG_TEXT["planerar"]})
            try:
                plan = ""
                async for _h in lokal_lyft.med_keepalive(lokal_lyft.anropa(
                        url, _headers(),
                        lokal_lyft.plan_payload(effective, msgs, settings.lokal_planering, pseudonym(user)),
                        timeout=300)):
                    if isinstance(_h, tuple):
                        plan = (_h[1][0] or "").strip()
                    else:
                        yield _h
                if len(plan) > 80 and msgs and msgs[-1].get("role") == "user":
                    msgs[-1] = {**msgs[-1], "content": str(msgs[-1]["content"]) + lokal_lyft.PLAN_INLEDNING + plan}
                    har_plan = True
                obslog.log_event("generate", level="info", app_id=app_id, user=user, model=effective,
                                 stage="lokal-plan", message=f"{len(plan)} tecken plan på "
                                 f"{time.time() - _gen_start:.0f} s")
            except Exception as e:  # noqa: BLE001 — planen är en hjälp, aldrig ett hinder
                obslog.log_event("generate", level="warn", app_id=app_id, user=user, model=effective,
                                 stage="lokal-plan-fel", message=f"{type(e).__name__}: {e}")
        payload = {
            "model": effective,
            "messages": msgs,
            "temperature": 0.2,
            "max_tokens": build_max_tokens(effective),
            "stream": True,
            # Kostnadsuppföljning: LiteLLM loggar detta som `end_user` per request → spend
            # per person och dygn. PSEUDONYM, aldrig e-posten (llm_user.py). Byggen är den
            # dyraste vägen (frontier + långa prompter) och den vi mest behöver kunna spåra.
            "user": pseudonym(user),
        }
        lokal_sampling = lokal_lyft.sampling(settings.lokal_bygg_sampling) if lokal_hjalp else {}
        payload.update(lokal_sampling)
        # Tänkande i själva bygget (lokal_lyft.py). Bara nya appar på den lokala modellen; tänkandet
        # räknas mot svarstaket, så taket höjs lika mycket som tänkandet får ta.
        if lokal_hjalp and settings.lokal_bygg_resonemang in ("low", "medium", "high"):
            payload["reasoning_effort"] = settings.lokal_bygg_resonemang
            payload["max_tokens"] = build_max_tokens(effective) + lokal_lyft.RESONEMANG_EXTRA_TOKENS
        # Spår C (C2): maska PII FÖRE moln-anrop. Endast molnmodeller — lokal formai-coder
        # körs on-prem och ska aldrig maskas (skulle hindra legitim lokal känslig data).
        # Regeln är centraliserad i pii.py (fail-safe: nya molnmodeller maskas per default).
        #
        # Maskningen sker HÄR och inte via gateway-guardrailen: en aktiv guardrail i
        # LiteLLM buffrar hela svaret, så användaren ser en tyst skärm tills bygget är
        # klart. Mätningen och de uteslutna alternativen står i pii.py.
        #
        # FAIL-CLOSED: kan vi inte maska lokalt skickar vi guardrailen som förut. Då
        # buffras strömmen igen — långsamt, men aldrig omaskat mot molnet.
        gr = guardrails_for(effective)
        if gr:
            maskade = await maskera_meddelanden(
                msgs, settings.presidio_analyzer_url, settings.presidio_anonymizer_url)
            if maskade is not None:
                payload["messages"] = maskade
            else:
                # log_event tar 'app_id' och 'message' — inte 'project_id'/'msg'.
                # Fel namn hamnar tyst i **extra och syns aldrig i loggen.
                obslog.log_event("pii.lokal_maskning_misslyckades", level="warning",
                                 app_id=app_id,
                                 message="Kunde inte maska lokalt; faller tillbaka på "
                                         "gateway-guardrail (strömmen buffras).")
                payload["guardrails"] = gr

        full: list[str] = []
        slut_orsak: str | None = None      # sista finish_reason ur strömmen (se no-files nedan)
        # Robust strömning (häng-skydd). En bakgrunds-"pump" läser gateway-strömmen och
        # lägger råa data-rader på en kö; konsument-loopen plockar med timeout och sänder
        # en SSE-heartbeat (": keepalive") om inget kommit på HEARTBEAT_SECS — så att nginx/
        # Cloudflare inte dödar en långsam men LEVANDE ström, och frontend aldrig fastnar i
        # "Genererar". httpx read-timeout = MAX_STALL_SECS → en HELT tyst/död gateway ger ett
        # error-event i stället för att hänga för evigt. Pumpen avbryts aldrig mitt i en
        # httpx-läsning (det skulle korrumpera strömmen).
        HEARTBEAT_SECS = 15.0
        # FORMAI_MAX_STALL_SECS: en installation utan GPU (provläget) behöver längre tid före första
        # token – modellen läser in byggprompten på CPU i flera minuter. Standard 150 s.
        MAX_STALL_SECS = _stall_sekunder(os.getenv("FORMAI_MAX_STALL_SECS"))
        queue: asyncio.Queue = asyncio.Queue()
        SENTINEL = object()

        async def _pump() -> None:
            try:
                timeout = httpx.Timeout(connect=15.0, read=MAX_STALL_SECS, write=30.0, pool=10.0)
                async with httpx.AsyncClient(timeout=timeout) as c:
                    async with c.stream("POST", url, json=payload, headers=_headers()) as r:
                        if r.status_code != 200:
                            body = (await r.aread()).decode("utf-8", "replace")
                            await queue.put(("status", r.status_code, body))
                            return
                        async for line in r.aiter_lines():
                            if line and line.startswith("data:"):
                                await queue.put(("data", line[5:].strip()))
            except Exception as e:  # noqa: BLE001 — vidarebefordra till konsumenten
                await queue.put(("exc", e))
            finally:
                await queue.put((SENTINEL,))

        pump = asyncio.create_task(_pump())
        # Tid sedan vi senast skickade NÅGOT till klienten. Det är den klockan som
        # betyder något — klientens vakt bryter på 45 s utan bytes, oavsett hur mycket
        # gatewayen skickar oss under tiden.
        senast_skickat = time.monotonic()
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECS)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"  # SSE-kommentar: klienten ignorerar, anslutningen hålls vid liv
                    senast_skickat = time.monotonic()
                    continue
                tag = item[0]
                if tag is SENTINEL:
                    break
                if tag == "status":
                    eid = obslog.log_event("generate", app_id=app_id, user=user, model=effective,
                                           stage="gateway", message=f"gateway {item[1]}: {item[2][:300]}")
                    yield _sse({"type": "error", "error_id": eid,
                                "message": f"Modelltjänsten svarade {item[1]}. (fel-id: {eid})"})
                    return
                if tag == "exc":
                    e = item[1]
                    stalled = isinstance(e, (httpx.ReadTimeout, httpx.ConnectTimeout,
                                             httpx.PoolTimeout, httpx.WriteTimeout))
                    eid = obslog.log_event("generate", app_id=app_id, user=user, model=effective,
                                           stage="stall" if stalled else "stream",
                                           message=f"{type(e).__name__}: {e}")
                    msg = (f"Modelltjänsten svarade inte i tid — försök igen. (fel-id: {eid})" if stalled
                           else f"Något gick fel under genereringen. (fel-id: {eid})")
                    yield _sse({"type": "error", "error_id": eid, "message": msg})
                    return
                data = item[1]
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except Exception:  # noqa: BLE001
                    continue
                choices = obj.get("choices") or [{}]
                if choices[0].get("finish_reason"):
                    slut_orsak = choices[0]["finish_reason"]
                delta = (choices[0].get("delta") or {}).get("content")
                if delta:
                    full.append(delta)
                    yield _sse({"type": "token", "text": delta})
                    senast_skickat = time.monotonic()
                elif time.monotonic() - senast_skickat >= HEARTBEAT_SECS:
                    # ⚠️ HÄR SATT BUGGEN. Heartbeaten ovan mäter tystnad från GATEWAYEN,
                    # inte tystnad mot KLIENTEN. Modellen skickar chunkar utan innehåll
                    # medan den läser prompten (roll-delta m.m.) — de nollställer
                    # wait_for-timern men skickar ingenting vidare. Resultatet: servern
                    # jobbar, klienten ser noll bytes, och webbläsarens vakt bröt efter
                    # 45 s trots att bygget blev klart på 53 s. Uppmätt 2026-09-10:
                    # 18 s tystnad → 0 keepalives.
                    yield ": keepalive\n\n"
                    senast_skickat = time.monotonic()
        finally:
            pump.cancel()
            try:
                await pump
            except BaseException:  # noqa: BLE001 — städning efter cancel; fel fångas redan i pumpen
                pass

        text = "".join(full)
        files = parse_files(text)
        # Granskning före leverans (lokal_lyft.py): modellen läser sin egen app mot beställningen och
        # skriver om de filer som behöver det. Filerna skickas till webbläsaren först efter granskningen.
        # Ett mycket långt svar granskas inte: prompt + svar + ett nytt svar ryms då inte i kontexten.
        # Språkkollen (sprakkoll.py, lokal ordlista) och kodkollen (kodkoll.py, kända felmönster) körs på
        # servern: inget lämnar den. Fynden går in i granskningen, eller – när granskningen är av – i en
        # egen kort rättningsrunda. Inga fynd: ingen extra runda.
        fynd, antal_fynd = [], 0
        for _pa, _namn, _fn in ((settings.lokal_sprakkoll, "sprakkoll", "granska_detaljer"),
                                (settings.lokal_kodkoll, "kodkoll", "granska")):
            if not (_pa and files and lokal_hjalp):
                continue
            try:
                import importlib
                _mod = importlib.import_module(f".{_namn}", __package__)
                _f = None
                # med_keepalive: webbläsaren bryter efter 45 s utan data (api.ts READ_TIMEOUT_MS)
                async for _h in lokal_lyft.med_keepalive(asyncio.to_thread(getattr(_mod, _fn), files)):
                    if isinstance(_h, tuple):
                        _f = _h[1]
                    else:
                        yield _h
                if _f:
                    fynd.append(_mod.som_granskningstext(_f))
                    antal_fynd += len(_f)
            except Exception as e:  # noqa: BLE001 — kollen är en hjälp, aldrig ett hinder
                obslog.log_event("generate", level="warn", app_id=app_id, user=user, model=effective,
                                 stage=f"{_namn}-fel", message=f"{type(e).__name__}: {e}")
        fynd_text = "\n\n".join(x for x in fynd if x)
        bara_fynd = bool(fynd_text) and not settings.lokal_granskning
        if (files and lokal_hjalp and (settings.lokal_granskning or bara_fynd) and slut_orsak != "length"
                and len(text) <= lokal_lyft.MAX_GRANSKAT_SVAR):
            yield _sse({"type": "steg", "steg": "granskar", "text": lokal_lyft.STEG_TEXT["granskar"]})
            try:
                t_g = time.time()
                svar_g, orsak_g = "", None
                async for _h in lokal_lyft.med_keepalive(lokal_lyft.anropa(
                        url, _headers(), lokal_lyft.granskning_payload(
                            effective, msgs, text, har_plan, build_max_tokens(effective),
                            lokal_sampling, pseudonym(user), fynd_text, bara_fynd), timeout=900)):
                    if isinstance(_h, tuple):
                        svar_g, orsak_g = _h[1]
                    else:
                        yield _h
                nya = parse_files(svar_g) if orsak_g != "length" else []
                if nya:
                    files = lokal_lyft.sla_ihop(files, nya)
                    # Webbläsaren sparar token-texten som assistentens svar, och den texten är historiken
                    # vid nästa ändring. Utan granskningens text där skulle nästa ändring utgå från den
                    # ogranskade koden. Senare fil-block vinner, så de rättade filerna gäller.
                    yield _sse({"type": "token", "text": "\n\n" + svar_g})
                obslog.log_event("generate", level="info", app_id=app_id, user=user, model=effective,
                                 stage="lokal-granskning",
                                 message=f"{'bara fynd: ' if bara_fynd else ''}{antal_fynd} fynd, "
                                         f"{len(nya)} filer omskrivna på {time.time() - t_g:.0f} s "
                                         f"({(svar_g or '').strip()[:120]!r})")
            except Exception as e:  # noqa: BLE001 — granskningen är en hjälp, aldrig ett hinder
                obslog.log_event("generate", level="warn", app_id=app_id, user=user, model=effective,
                                 stage="lokal-granskning-fel", message=f"{type(e).__name__}: {e}")
        for f in files:
            yield _sse({"type": "file", "path": f["path"], "content": f["content"]})
        if not files:
            # Modellen strömmade men producerade INGA fil-block — en tyst generingsmiss
            # (gen-fail). Logga så att den syns i drift även om bygget aldrig startar.
            #
            # `finish_reason` avgör VILKEN miss det var, och de kräver olika åtgärd:
            # 'length' = svaret höggs av vid taket (formai-cloud är gpt-5.5 och tänker
            # inom samma budget som den svarar i — tanken kan äta upp utrymmet, se
            # ai_client.REASONING_MODELS). Allt annat = modellen skrev prosa i stället
            # för fil-block. Utan den skillnaden ser båda likadana ut i loggen.
            obslog.log_event("generate", level="warn", app_id=app_id, user=user, model=effective,
                             stage="no-files",
                             message=("modellen producerade inga fil-block "
                                      f"(finish_reason={slut_orsak or 'okänt'}, "
                                      f"{len(text)} tecken svar)"))
        # `avkortad` = svaret höggs av vid taket. UI:t måste få veta det även när appen
        # redan har filer sedan tidigare — annars ser en misslyckad ändring ut som "klart".
        yield _sse({"type": "done", "model": effective, "klass": klass,
                    "file_count": len(files), "title": parse_artifact_title(text),
                    "avkortad": slut_orsak == "length"})
    except Exception as e:  # noqa: BLE001
        eid = obslog.log_event("generate", app_id=app_id, user=user, model=effective,
                               stage="exception", message=f"{type(e).__name__}: {e}")
        yield _sse({"type": "error", "error_id": eid,
                    "message": f"Något gick fel under genereringen. (fel-id: {eid})"})
    finally:
        # Släpp köplatsen på VARJE utgång — även när klienten lägger på mitt i strömmen
        # (GeneratorExit, som inte är ett Exception och alltså inte fångas ovan). Utan
        # det hade en avbruten generering hållit den enda lokala platsen för alltid, och
        # nästa användare fastnat i en kö som aldrig rör sig.
        if _lokal_plats:
            _gentider.append(time.time() - _gen_start)
            _lokal_semafor().release()
