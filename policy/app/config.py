from pydantic_settings import BaseSettings, SettingsConfigDict
from . import adresser


class Settings(BaseSettings):
    """Konfiguration via miljövariabler (eller .env)."""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Var project.md lagras — montera en volym hit (samma 'projekt'-volym som bolt.diy)
    projects_dir: str = "/app/projekt"

    # Var policy-regler/mallar ligger (./config monteras read-only hit)
    config_dir: str = "/app/config"

    # DS-Admin-redigerbart override av klassningsreglerna (signalord, tillåtna modeller,
    # default-klass). Skrivbart (i projekt-volymen). Tom = <projects_dir>/_klassning.yaml.
    classification_override_path: str = ""

    # Var granskningsflaggor (auto-klassning F-11) lagras.
    # Tom = <projects_dir>/_reviews.json
    reviews_path: str = ""

    # RAG (F-33/F-42): lokal vektorlagring för KÄNSLIG data + embeddings via gateway.
    rag_dir: str = "/app/rag"              # lokal vektorlagring (montera volym)
    embeddings_model: str = "formai-embed"    # modellnamn i litellm/config.yaml (lokal, CPU)

    # Samtycke (välkomstsida F-25). Tom = <projects_dir>/_consents.json
    consent_path: str = ""

    # Admins (roll-spärr för /admin, /register, /admin/users). Permanenta admins —
    # kommaseparerade e-poster — kan inte tas bort i gränssnittet (skydd mot utlåsning).
    admin_emails: str = ""  # ADMIN_EMAILS i .env (krävs)
    # Redigerbar admin-lista. Tom = <projects_dir>/_admins.json
    admins_path: str = ""
    # /vem-ar-jag (testsida: SSO + Graph, chef). Bara dessa ser den — alla andra får 404.
    vem_ar_jag_tillatna: str = ""  # VEM_AR_JAG_TILLATNA i .env; tom = sidan av för alla

    # DS-Admins (data stewards) — får redigera klassningsreglerna (/classification).
    # Permanenta (frö) via DS_ADMIN_EMAILS; vanliga admins är superset.
    ds_admin_emails: str = ""
    dataadmins_path: str = ""    # Tom = <projects_dir>/_dataadmins.json
    # Lyssna-gruppen: vilka som får skicka in mötesboten. Tom grupp = bara admins.
    lyssna_emails: str = ""
    lyssnagrupp_path: str = ""   # Tom = <projects_dir>/_lyssnagrupp.json

    # Av/på-växlar för bannerns funktioner (funktioner.py). Tom = <projects_dir>/_funktioner.json.
    # Saknad fil = allt påslaget, dvs. exakt som innan växlarna fanns.
    funktioner_path: str = ""
    # Vem som ser verktygen utöver grunden (funktionsgrupper.py). Tom = <projects_dir>/_funktionsgrupper.json.
    # Saknad fil = alla grupper stängda, bara admins kommer in.
    funktionsgrupper_path: str = ""

    # Behovsregister (matchning mot signaler/utlysningar). Tom = <projects_dir>/_needs.json
    needs_path: str = ""
    behovsprocess_path: str = ""      # tom => <projects_dir>/_behovsprocess.json

    # app-sandbox (F-40/F-43): körstatus för byggda appar + delning. Policy anropar
    # app-sandbox för appöversikten (/appar) och delning via dess admin-nyckel.
    app_sandbox_url: str = "http://app-sandbox:8090"
    app_sandbox_master_key: str = ""

    # Gateway (LiteLLM) — används för bildgenerering
    gateway_base_url: str = "http://litellm:4000/v1"
    gateway_api_key: str = ""              # LITELLM_MASTER_KEY eller en virtuell nyckel
    image_model: str = "formai-image"         # modellnamnet i litellm/config.yaml

    # Presidio-sidecars (pii-net, noll egress) — lokal PII-maskning före STRÖMMANDE
    # molnanrop, så att gateway-guardrailen inte buffrar svaret. Se app/pii.py.
    presidio_analyzer_url: str = "http://presidio-analyzer:3000"
    presidio_anonymizer_url: str = "http://presidio-anonymizer:3000"

    # FormA(I) — Transkript: mötesanteckningar ur en transkribering. LÅST till en
    # LOKAL modell — transkriberingar kan innehålla persondata och får inte gå till moln.
    transcript_model: str = "formai-coder"    # lokal Ollama-modell i litellm/config.yaml
    # reasoning_effort för lokala modeller när anroparen inte väljer själv (gateway.resonemang_for).
    # "none" = inget resonemang (mätt 3–5 gånger snabbare, samma kvalitet). Tomt = skicka inget.
    lokalt_resonemang: str = "none"
    transcript_summary_timeout: float = 300.0   # lokal modell är långsam på långa möten

    # Eneo — granskar project.md (LLM-as-judge). Tom base_url = hoppa över AI-granskning.
    # Eneo har INGET /chat/completions (verifierat mot openapi.json, Eneo 2.0.0).
    # Granskningen körs mot en assistent ELLER en service som skapats i Eneo — sätt
    # ETT av id:na nedan. Se app/eneo.py för anropskontraktet.
    eneo_base_url: str = ""
    eneo_api_key: str = ""                 # skickas som X-API-Key (inte Bearer)
    eneo_assistant_id: str = ""            # POST /api/v1/assistants/{id}/sessions/
    eneo_service_id: str = ""               # POST /api/v1/services/{id}/run/ (kan tvinga JSON)

    # ---- Publikt API (formaapi.formai.example) — S1, PLAN_Publikt_API_FormAI.md ----------
    # Nyckellager + revisionslogg i SQLite. Tom = <projects_dir>/_api_keys.db (samma
    # volym som _reviews.json, så befintliga backuper täcker den).
    api_keys_db_path: str = ""
    # Vägprefix som API-lagret gäller för. Allt utanför prefixet passerar orört.
    # OBS: Traefik v3 matchar PathPrefix per segment — /v1 täcker inte /v1x.
    api_path_prefix: str = "/v1"
    # Standardtak vid utgivning (kan sättas högre per nyckel av admin i S2).
    # Två tak med olika svarstid: anrop/min stoppar en skenande loop på sekunder,
    # månadsbudgeten skyddar plånboken. PLAN §8.
    api_default_rate_limit_per_min: int = 60
    api_default_monthly_budget_usd: float = 20.0
    # Giltighetstid är obligatorisk (PLAN §5.5) — ingen evig nyckel ges ut.
    api_key_default_valid_days: int = 365
    # Övergångsfönster vid rotation: gammal och ny nyckel giltiga samtidigt.
    api_rotation_grace_hours: int = 24
    # Oanvänd nyckel spärras automatiskt efter så här många dagar. 0 = av.
    api_unused_revoke_days: int = 90
    # Gallring av revisionsloggen. 0 = spara (kräver ett medvetet beslut att radera).
    api_audit_retention_days: int = 365
    # IP i revisionsloggen är en personuppgift — behövs för säkerhetsspårning, men
    # ska kunna stängas av utan att resten av loggningen faller.
    api_audit_log_ip: bool = True
    # Ansökningar om API-nyckel (S2). Tom = <projects_dir>/_api_ansokningar.json
    api_applications_path: str = ""
    # LiteLLM-masternyckeln — KRÄVS för att kunna skapa virtuella gateway-nycklar vid
    # ett godkännande. Saknas den kan AI-scopes inte beviljas (fail-closed, admin får
    # ett tydligt besked i stället för en nyckel som inte fungerar).
    # Sätts som LITELLM_MASTER_KEY i compose för policy-tjänsten. Lämnar aldrig hosten.
    litellm_master_key: str = ""
    # Administrations-endpointerna (/key/generate) ligger i LiteLLM:s ROT, utan /v1.
    # Tom = härleds ur gateway_base_url genom att kapa ett avslutande /v1.
    litellm_admin_base_url: str = ""

    # Deploy-grind: kräver godkänd Eneo-granskning för att släppa igenom?
    # I piloten räcker strukturkontrollen (False). Sätt True i Fas 2 om ni vill.
    require_eneo_review: bool = False

    request_timeout: float = 60.0


settings = Settings()
