# formai-data — per-app datalager (F-41)

Internt CRUD-API som ger varje AI-byggd app ett eget, **isolerat** datalager. Appen
lagrar/läser data här (formulärsvar, dashboard-data) i stället för att koppla en egen
databas. Design: `Funktionsgap_byggverkstad.md` 8.1.

- **Lagring:** ett **SQLite per projekt** (`<DATA_DIR>/<project_id>.db`). En fil = en
  apps data → starkast isolering, trivial snapshot/radering.
- **Datamodell:** ett **dokumentlager** — `collections` av JSON-poster. Ingen
  schemahantering, perfekt för en no-code/AI-byggd app.
- **Internt:** lyssnar på `:8080`, exponeras inte ut mot nätet.

## Säkerhet

- **Admin-endpoints** (provisionera/radera projekt) kräver `X-Admin-Key` när
  `MASTER_KEY` är satt.
- **Dataåtkomst** kräver `X-Project-Key` (projektets nyckel) när
  `REQUIRE_PROJECT_KEY=true`. App-sandboxen (F-40) injicerar projektets nyckel, så
  en app **bara når sitt eget** datalager.

## API

| Metod & väg | Gör |
|-------------|-----|
| `GET /health` | Hälsa |
| `POST /v1/admin/projects/{pid}` *(admin)* | Skapa/hämta projektets datalager + nyckel (idempotent) |
| `DELETE /v1/admin/projects/{pid}` *(admin)* | Radera projektets hela datalager + nyckel |
| `POST /v1/{pid}/{collection}` | Skapa post (JSON-body) |
| `GET /v1/{pid}/{collection}` | Lista poster (`?limit=&offset=`) |
| `GET /v1/{pid}/{collection}/{id}` | Hämta en post |
| `PUT /v1/{pid}/{collection}/{id}` | Uppdatera en post |
| `DELETE /v1/{pid}/{collection}/{id}` | Radera en post |
| `GET /v1/{pid}/_collections` | Lista collections + antal (för dashboards) |

## Exempel

```bash
# 1) Admin provisionerar projektet (sandboxen gör detta när appen skapas):
curl -X POST localhost:8080/v1/admin/projects/min-ledighetsapp \
  -H "X-Admin-Key: $FORMAI_DATA_MASTER_KEY"
# -> {"project_id":"min-ledighetsapp","project_key":"pk_..."}

# 2) Appen sparar ett formulärsvar (med sin injicerade nyckel):
curl -X POST localhost:8080/v1/min-ledighetsapp/ansokningar \
  -H "X-Project-Key: pk_..." -H "Content-Type: application/json" \
  -d '{"namn":"Anna","från":"2026-07-01","till":"2026-07-21"}'

# 3) Dashboard läser alla svar:
curl localhost:8080/v1/min-ledighetsapp/ansokningar -H "X-Project-Key: pk_..."
```

## Kör lokalt

```bash
pip install -r requirements.txt
DATA_DIR=./data REQUIRE_PROJECT_KEY=false uvicorn app.main:app --port 8080
pytest -q   # tester i tests/
```

## Miljövariabler

- `DATA_DIR` (default `/data`) — montera `appdata`-volymen hit.
- `MASTER_KEY` — admin-nyckel (sätts från `FORMAI_DATA_MASTER_KEY` i compose).
- `REQUIRE_PROJECT_KEY` (default `true`) — kräv projektnyckel för dataåtkomst.

## Status & nästa steg

- ✅ Datalager (SQLite/projekt), CRUD, collections, projektnycklar, radering.
- ⏳ Kopplas till **app-sandboxen (F-40)**: sandboxen provisionerar projektet och
  injicerar `X-Project-Key` i den byggda appen.
- ⏳ Fas 2: ev. byte till `postgres-apps` (schema/projekt) om skala/samtidighet kräver.
