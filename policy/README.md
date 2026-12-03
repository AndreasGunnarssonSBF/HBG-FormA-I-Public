# Policy-tjänst (FastAPI + MCP)

Tvingar fram `project.md`, kör Eneo-granskning, och kopplar bildgenerering till
prompten. Exponerar verktygen både som **MCP** (för bolt.diy som MCP-klient) och
som **REST** (för deploy-pipeline och test).

## Verktyg (MCP) / endpoints (REST)

| Verktyg (MCP)            | REST                         | Gör |
|--------------------------|------------------------------|-----|
| `get_project_md_template`| —                            | Returnerar en mall med obligatoriska rubriker |
| `write_project_md`       | `POST /project-md`           | Skriver project.md + strukturkontroll |
| `request_deploy`         | `POST /deploy-gate/{id}`     | Deploy-grind: kräver komplett project.md (+ ev. Eneo) |
| `generate_image`         | `POST /images`               | Skapar bild via gatewayen, med innehållssäkerhet |
| `set_data_classification`| `POST /classification/{id}`  | **AI:n** sätter projektets dataklass (aldrig användaren) |
| `get_allowed_models`     | `POST /classification/decide`| Tillåtna modeller för en klass (klassningsstyrt modellval) |
| `list_templates`         | `GET /templates`             | Listar pilotmallar (var och en med förifylld dataklass) |
| `create_project_from_template` | `POST /templates/{id}/instantiate/{pid}` | Skapar project.md från mall |

`project.md` kräver rubrikerna: **Syfte, Datahantering, Beroenden, Köra lokalt,
Ändringslogg**. "Datahantering" är obligatorisk med flit — den knyter bygget till
dataklassningen.

## Auto-klassning (F-11) — flöde och ansvar

**Användaren klassar aldrig manuellt.** AI:n (bolt.diy som MCP-klient) sätter klassen
via `set_data_classification`; policy-tjänsten styr och håller det säkert. AI:n gör så
mycket som möjligt och **flaggar bara undantagen** för plattformsteamet. Flödet (jfr Kravspec 3.2.1):

1. **AI:n sätter klassen** — från mallens förifyllda klass, annars av beskrivningen,
   annars säker default (`standard_klass: intern`, `standard_modell: formai-coder` i
   `config/klassning.yaml`).
2. **Asymmetrisk riktningsregel:** mot *mer* känsligt sker autonomt; mot *mindre*
   känsligt (öppnar moln) krävs att inga personuppgifts-signaler finns, annars en enda
   klarspråksfråga eller kvar på säker nivå.
3. **Fail-closed:** okänt/osäkert → endast `formai-coder` (lokalt).
4. **Granskningsflagga:** personuppgift/känslig, framtvingad fråga, eller datainsamlande
   app som blir öppen/intern → `Granskning: behövs` i `project.md` + audit-logg.
5. **Backstop (Fas 2):** PII-grind i gatewayen gäller oavsett etikett.

**Vad koden gör idag vs. vad som ska byggas:**

| Del | Status | Var |
|-----|--------|-----|
| Sätt/läs klass robust (skydd mot "inga personuppgifter") | ✅ finns | `classification.py`: `set_/extract_classification` |
| Klass → tillåtna modeller, default `formai-coder` | ✅ finns | `classification.py`: `decide_model`, `config/klassning.yaml` |
| Mallar med förifylld klass | ✅ finns | `templates.py`, `config/mallar/` |
| **Signal-detektion + asymmetrisk auto-klassning** | ✅ byggt | `classification.py`: `detect_signals`, `auto_classify` |
| **Granskningsflagga + admin-sida (godkänn/rata m. kommentar)** | ✅ byggt | `reviews.py`, `admin.py` (`/admin`), `/reviews*`-endpoints |
| **MCP-verktyg `auto_classify`** (bolt.diy anropar direkt) | ✅ byggt | `mcp_server.py` |
| **`Granskning: behövs`-rad i project.md** (utöver review-posten) | ⏳ valfritt | `project_md.py` (review-posten är primär) |
| **PII-grind (Presidio, backstop)** | ⏳ Fas 2 | `litellm/config.yaml` (guardrails-block) |

## Struktur

```
policy/
├── Dockerfile
├── requirements.txt
├── app/
│   ├── config.py          # env-inställningar (inkl. config_dir)
│   ├── main.py            # FastAPI + monterar MCP
│   ├── mcp_server.py      # FastMCP: project.md-, klassnings- & mall-verktyg
│   ├── project_md.py      # mall, lagring, strukturvalidering
│   ├── classification.py  # dataklass -> tillåtna modeller (F-11/F-12), fail-closed
│   ├── templates.py       # pilotmallar med förifylld dataklass (F-06)
│   ├── eneo.py            # Eneo-granskare (LLM-as-judge)
│   ├── gateway.py         # bildgenerering via LiteLLM
│   └── safety.py          # innehållssäkerhet för bildprompter (backstop)
└── tests/
    └── test_project_md.py
```

## Kör lokalt

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
# Health: curl localhost:8000/health
# Test:   pytest -q
```

I Docker bygger `docker-compose.yml` tjänsten via `build: ./policy` och kör den
internt på `:8000` (ingen port ut). bolt.diy når MCP på `http://policy:8000/mcp`.

## Publikt API (S1 + S2) — nycklar som bara admin kan bevilja

Dörren in för externa program (`formaapi.formai.example` från S3). Monterad i `main.py` via
`install_api_layer(app)` + routrarna `api_keys` och `api_v1`.

| Modul | Ansvar |
|---|---|
| `api_keys.py` | Ger ut nycklar (`issue_key` — enda vägen till en ny nyckel, nås bara från ett admin-godkännande), slår upp (`verify`), spärrar, roterar, sveper. `sha256`-hash, aldrig klartext. |
| `api_auth.py` | Grinden: `require_scope("ai:chat")` som FastAPI-beroende, felformat, revisionslogg-middleware. |
| `api_audit.py` | En rad per anrop — metadata, aldrig innehåll. Gallring. |
| `ratelimit.py` | Anrop/min per nyckel (glidande fönster i minnet). |
| `api_docs.py` | **En källa** för vad varje behörighet ger/inte ger. Läses av admin-sidan OCH ansökningsformuläret. |
| `api_applications.py` | Ansökningskön (JSON, som `reviews.py`). Underlag — aldrig fullmakt. |
| `litellm_admin.py` | Skapar/tar bort virtuella gateway-nycklar (`/key/generate`). Kräver `LITELLM_MASTER_KEY`. |
| `api_proxy.py` | `/v1/ai/*` → gateway med konsumentens virtuella nyckel. Modellgrind, PII-guardrail, kostnad, SSE. |
| `api_keys_page.py` | Admin-sidan `/admin/api-nycklar` + formuläret `/api/ansok`. |
| `routers/api_keys.py` | Ansökan, beslut, utfärdande, spärr, rotation, svep, händelser. |
| `routers/api_v1.py` | Publika ytan: chat, embeddings, bild, klassning, register, behov, matchning + `/v1/openapi.json`. |
| `api_openapi.py` | OpenAPI-schema över **bara** `/v1`, med scope per väg. Maskinvägen in för en konsuments AI. |
| `api_portal_page.py` | Utvecklarportalen `/api/portal` (SSO): kom igång på fem minuter, kodexempel, gränser. |

Nyckelns klass styr modellvalet via `classification.decide_model` — samma källa som resten
av plattformen, ingen egen kopia av modellistan.

Fullständig dokumentation: `../DOC_API_nyckellager_S1.md` (motorn),
`../DOC_API_S2_godkannande.md` (godkännande + yta), `../PLAN_Publikt_API_FormAI.md` (plan),
`../GUIDE_admin_funktioner.md` §8 (för admin som ska godkänna).

```bash
python -m pytest tests/test_api_*.py -q          # 177 tester för API-spåret
```

## Miljövariabler (sätt i .env / compose)

- `GATEWAY_BASE_URL` (default `http://litellm:4000/v1`), `GATEWAY_API_KEY`, `IMAGE_MODEL` (`formai-image`)
- `ENEO_BASE_URL`, `ENEO_API_KEY`, `ENEO_REVIEW_PATH`, `ENEO_REVIEW_MODEL`
- `REQUIRE_ENEO_REVIEW` (default `false` i piloten)
- `PROJECTS_DIR` (default `/app/projekt` — montera samma volym som bolt.diy)
- Publikt API (S1): `API_KEYS_DB_PATH`, `API_PATH_PREFIX` (`/v1`),
  `API_DEFAULT_RATE_LIMIT_PER_MIN` (60), `API_DEFAULT_MONTHLY_BUDGET_USD` (20),
  `API_KEY_DEFAULT_VALID_DAYS` (365), `API_ROTATION_GRACE_HOURS` (24),
  `API_UNUSED_REVOKE_DAYS` (90), `API_AUDIT_RETENTION_DAYS` (365),
  `API_AUDIT_LOG_IP` (true) — alla har säkra defaults, inget måste sättas
- Publikt API (S2): **`LITELLM_MASTER_KEY`** (krävs för att kunna bevilja `ai:`-behörigheter
  — utan den nekas de med tydligt besked), `API_APPLICATIONS_PATH`,
  `LITELLM_ADMIN_BASE_URL` (tom = härleds ur `GATEWAY_BASE_URL` minus `/v1`)

## Att bekräfta innan drift (medvetet lämnat som skelett)

- **MCP-transport:** monteringen `mcp.sse_app()` kan heta annorlunda i din
  mcp-SDK-version (t.ex. `streamable_http_app()`). Faller den, kör MCP separat:
  `python -m app.mcp_server`. Affärslogiken och REST-lagret påverkas inte.
- **Eneo-API:** endpoint/format i `eneo.py` är ett antagande (X-API-Key +
  chat/completions) — bekräfta mot er Eneo-deploy.
- **Innehållssäkerhet:** `safety.py` är ett *backstop*, inte ett fullgott skydd.
  Det riktiga skyddet ska komma från moln-bildleverantörens säkerhetsfilter och
  en dedikerad moderationsmodell (koppla in vid MODERATION i `safety.py`).
  Sätt aldrig bildverktyget i skarp drift enbart på backstoppet.
