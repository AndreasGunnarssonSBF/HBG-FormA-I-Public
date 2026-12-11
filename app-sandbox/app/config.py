from pydantic_settings import BaseSettings, SettingsConfigDict

from . import adresser


class Settings(BaseSettings):
    """Konfiguration via miljövariabler (sätts i docker-compose, app-sandbox)."""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Var de byggda apparnas filer ligger (samma 'projekt'-volym som bolt.diy).
    # En app serveras från <apps_dir>/<project_id>/dist/
    apps_dir: str = "/apps"

    # Registret (SQLite). Tom = <apps_dir>/_registry.db
    registry_db: str = ""

    # Kopplingar (pilot 2026-10-05): externa källor → en apps ./data, hämtat av servern.
    # Konfigurationen är skrivskyddad från repot; nycklarna är filer i en skrivskyddad
    # katalog monterad från värdens secrets/kopplingar/ (aldrig i repo eller compose).
    kopplingar_config: str = "/config/kopplingar.yaml"
    kopplingar_hemligheter: str = "/run/kopplingar"

    # Externa API:er för öppna appar (./extern, 2026-11-20): katalogen över godkända källor
    # (repo, granskas som kod), nycklarna som filer (värdens secrets/extern/, aldrig i repo)
    # och flaggan. "av" stänger proxyn helt; standard är på för alla öppna appar.
    externa_kallor_config: str = "/config/externa_kallor.yaml"
    extern_hemligheter: str = "/run/extern"
    extern_proxy: str = "pa"

    # formai-data (F-41) — sandboxen provisionerar datalager och proxar dataanrop hit.
    formai_data_url: str = "http://formai-data:8080"
    formai_data_master_key: str = ""

    # policy-tjänsten (F-11) — efter publicering triggar vi auto-klassning serverside
    # så appen får en dataklass (annars fastnar den på "ej klassad" i /appar).
    policy_url: str = "http://policy:8000"

    # Admin-nyckel för sandboxens hanterings-endpoints (/apps...).
    master_key: str = ""

    # Spår C: Presidio-sidecars för PII-maskning. Vi maskar HÄR i stället för via
    # gateway-guardrailen på strömmande anrop — en aktiv guardrail i LiteLLM buffrar
    # hela svaret (mätt: 1 chunk i stället för 12–100). Se pii.py för mätningen.
    # Sidecarsen ligger på pii-net (internal: true, noll egress).
    presidio_analyzer_url: str = "http://presidio-analyzer:3000"
    presidio_anonymizer_url: str = "http://presidio-anonymizer:3000"

    # Livscykel: arkivera appar som inte setts på N timmar (auto-resume vid åtkomst).
    idle_ttl_hours: float = 2.0

    # Bas-sökväg som Traefik routar hit (PathPrefix(`/app`)).
    base_path: str = "/app"

    # SSO-sessionens uppslagsadress. /access/gate frågar hit när Traefik INTE gav oss
    # någon identitets-header — vilket är fallet för `apps`-routern (/app/...), som bara
    # har app-access@docker och alltså aldrig passerar sso/sso-headers. Utan uppslaget
    # kan grinden inte skilja "inte inloggad" från "inloggad", och den inloggade fastnar
    # i en evig loop till /oauth2/start. Samma endpoint som middlewaren sso-headers
    # använder (compose.sso.yml): 202 + X-Auth-Request-Email när sessionen är giltig,
    # 401 annars. Tom sträng stänger av uppslaget (tester/dev).
    sso_auth_url: str = "http://oauth2-proxy:4180/oauth2/auth"

    # F-45: AI-proxy för byggda appar. Appen anropar ./ai/chat och ./ai/embed;
    # vi vidarebefordrar till gatewayen (LiteLLM) med nyckeln KVAR på servern —
    # nyckeln når aldrig webbläsaren. Skyddas av samma åtkomstgrind som appen.
    gateway_base_url: str = "http://litellm:4000/v1"
    gateway_api_key: str = ""                 # virtuell nyckel (BOLT_VIRTUAL_KEY)
    ai_chat_model: str = "formai-coder"          # LOKAL modell: fail-closed-fallback + byggdagbok för icke-öppet
    # Hjälp till den lokala byggmodellen (lokal_lyft.py, förbättringsprovet 2026-12-11). Allt av som standard;
    # allt körs på den lokala modellen, så klassningen och var data får ta vägen är oförändrade.
    lokal_planering: str = ""                 # "" av | none | low | medium | high (reasoning_effort för planen)
    lokal_granskning: bool = False            # modellen granskar sin app mot beställningen före leverans
    lokal_bygg_sampling: str = ""             # "" (temperature 0.2) | qwen | qwen-utan-straff | JSON
    lokal_bygg_resonemang: str = ""           # "" (inget tänkande) | low | medium | high – tänkande i bygget
    lokal_kodkoll: bool = False               # lokal kontroll av kända kodfel (kodkoll.py)
    lokal_sprakkoll: bool = False             # lokal stavnings-/engelskkoll av UI-texten (sprakkoll.py)
    lokal_recept: bool = False                # byggrecept per apptyp (app/recept/, lokal_lyft.recepttext)
    lokal_tillagg: bool = False               # extra regler i systemprompten för lokala byggen (lokal_lyft.TILLAGG_SYSTEM)
    # Vad en byggd app får när den INTE anger modell i ./ai/chat. Pilotbeslut 2026-09-30:
    # öppet → GPT-5.5. Klassgrinden (runtime._modell_for_klassen) byter ned till den lokala
    # modellen för allt som inte är klassat öppet, och för oklassade appar.
    ai_standard_model: str = adresser.OPPEN_MODELL   # FORMAI_OPEN_MODEL, standard formai-cloud
    ai_embed_model: str = "formai-embed"         # lokal embeddings-modell (CPU)
    # Vilka chattmodeller en app FÅR be om (övriga faller tillbaka till standard).
    ai_allowed_chat_models: str = "formai-coder,formai-cloud,formai-frontier"
    ai_max_input_chars: int = 200000          # tak per anrop (skydd mot missbruk)
    ai_max_tokens_cap: int = 2048             # tak för svarslängd
    # reasoning_effort för LOKALA modeller när anroparen inte väljer själv (ai_client.chat).
    # "none" = inget resonemang: 3–7 gånger snabbare och inga tomma svar när resonemanget
    # åt upp max_tokens (mätt 2026-11-29). Tomt = skicka inget fält (beteendet före 2026-11-29).
    ai_lokalt_resonemang: str = "none"
    # Rate limit per användare på byggda appars AI-anrop (säkerhetsgranskning fynd #6:
    # kostnads-/resurs-DoS). Glidande 60-sekundersfönster per identitet. 0 = av. Generöst
    # tilltaget som missbruks-backstop — normal interaktiv användning ligger långt under.
    ai_rate_per_min: int = 60
    # Transkribering för byggda appar (./ai/transcribe). Går DIREKT till den lokala
    # whisper-tjänsten (KB-Whisper, svensk) — inte via LiteLLM, som saknar ljud-route.
    # Appen i webbläsaren kan inte nå whisper själv (CSP connect-src 'self').
    whisper_url: str = "http://whisper:9000"
    # CTranslate2-konverteringen av KB-Whisper large — det formatet faster-whisper/speaches
    # kräver. Måste matcha WHISPER__MODEL i compose (annars 404 "not supported").
    whisper_model: str = "PierreMesure/kb-whisper-large-ct2"
    ai_max_audio_bytes: int = 100_000_000     # 100 MB tak per ljudfil

    # Server-side build ("Kör på server"): tak per byggsteg (npm install / vite build).
    build_timeout_sec: int = 600

    # F-40: isolerat bygge i slängbar buildbox-container via build-runner. app-sandbox
    # stegar appens källkod till buildwork-volymen och anropar runnern; npm/vite körs
    # ALDRIG längre i app-sandbox-processen.
    build_runner_url: str = "http://build-runner:8099"
    build_runner_token: str = ""        # BUILD_RUNNER_TOKEN (delad hemlighet app-sandbox↔runner)
    buildwork_dir: str = "/buildwork"   # transient per-bygge-katalog (egen volym)
    smoke_wait_ms: int = 4000           # hur länge rök-testet lyssnar efter runtime-fel

    # Serverfunktioner per app, fas 1 (2026-11-22, app/serverfn.py). Varje anrop körs i en
    # egen container via build-runner och docker-vakten; funktionen når bara fn-gateway.
    # Tid och minne sätts i vaktens mall (FN_*), inte här – här är bara app-sandbox egna tak.
    fn_gateway_url: str = "http://fn-gateway:8098"
    fn_timeout_sec: float = 10.0        # samma som FN_TIMEOUT_SEC i build-runner
    fn_max_samtidiga: int = 4           # samtidiga körningar på hela servern
    fn_ko_sek: float = 5.0              # hur länge ett anrop väntar på en ledig plats
    fn_rate_per_min: int = 30           # per användare och app
    fn_app_rate_per_min: int = 120      # per app, alla användare
    fn_max_anrop: int = 50              # plattformsanrop per körning
    fn_max_body: int = 256_000          # byte in till funktionen från appen
    fn_max_plattform_body: int = 1_000_000  # byte per anrop från funktionen till plattformen


settings = Settings()
