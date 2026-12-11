"""Halvautomatiskt e2e-byggtest för MALLARNAS startprompter (Steg 5 rest, del 1).

Skillnad mot e2e_publish.py: det testet matar HANDSKRIVNA filer och verifierar
byggPIPEN. Detta test matar en MALLS startprompt genom modellen (bolt → LiteLLM →
Ollama) och verifierar att den **genererade** appen faktiskt bygger + passerar
rök-testet. Det mäter alltså MALLKVALITET, inte pipen.

Bolt togs bort 2026-11-21: använd INPROCESS=1 (FormA(I):s egen generator, se nedan).
Kör INNE i app-sandbox-containern (når localhost:8090 på formai-net).
OBS: PYTHONPATH=/app krävs (annars hittas inte `app.config` när skriptet körs via sökväg):

    docker exec -e PYTHONPATH=/app -w /app formai-app-sandbox-1 python -B tests/e2e_mallar.py
    # urval + körningar styrs med env:
    #   docker exec -e PYTHONPATH=/app -e MALLAR=qr-generator -e RUNS=2 -w /app \
    #     formai-app-sandbox-1 python -B tests/e2e_mallar.py

För varje (mall × RUNS) rapporteras: genererade modellen filer? → bygge done/error
+ vilket stage som fällde. Slutar med en pass-rate-tabell per mall (flakiness syns).
Underkända byggen städas bort som i e2e_publish.py.

GENERATIONSSTEGET är verifierat skarpt mot servern 2026-06-24: bolt /api/chat med
chatMode='build' + promptId='optimized' får lokala modellen (formai-coder) att skriva en
boltArtifact med filer (med promptId='default' gör den det INTE). Byggdelen är samma
beprövade kontrakt som e2e_publish.py. Strömmen är ai-sdk-data (0:"..."-rader).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request as u

from app.config import settings

SB = "http://localhost:8090"
BOLT = "http://bolt:5173"
KEY = settings.master_key

# --- Generation (bolt /api/chat) — JUSTERA per bolt.diy-version på servern -----
CHAT_URL = f"{BOLT}/api/chat"
CHAT_MODEL = os.environ.get("CHAT_MODEL", "formai-coder")
CHAT_PROVIDER = os.environ.get("CHAT_PROVIDER", "OpenAILike")
# chatMode 'build' = kod-prompt (annars discuss → bara plan + quick-actions).
# promptId 'optimized' krävs: med 'default' följer lokala 27B-modellen INTE
# boltArtifact-formatet (skriver markdown/shell i stället). Verifierat 2026-06-24.
CHAT_PROMPT_ID = os.environ.get("CHAT_PROMPT_ID", "optimized")
GEN_TIMEOUT = int(os.environ.get("GEN_TIMEOUT", "420"))   # modellen är långsam (~14 t/s)
RUNS = int(os.environ.get("RUNS", "3"))

# --- A4 scaffold-läge (SCAFFOLD=1) ------------------------------------------
# Hämtar mallens körbara kod-skelett från policy, inlinar det i prompten ("ändra
# BARA det som behövs, fyll SLOT:"), och bygger den SAMMANSLAGNA filuppsättningen
# (skelett som bas, modellens utdata skriver över). Mäter om scaffold+diff lyfter
# en svag modells träffsäkerhet vs fri generering (A2-baslinjen).
SCAFFOLD = os.environ.get("SCAFFOLD") == "1"
POLICY = os.environ.get("POLICY_INTERNAL_URL", "http://policy:8000")

# --- B7 studio-väg (STUDIO=1) -----------------------------------------------
# Genererar via FormA(I):s EGNA /apps/{id}/generate (SSE) i stället för bolt /api/chat.
# Detta är "av-boltad"-vägen som ska ersätta bolt; B7 mäter dess pass-rate mot bolt-
# baslinjen (#31) med SAMMA modell (CHAT_MODEL) → äkta paritetsjämförelse.
STUDIO = os.environ.get("STUDIO") == "1"

# --- Modelljämförelse (INPROCESS=1) — 2026-10-08 ------------------------------
# Kör FormA(I):s EGEN generator (generate.generate_sse: samma systemprompt, parsning och
# maskning som /apps/{id}/generate) direkt i containern, med CHAT_MODEL som den är.
# Skälet: HTTP-vägen byter tyst ut en modell som inte står i klassens tillåtna_modeller
# (guard-model) och tvingar icke-admins till standardmodellen — bra i drift, men då går
# en kandidat (t.ex. formai-test-sol) aldrig att mäta. Här kortsluts BARA modellvalet; allt
# annat är produktionskoden. Kör baslinjen med samma läge (CHAT_MODEL=formai-cloud).
INPROCESS = os.environ.get("INPROCESS") == "1"

# Stickprovet (8 mallar) — täcker extern tjänst, tunga deps, npm-dep, ./ai, ./data,
# komplex logik + en knapphändig canary. Startprompterna speglar config/mallar/index.yaml.
SAMPLE = {
    "qr-generator":
        "Bygg en Vite + React-app som genererar QR-koder. Använd npm-paketet 'qrcode' "
        "(lägg i package.json) för att rendera en QR-kod från inmatad text/länk till en "
        "canvas, med en knapp för att ladda ner som PNG för utskrift. Allt sker offline i webbläsaren.",
    "klarsprak-agent":
        "Bygg en Vite + React-app i split-view för klarspråk. Vänster: inmatningsfält för "
        "byråkratisk text. Höger: resultatet. Vid klick anropa FormA(I):s AI ./ai/chat med en "
        "systeminstruktion om att skriva om texten till enkelt, tydligt klarspråk på svenska och "
        "behålla innebörden. Visa en laddningsindikator medan svaret hämtas, och en kopiera-knapp.",
    "triage-agent":
        "Bygg en Vite + React-app för triage. UI: ett textfält för ett inkommande ärende eller en "
        "synpunkt. Vid klick anropa FormA(I):s AI ./ai/chat för att returnera kategori, föreslagen "
        "prioritet (låg/medel/hög) och en kort motivering. Visa resultatet som tydliga taggar/kort. "
        "Stöd även att klistra in flera rader och kategorisera dem var för sig i en lista.",
    "resursbokning":
        "Bygg en Vite + React-app för resursbokning. Välj resurs (lokal/bil/utrustning) och boka "
        "en tid i en veckovy; varna vid krock med en befintlig bokning. Spara via ./data och visa "
        "veckans bokningar. Använd testdata.",
    "dashboard":
        "Bygg en dashboard som visar nyckeltal som kort och ett par diagram baserat på testdata, "
        "med möjlighet att filtrera per kategori.",
    "dokument-qa":
        "Bygg en Vite + React-app för dokument-Q&A. 1) Uppladdningszon för en PDF. 2) Läs texten "
        "med pdfjs-dist (lazy-importera först när en fil valts). 3) Dela texten i stycken och skapa "
        "embeddings via FormA(I):s proxy ./ai/embed. 4) Ett frågefält: vid fråga hämta de mest "
        "relevanta styckena (cosinus-likhet) och anropa ./ai/chat för ett svar som hänvisar till "
        "sidnummer i formen [sida N]. 5) Visa svaret och vilka sidor det bygger på. Säg tydligt att "
        "allt körs lokalt.",
    "motesprotokoll-stadare":
        "Split-view: Anteckningar -> Närvarande/Beslut/Åtgärder.",
    "motes-ai":
        "Bygg en mötesapp som transkriberar och sammanfattar. 1) UI: uppladdningszon för ljudfiler. "
        "2) Skicka filen som multipart/form-data (fältnamn 'file') till FormA(I):s relativa endpoint "
        "'./ai/transcribe' — använd ALDRIG en absolut adress, appen får bara anropa sin egen origin. "
        "3) Svaret är JSON: {text, segments:[{start,end,text}], language}. Visa transkriptet med "
        "tidsstämplar (mm:ss). 4) Skicka transkriptet till './ai/chat' för Sammanfattning, Beslut och "
        "Action items på svenska. 5) Laddningsindikator + kopiera-knapp. 6) Visa tydligt: '🔒 Lokal "
        "behandling med KB-Whisper (svensk) – ingen data lämnar servern'. OBS: talaridentifiering "
        "(diarization) finns inte — svaret har inget 'speaker'-fält.",
    # A4: scaffold-mallar (har kod-skelett i config/mallar/<id>/scaffold). Startprompter = index.yaml.
    "enkat":
        "Bygg en enkät med några frågor (flerval och fritext) och en sida som visar en "
        "sammanställning av svaren. Samla inte in personuppgifter.",
    "internt-formular":
        "Bygg ett internt formulär där en medarbetare kan skicka in en anmälan med titel, "
        "beskrivning och kategori, och se en lista över inskickade anmälningar.",
    "infosida":
        "Bygg en informationssida med rubrik, beskrivande text, en bildsektion och kontaktinformation.",
}

# --- Ändringsvarv (ANDRA=1) — modellprovet 2026-12-10 --------------------------
# Vibe-kodning är sällan ett enda bygge: efter första bygget ber användaren om en ändring.
# Med ANDRA=1 följs varje lyckat bygge av ett ändringsvarv precis som i Skapa: samtalet är
# [första prompten, appens filer som assistentsvar] och den nya önskan. Modellen ska bara
# skriva de filer den ändrar; de läggs över de gamla och appen byggs om. Godkänt = bygget
# blir done OCH varje del av önskan syns i de ändrade filerna (varje grupp: något av orden).
ANDRA = os.environ.get("ANDRA") == "1"

# Reparationsloopen (REPARERA=1, 2026-12-11): i Skapa matas byggfelen tillbaka till modellen upp till
# MAX_REPAIR gånger (forma-ui Workspace.tsx, handlePublish) med samma text som REPARATIONSTEXT nedan.
# Utan den mäter provet bara första försöket. `build` är fortfarande första försöket (jämförbart med
# äldre körningar); `efter_lagning` är slutläget och `lagningar` antalet försök som gick åt.
REPARERA = os.environ.get("REPARERA") == "1"
MAX_REPAIR = 3


def reparationstext(fel: list[str]) -> str:
    """Ordagrant som Workspace.tsx (repairMsg)."""
    return ("Bygget misslyckades med följande fel:\n- " + "\n- ".join(fel)
            + "\n\nSkriv om ENDAST de filer som behövs för att åtgärda felen ovan. Returnera hela filer som "
            + '<boltAction type="file" filePath="…">-block med relativa sökvägar. Ändra inget annat.')
ANDRINGAR = {
    "qr-generator": ("Lägg till ett val för QR-kodens storlek (liten, mellan, stor) och en lista med de fem "
                     "senaste texterna som man kan klicka på för att göra om koden.", [["storlek", "size"], ["senaste", "recent", "historik"]]),
    "klarsprak-agent": ("Lägg till en räknare som visar antal ord före och efter omskrivningen, och en knapp "
                        "som rensar båda fälten.", [["ord", "words"], ["rensa", "clear", "reset"]]),
    "triage-agent": ("Lägg till ett filter överst så att man kan visa bara ärenden med hög prioritet, och en "
                     "knapp som exporterar listan som CSV.", [["csv"], ["filter", "hög prioritet", "prioritet"]]),
    "resursbokning": ("Lägg till en knapp för att avboka en bokning, med en bekräftelsefråga innan den tas bort.",
                      [["avboka", "cancel"], ["confirm", "bekräfta", "säker"]]),
    "dashboard": ("Lägg till ett sökfält som filtrerar korten på namn, och gör så att man kan växla mellan "
                  "ljust och mörkt läge.", [["sök", "search", "filter"], ["mörk", "dark"]]),
    "dokument-qa": ("Lägg till en historik under frågefältet med de tre senaste frågorna och svaren.",
                    [["historik", "history", "senaste"]]),
    "motesprotokoll-stadare": ("Lägg till en knapp som kopierar hela resultatet till urklipp, och visa "
                               "texten 'Kopierat!' i två sekunder.", [["clipboard"], ["kopierat"]]),
    "motes-ai": ("Lägg till en knapp som laddar ner transkriptet som en textfil.", [["download", "ladda ner"], ["blob", "createobjecturl", "data:text"]]),
    "enkat": ("Lägg till en fråga om hur nöjd man är på en skala 1–5, och visa medelvärdet i "
              "sammanställningen.", [["medel", "average", "snitt"], ["nöjd"]]),
    "internt-formular": ("Lägg till ett fält för prioritet (låg, normal, hög) och sortera listan så att hög "
                         "prioritet visas först.", [["prioritet", "priority"], ["sort"]]),
    "infosida": ("Lägg till en sektion med vanliga frågor där svaren fälls ut när man klickar på frågan.",
                 # Utfällningen kan byggas med <details> eller med state (openIndex/isOpen); båda räknas
                 # (2026-12-11: GLM byggde en fungerande state-variant som de gamla orden missade).
                 [["vanliga frågor", "faq"], ["<details", "expanded", "toggle", "aria-expanded",
                                               "openindex", "setopen", "isopen", "accordion"]]),
}
SPARA = os.environ.get("SPARA")  # katalog: sparar genererade filer per körning för kodbedömningen

RESULTS: list[dict] = []


# ---- HTTP-hjälpare (samma stil som e2e_publish.py) -------------------------
def _raw(url, method="GET", body=None, headers=None, timeout=GEN_TIMEOUT):
    data = json.dumps(body).encode() if body is not None else None
    r = u.Request(url, data=data, method=method)
    for k, v in (headers or {}).items():
        r.add_header(k, v)
    if data:
        r.add_header("Content-Type", "application/json")
    try:
        resp = u.urlopen(r, timeout=timeout)
        return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:  # noqa: BLE001
        return 0, str(e).encode()


def jreq(url, **kw):
    s, raw = _raw(url, **kw)
    try:
        return s, json.loads(raw)
    except Exception:  # noqa: BLE001
        return s, {"_raw": raw.decode("utf-8", "replace")[:600]}


def poll(status_fn, tries=210, interval=2):
    last = {"status": "timeout"}
    for _ in range(tries):
        time.sleep(interval)
        _s, d = status_fn()
        if isinstance(d, dict):
            last = d
            if d.get("status") in ("done", "error"):
                return d
    return last


# ---- Generation: startprompt -> filer via bolt /api/chat -------------------
def _chat_body(prompt: str) -> dict:
    """bolt.diy-kontraktet (verifierat mot /app/app/routes/api.chat.ts på servern):
    model/provider extraheras ur meddelandets [Model]/[Provider]-prefix; provider-
    nyckel/bas-URL kommer från serverns env (OPENAI_LIKE_*), inte cookies. Route:n
    destrukturerar även files + contextOptimization → skicka dem explicit."""
    content = f"[Model: {CHAT_MODEL}]\n\n[Provider: {CHAT_PROVIDER}]\n\n{prompt}"
    return {
        "messages": [{"role": "user", "content": content}],
        "files": {},
        "contextOptimization": False,
        "chatMode": "build",
        "promptId": CHAT_PROMPT_ID,
    }


def _parse_stream(raw: bytes) -> tuple[str, str]:
    """Plocka ihop assistentens text ur ai-sdk-strömmen.
    Stödjer dels rader på formen 0:"...", dels rå text som fallback.
    Returnerar (text, debug_första_bitar)."""
    txt = raw.decode("utf-8", "replace")
    debug = txt[:500]
    chunks = re.findall(r'(?m)^0:(".*?")\s*$', txt)
    if chunks:
        out = []
        for c in chunks:
            try:
                out.append(json.loads(c))
            except Exception:  # noqa: BLE001
                pass
        return "".join(out), debug
    # fallback: kanske ren text/SSE — returnera allt och låt artefakt-parsern leta
    return txt, debug


def _artifact_files(text: str) -> list[dict]:
    """Extrahera <boltAction type="file" filePath="...">INNEHÅLL</boltAction>."""
    files = []
    for m in re.finditer(
        r'<boltAction[^>]*type="file"[^>]*filePath="([^"]+)"[^>]*>(.*?)</boltAction>',
        text, re.DOTALL,
    ):
        path = m.group(1).strip()
        # Spegla bolt-workbenchens normalisering (patch.mjs: WORK='/home/project/'):
        # ta bort WORK-prefixet + inledande snedstreck. Annars avvisar app-sandbox
        # absoluta sökvägar (main.py: os.path.isabs) och moln-modeller som skriver
        # /home/project/... (t.ex. formai-cloud) faller orättvist i mätningen.
        if path.startswith("/home/project/"):
            path = path[len("/home/project/"):]
        path = path.lstrip("/")
        content = m.group(2)
        # bolt kan inleda innehållet med en radbrytning
        if content.startswith("\n"):
            content = content[1:]
        files.append({"path": path, "content": content, "encoding": "utf8"})
    return files


# ---- A4 scaffold-hjälpare ---------------------------------------------------
def _fetch_scaffold(mall_id: str) -> list[dict] | None:
    """Hämta mallens kod-skelett från policy. None om endpoint/mall saknas; [] om mallen
    saknar skelett (then fall vi tillbaka till fri generering)."""
    s, d = jreq(f"{POLICY}/templates/{mall_id}/scaffold", timeout=20)
    if s != 200 or not isinstance(d, dict):
        return None
    return d.get("files") or []


def _scaffold_prompt(startprompt: str, scaffold: list[dict]) -> str:
    blocks = "\n".join(f"--- {f['path']} ---\n{f['content']}" for f in scaffold)
    return (
        f"{startprompt}\n\n"
        "Du får ett FÄRDIGT, byggbart Vite + React-skelett nedan. UPPGIFT: ändra/utöka BARA det som "
        "behövs för beskrivningen ovan och fyll i platserna märkta 'SLOT:'. Behåll skelettets struktur, "
        "relativa bas (base:'./') och att det bygger. Lägg INTE till nya npm-beroenden om det inte krävs. "
        "Skriv om HELA filer du ändrar som <boltAction type=\"file\" filePath=\"src/...\">-block med "
        "relativa sökvägar. Returnera bara de filer du faktiskt ändrar eller lägger till.\n\n"
        "=== BEFINTLIGT SKELETT ===\n" + blocks
    )


def _merge(scaffold: list[dict], model_files: list[dict]) -> list[dict]:
    """Skelett som bas; modellens utdata skriver över per sökväg (diff-semantik som workbench)."""
    merged = {f["path"]: f["content"] for f in scaffold}
    for f in model_files:
        merged[f["path"]] = f["content"]
    return [{"path": p, "content": c, "encoding": "utf8"} for p, c in merged.items()]


# ---- B7 studio-väg: generering via /apps/{id}/generate (SSE) ----------------
def _parse_sse_files(raw: bytes) -> tuple[list[dict], str]:
    """Plocka fil-events ur studio-SSE-strömmen. Rader 'data: {json}' med
    {type:start|token|file|done|error}. Returnerar (filer, status-detalj)."""
    files: list[dict] = []
    detail = ""
    model = ""
    svar: list[str] = []
    for line in raw.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        try:
            ev = json.loads(line[5:].strip())
        except Exception:  # noqa: BLE001
            continue
        t = ev.get("type")
        if t == "start":
            model = ev.get("model", "")
        elif t == "token":
            svar.append(ev.get("text", ""))
        elif t == "file":
            files.append({"path": ev.get("path", ""), "content": ev.get("content", ""), "encoding": "utf8"})
        elif t == "done":
            detail = f"done, {ev.get('file_count', len(files))} filer (modell={ev.get('model', model)})"
        elif t == "error":
            detail = f"error: {ev.get('message', '')}"
    # Modellens hela svarstext (2026-12-11): Gemma 4 31B tappade App.jsx i 16 av 22 byggen trots
    # 50–120 s generering. Utan texten går det inte att skilja ett trasigt fil-block (tolkningen)
    # från text som aldrig kom fram (vLLM:s tolk) — sparas med SPARA, ändrar inte mätningen.
    SISTA_SVAR["text"] = "".join(svar)
    return files, detail


SISTA_SVAR: dict[str, str] = {"text": ""}


def generate_app_studio(mall_id: str, prompt: str, pid: str) -> tuple[list[dict], str]:
    """Generera via FormA(I):s egna /apps/{id}/generate (SSE). Samma scaffold-/merge-
    semantik som bolt-vägen och samma CHAT_MODEL → rättvis paritetsmätning mot baslinjen."""
    scaffold = _fetch_scaffold(mall_id) if SCAFFOLD else None
    use_scaffold = bool(scaffold)
    gen_prompt = _scaffold_prompt(prompt, scaffold) if use_scaffold else prompt
    s, raw = _raw(f"{SB}/apps/{pid}/generate", method="POST",
                  headers={"X-Admin-Key": KEY},
                  body={"prompt": gen_prompt, "model": CHAT_MODEL}, timeout=GEN_TIMEOUT)
    if s not in (200, 201):
        return [], f"HTTP {s}: {raw[:200]!r}"
    model_files, detail = _parse_sse_files(raw)
    if use_scaffold:
        merged = _merge(scaffold, model_files)
        return merged, f"[studio+scaffold] {len(model_files)} fr modell, {len(merged)} mergat ({detail})"
    if not model_files:
        return [], f"[studio] inga fil-events. {detail}"
    return model_files, f"[studio] {len(model_files)} filer ({detail})"


def som_artefakt(files: list[dict]) -> str:
    """Filerna i samma format som modellen skriver dem (så ser ett tidigare svar ut i Skapa)."""
    delar = [f'<boltAction type="file" filePath="{f["path"]}">{f["content"]}</boltAction>' for f in files]
    return '<boltArtifact id="app" title="App">\n' + "\n".join(delar) + "\n</boltArtifact>"


def generate_app_inprocess(mall_id: str, prompt: str, pid: str,
                           messages: list | None = None) -> tuple[list[dict], str]:
    import asyncio

    from app import generate

    async def _modellen_som_den_ar(description, requested, requested_class=None, etiketter=None, project_id=None):
        return CHAT_MODEL, "öppen"

    generate._effective_model = _modellen_som_den_ar

    async def _kor() -> bytes:
        delar: list[str] = []
        async for c in generate.generate_sse(prompt=prompt, model=CHAT_MODEL, app_id=pid,
                                             user="e2e-mallar", messages=messages):
            delar.append(c.decode() if isinstance(c, bytes) else c)
        return "".join(delar).encode()

    t0 = time.time()
    try:
        raw = asyncio.run(asyncio.wait_for(_kor(), GEN_TIMEOUT))
    except Exception as e:  # noqa: BLE001
        return [], f"[inprocess] {type(e).__name__}: {e}"
    model_files, detail = _parse_sse_files(raw)
    if not model_files:
        return [], f"[inprocess] inga fil-events. {detail}"
    return model_files, f"[inprocess] {len(model_files)} filer på {time.time() - t0:.0f} s ({detail})"


def generate_app(mall_id: str, prompt: str, pid: str) -> tuple[list[dict], str]:
    if INPROCESS:
        return generate_app_inprocess(mall_id, prompt, pid)
    if STUDIO:
        return generate_app_studio(mall_id, prompt, pid)
    scaffold = _fetch_scaffold(mall_id) if SCAFFOLD else None
    use_scaffold = bool(scaffold)
    gen_prompt = _scaffold_prompt(prompt, scaffold) if use_scaffold else prompt
    s, raw = _raw(CHAT_URL, method="POST", body=_chat_body(gen_prompt), timeout=GEN_TIMEOUT)
    if s not in (200, 201):
        return [], f"HTTP {s}: {raw[:200]!r}"
    text, debug = _parse_stream(raw)
    model_files = _artifact_files(text)
    if use_scaffold:
        merged = _merge(scaffold, model_files)
        return merged, f"[scaffold] {len(model_files)} filer från modellen, {len(merged)} totalt (mergat)"
    if SCAFFOLD:  # scaffold begärt men mallen saknar skelett → fri generering, flaggat
        if not model_files:
            return [], f"[fri gen, ej scaffold] inga boltAction-filer. {debug!r}"
        return model_files, f"[fri gen, ej scaffold] {len(model_files)} filer"
    if not model_files:
        return [], f"inga boltAction-filer hittades. RAW (debug): {debug!r}"
    return model_files, f"{len(model_files)} filer, {sum(len(f['content']) for f in model_files)} tecken"


# ---- Bygge + verifiering (samma kontrakt som e2e_publish.py) ---------------
def build_app(pid: str, files: list[dict], title: str) -> dict:
    s, d = jreq(f"{SB}/apps/{pid}/build", method="POST",
                headers={"X-Admin-Key": KEY},
                body={"title": title, "owner_email": "", "files": files})
    if s != 200:
        return {"status": "http_error", "error": f"build POST -> {s}: {d}"}
    return poll(lambda: jreq(f"{SB}/apps/{pid}/build/status", headers={"X-Admin-Key": KEY}))


def delete_app(pid: str):
    jreq(f"{SB}/apps/{pid}", method="DELETE", headers={"X-Admin-Key": KEY})


# ---- Reparationsloopen (REPARERA=1) -----------------------------------------
def reparera(mall_id: str, prompt: str, pid: str, files: list[dict], res: dict,
             rec: dict) -> tuple[list[dict], dict]:
    """Som Skapa: strukturerade byggfel tillbaka till modellen, filerna läggs över och appen byggs
    om, högst MAX_REPAIR gånger. Startfel/timeout utan fellista lagas inte (som i Workspace.tsx)."""
    rec["efter_lagning"] = rec["build"]
    rec["lagningar"] = 0
    historik = [{"role": "user", "content": prompt}, {"role": "assistant", "content": som_artefakt(files)}]
    while rec["efter_lagning"] != "done" and rec["lagningar"] < MAX_REPAIR and res.get("errors"):
        rec["lagningar"] += 1
        historik.append({"role": "user", "content": reparationstext(list(res["errors"]))})
        t = time.time()
        nya, detalj = generate_app_inprocess(mall_id, historik[-1]["content"], pid, messages=list(historik))
        print(f"  LAGNING {rec['lagningar']}: {detalj}", flush=True)
        if not nya:
            break
        historik.append({"role": "assistant", "content": som_artefakt(nya)})
        sammanslagna = {f["path"]: f for f in files}
        sammanslagna.update({f["path"]: f for f in nya})
        files = list(sammanslagna.values())
        res = build_app(pid, files, f"E2E mall {mall_id}")
        rec["efter_lagning"] = res.get("status", "?")
        rec["lagning_s"] = round(rec.get("lagning_s", 0) + time.time() - t, 1)
        fel = " | ".join(res.get("errors") or [])
        print(f"  LAGNING {rec['lagningar']} BYGGE: {rec['efter_lagning']} (stage={res.get('stage', '')}) "
              f"{fel[:200]}", flush=True)
    if rec["lagningar"] and SPARA:
        with open(os.path.join(SPARA, f"{mall_id}_{rec['run']}_lagad.json"), "w", encoding="utf-8") as f:
            json.dump({"mall": mall_id, "bygge": rec["efter_lagning"], "lagningar": rec["lagningar"],
                       "filer": files}, f, ensure_ascii=False)
    return files, res


# ---- Körning ---------------------------------------------------------------
def run_one(mall_id: str, prompt: str, run_ix: int) -> dict:
    pid = f"_e2e_mall_{re.sub(r'[^a-z0-9]', '', mall_id.lower())}_{run_ix}"
    rec = {"mall": mall_id, "run": run_ix, "generated": False, "build": "skip",
           "stage": "", "detail": ""}
    print(f"\n=== {mall_id} (körning {run_ix}/{RUNS}) ===", flush=True)
    t0 = time.time()
    SISTA_SVAR["text"] = ""  # en generering som kastar får inte spara förra körningens svar
    files, gdetail = generate_app(mall_id, prompt, pid)
    rec["gen_s"] = round(time.time() - t0, 1)
    print(f"  generering: {gdetail}", flush=True)
    if not files:
        rec["detail"] = gdetail
        if SPARA:  # svaret utan fil-block är just det som behöver läsas (2026-12-11)
            os.makedirs(SPARA, exist_ok=True)
            with open(os.path.join(SPARA, f"{mall_id}_{run_ix}.json"), "w", encoding="utf-8") as f:
                json.dump({"mall": mall_id, "prompt": prompt, "bygge": "inga-filer", "filer": [],
                           "svar": SISTA_SVAR["text"]}, f, ensure_ascii=False)
        return rec
    rec["generated"] = True
    rec["filer"] = len(files)
    t1 = time.time()
    res = build_app(pid, files, f"E2E mall {mall_id}")
    rec["bygg_s"] = round(time.time() - t1, 1)
    rec["build"] = res.get("status", "?")
    rec["stage"] = res.get("stage", "")
    if rec["build"] != "done":
        errs = " | ".join(res.get("errors") or []) or (res.get("error") or "")
        rec["detail"] = f"stage={rec['stage']} {errs}"[:300]
        tail = (res.get("log_tail") or "")[-800:]
        if tail:
            print(f"  LOGG-svans:\n{tail}", flush=True)
    print(f"  BYGGE: {rec['build']} (stage={rec['stage']}) {rec['detail']}", flush=True)
    if REPARERA and INPROCESS:
        files, res = reparera(mall_id, prompt, pid, files, res, rec)
    if SPARA:
        os.makedirs(SPARA, exist_ok=True)
        with open(os.path.join(SPARA, f"{mall_id}_{run_ix}.json"), "w", encoding="utf-8") as f:
            json.dump({"mall": mall_id, "prompt": prompt, "bygge": rec["build"], "filer": files,
                       "svar": SISTA_SVAR["text"]}, f, ensure_ascii=False)
    if ANDRA and INPROCESS and "done" in (rec["build"], rec.get("efter_lagning")) and mall_id in ANDRINGAR:
        onskan, nyckelord = ANDRINGAR[mall_id]
        historik = [{"role": "user", "content": prompt},
                    {"role": "assistant", "content": som_artefakt(files)},
                    {"role": "user", "content": onskan}]
        t2 = time.time()
        nya, adetail = generate_app_inprocess(mall_id, onskan, pid, messages=historik)
        rec["andring_gen_s"] = round(time.time() - t2, 1)
        print(f"  ÄNDRING generering: {adetail}", flush=True)
        if nya:
            sammanslagna = {f["path"]: f for f in files}
            sammanslagna.update({f["path"]: f for f in nya})
            text = " ".join(f["content"].lower() for f in nya)
            rec["andring_traff"] = all(any(k.lower() in text for k in grupp) for grupp in nyckelord)
            rec["andring_filer"] = len(nya)
            r2 = build_app(pid, list(sammanslagna.values()), f"E2E mall {mall_id}")
            rec["andring"] = r2.get("status", "?")
            if rec["andring"] != "done":
                rec["andring_detalj"] = (f"stage={r2.get('stage', '')} "
                                         + " | ".join(r2.get("errors") or []))[:300]
            if SPARA:
                with open(os.path.join(SPARA, f"{mall_id}_{run_ix}_andring.json"), "w", encoding="utf-8") as f:
                    json.dump({"mall": mall_id, "prompt": onskan, "bygge": rec["andring"],
                               "filer": list(sammanslagna.values()), "andrade": [x["path"] for x in nya],
                               "svar": SISTA_SVAR["text"]},
                              f, ensure_ascii=False)
        else:
            rec["andring"] = "gen_fail"
            rec["andring_traff"] = False
        print(f"  ÄNDRING BYGGE: {rec['andring']} träff={rec['andring_traff']} "
              f"{rec.get('andring_detalj', '')}", flush=True)
    delete_app(pid)
    return rec


def main():
    if not KEY:
        print("FEL: master_key saknas i app-sandbox-konfigen.")
        sys.exit(2)
    pick = os.environ.get("MALLAR")
    ids = [x.strip() for x in pick.split(",")] if pick else list(SAMPLE.keys())
    unknown = [i for i in ids if i not in SAMPLE]
    if unknown:
        print(f"Okända mallar: {unknown}. Tillgängliga: {list(SAMPLE)}")
        sys.exit(2)

    print(f"Stickprov: {ids} × {RUNS} körningar (väg={'INPROCESS generate_sse' if INPROCESS else 'STUDIO /generate' if STUDIO else 'bolt /api/chat'}, "
          f"modell={CHAT_MODEL}, läge={'SCAFFOLD+diff' if SCAFFOLD else 'fri generering'})", flush=True)
    for mid in ids:
        for ix in range(1, RUNS + 1):
            RESULTS.append(run_one(mid, SAMPLE[mid], ix))

    # Sammanfattning: pass-rate per mall (done / antal körningar)
    print("\n==== PASS-RATE PER MALL ====", flush=True)
    print(f"{'mall':28} {'pass':>6} {'gen-fail':>9} {'build-fail':>11}  vanligaste-stage", flush=True)
    worst = []
    for mid in ids:
        rows = [r for r in RESULTS if r["mall"] == mid]
        done = sum(1 for r in rows if r["build"] == "done")
        genf = sum(1 for r in rows if not r["generated"])
        bf = [r for r in rows if r["generated"] and r["build"] != "done"]
        stages = {}
        for r in bf:
            stages[r["stage"] or "?"] = stages.get(r["stage"] or "?", 0) + 1
        common = max(stages, key=stages.get) if stages else "-"
        print(f"{mid:28} {done}/{len(rows):<4} {genf:>9} {len(bf):>11}  {common}", flush=True)
        if done < len(rows):
            worst.append(mid)

    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["build"] == "done")
    print(f"\n==== TOTALT: {passed}/{total} byggen 'done' ====", flush=True)
    if REPARERA:
        lagade = sum(1 for r in RESULTS if r.get("efter_lagning", r["build"]) == "done")
        print(f"==== EFTER LAGNING (högst {MAX_REPAIR}): {lagade}/{total} byggen 'done' ====", flush=True)
    if ANDRA:
        av = [r for r in RESULTS if "andring" in r]
        ok = sum(1 for r in av if r["andring"] == "done" and r.get("andring_traff"))
        print(f"==== ÄNDRINGAR: {ok}/{len(av)} byggda med ändringen på plats ====", flush=True)
    gen = sorted(r["gen_s"] for r in RESULTS if r.get("generated"))
    if gen:
        print(f"Generering median {gen[len(gen) // 2]} s (min {gen[0]}, max {gen[-1]})", flush=True)
    # Modellprov (2026-12-10): UT=<fil> skriver alla körningar som JSON för jämförelsen.
    if os.environ.get("UT"):
        with open(os.environ["UT"], "w", encoding="utf-8") as f:
            json.dump({"modell": CHAT_MODEL, "korningar": RESULTS}, f, ensure_ascii=False, indent=1)
    if worst:
        print(f"Mallar med fel/flakiness att åtgärda: {worst}", flush=True)
    # exit 0 så CI inte bryts av modellvarians; resultatet läses ur tabellen
    sys.exit(0)


if __name__ == "__main__":
    main()
