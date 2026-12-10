# app-sandbox (F-40) — kör, sparar och delar byggda appar

Tar en app som en medarbetare byggt i byggverkstaden, **publicerar** den på en egen
intern adress (`/app/<projekt-id>/`), **sparar** den (överlever omstart) och **knyter
ihop den med formai-data** (F-41) så att appen kan lagra/läsa sina egna data. Design:
`Funktionsgap_byggverkstad.md` (F-40).

## Vad som är implementerat

- **Publicering + provisionering:** `POST /apps/{id}` registrerar appen och anropar
  formai-data för att skapa dess datalager; projektnyckeln lagras **serverside**.
- **Statisk servering:** den byggda appen (SPA) serveras från
  `<apps_dir>/<projekt-id>/dist/` på `/app/<projekt-id>/` (SPA-fallback till
  `index.html`). Filerna ligger på `projekt`-volymen → appen överlever omstart.
- **Data-proxy:** `/app/<id>/data/*` proxas till formai-data med projektnyckeln injicerad
  **serverside** — nyckeln når aldrig webbläsaren, och en app når bara sitt eget data.
- **Livscykel:** `POST /apps/_sweep` arkiverar appar som inte setts på `IDLE_TTL_HOURS`;
  åtkomst **auto-återupptar** en arkiverad app. Appens kod/data raderas inte vid arkivering.

## Vad som återstår (hårdning)

- Att köra **AI-genererad serverkod** i egna isolerade containrar (non-root, eget
  `app-net` utan egress) — det kräver en container-runtime och är nästa steg. Den
  statiska SPA-modellen ovan är den **säkra pilot-vägen** tills dess: ingen
  serverside-exekvering av otrodd kod, data scopad per projekt, nyckel serverside.

## API (urval)

| Metod & väg | Gör |
|-------------|-----|
| `POST /apps/{id}` *(admin)* | Publicera app + provisionera datalager → `{url}` |
| `GET /apps` *(admin)* | Lista appar + status |
| `POST /apps/{id}/archive` · `/resume` *(admin)* | Pausa/återuppta |
| `PUT /apps/{id}/title` *(ägare/admin)* | Byt namn i Mina appar. Rör bara namnet; ett bygge skriver inte över ett namn som redan finns |
| `DELETE /apps/{id}` *(admin)* | Avregistrera app |
| `POST /maintenance/sweep` *(admin)* | Arkivera inaktiva (TTL) |
| `GET /app/{id}/...` | Serverar den byggda appen |
| `* /app/{id}/data/...` | Proxar till formai-data (nyckel serverside) |

## Miljövariabler

- `APPS_DIR` (default `/apps`) — montera `projekt`-volymen hit.
- `FORMAI_DATA_URL` (default `http://formai-data:8080`), `FORMAI_DATA_MASTER_KEY` — för provisionering/proxy.
- `MASTER_KEY` — admin-nyckel för `/apps`-endpoints.
- `IDLE_TTL_HOURS` (default `2`).

## Kör lokalt / test

```bash
pip install -r requirements.txt
pytest -q   # registret testas isolerat
```
