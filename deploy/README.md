# Drift-utkast (`deploy/`)

Förberedande konfiguration för driftsättningen på servern. Allt här är
**utkast** som ska färdigställas med riktiga värden på servern — se
`Runbook_driftleverantören_driftsattning.md` för den fullständiga proceduren.

> Inget i denna mapp innehåller hemligheter. Hemligheter sätts i `.env` på servern
> (aldrig incheckat — se `.gitignore`).

## Driftsätt med skriptet – alltid

```bash
bash scripts/deploy.sh <tjänst> [<tjänst> …]     # i /opt/formai
bash scripts/deploy.sh --torr <tjänst>           # visa kommandona utan att köra dem
```

Skriptet kör `git pull --ff-only`, bygger och kör `up -d --no-deps` med alla sex compose-filer i
rätt ordning (**`deploy/sso/compose.sso.yml` sist**), och jämför sedan containrarnas
`traefik.*`-etiketter med `docker compose … config`. Avviker `forma-ui-prod`:s middlewares
stannar det med slutkod 10 – utan automatisk återställning. Skäl: label-listor ersätts av den
sista filen som definierar dem; fel ordning gav 2026-12-03 en forma utan inloggning i 38 s (LOGG #222).
Kommandona längre ned i den här filen är historik från uppstarten.

## Innehåll

- **`sso/oauth2-proxy.cfg`** — oauth2-proxy mot Entra ID (Azure AD) för SSO (F-20).
- **`sso/compose.sso.yml`** — overlay som startar oauth2-proxy och skyddar `bolt`
  med en Traefik forward-auth-middleware.
- **`cloudflared/config.yml`** — Cloudflare Tunnel-config (extern åtkomst utan
  öppna portar; motsvarar runbookens Steg 12).

## Aktivera SSO (när Entra-appen finns)

1. Registrera en app i Entra ID (Azure Portal > App registrations).
   - Redirect URI: `https://forma.formai.example/oauth2/callback`
   - Notera **tenant-ID**, **client-ID** och skapa en **client-secret**.
2. Fyll i SSO-variablerna i `.env` (se nedan).
3. Starta med overlay:n:
   ```bash
   docker compose -f docker-compose.yml -f deploy/sso/compose.sso.yml up -d
   ```
4. Verifiera att `https://forma.formai.example` kräver inloggning mot organisationens konto.

## Aktivera Cloudflare-tunnel

> **✅ Förberett 2026-06-11:** tunneln `formai`
> (id `<tunnelns-id>`) är redan skapad via API med
> ingress `forma.formai.example` → `http://localhost:80` och DNS-post. På servern
> återstår endast `sudo cloudflared service install <TUNNEL_TOKEN>`
> (token hämtas i Cloudflare-dashboarden: Zero Trust → Networks → Tunnels).

Se runbookens Steg 12. `cloudflared/config.yml` behövs bara om ni byter till en
lokalt hanterad tunnel (reservalternativ).

## FormA(I):s API (F-45)

Plattformen kan användas via API, som Eneos API. Traefik routar
`https://forma.formai.example/api/` → LiteLLM-gatewayen (OpenAI-kompatibelt):

```bash
curl https://forma.formai.example/api/v1/chat/completions \
  -H "Authorization: Bearer <VIRTUELL-NYCKEL>" \
  -H "Content-Type: application/json" \
  -d '{"model":"formai-coder","messages":[{"role":"user","content":"Hej"}]}'
```

- **Autentisering:** virtuella LiteLLM-nycklar (inte SSO — maskin-till-maskin).
- **En nyckel per konsument/system** skapas via `/key/generate` (runbook Steg 11b)
  med tillåtna modeller + budget. Känsliga integrationer: endast `formai-coder`.
- Trafiken går genom Cloudflare-tunneln — fortfarande inga öppna portar.

## App-delning (F-43)

Apps-routern har grinden `app-access` (efter `sso`) som upprätthåller
delningsmodellen: ägare + av admin godkända delningar. Admin-flödet:
`GET /shares` (väntande) → `POST /shares/<id>/approve|deny` mot app-sandbox
(med `X-Admin-Key`).

## Utbildningsgrind (egen adress)

Utbildningen ligger på en **egen adress**, `utbildning.formai.example`, och låser upp
FormA(I) automatiskt. Forward-auth-grinden `training-gate` (→ `http://training:8000/gate`)
kedjas på **båda** forma-ui-routrarna (forma *och* skapa — annars kan utbildningen
kringgås via skapa-hosten) **efter** `sso`/`sso-headers`:

```
sso@docker → sso-headers@docker → training-gate@docker
```

Ordningen är inte valfri: `training-gate` läser identiteten som `sso-headers`
sätter. Ligger den före ser grinden ingen användare och skickar alla till
utbildningen.

Access ges bara till den som **klarat byggarspårets kunskapstest** (minst 80 %
rätt + alla kritiska frågor rätt) → 204 (släpps in). Annars 303 till utbildningen
(fail-closed). Avklarandet gäller i `VALID_DAYS` dagar (default 365).

**Att göra inför drift:**
- Lägg upp DNS/CNAME för `utbildning.formai.example` och en ingress i Cloudflare-tunneln
  (samma mönster som `forma.formai.example` → `http://localhost:80`).
- Registrera `https://utbildning.formai.example/oauth2/callback` som redirect-URI i
  Entra-appen (utöver forma-callbacken) så att SSO fungerar på utbildnings-hosten.
- Sätt `TRAINING_GATE_EXEMPT` i `.env` (kommaseparerade mejladresser) **innan**
  grinden slås på — annars låser den som driftsätter ut sig själv. Ta bort
  undantagen när utbildningen är genomförd.
- Inga andra nya hemligheter krävs.

## Hemligheter som ska sättas i `.env` på servern

Kopiera `env.example` till `.env` och fyll i. Sammanfattning:

| Variabel | Krävs i Fas 1 | Beskrivning |
|----------|---------------|-------------|
| `POSTGRES_PASSWORD` | Ja | Lösenord för PostgreSQL. |
| `DATABASE_URL` | Ja | Anslutning för litellm + policy (samma lösenord som ovan). |
| `LITELLM_MASTER_KEY` | Ja | Master-nyckel för gatewayen. |
| `BOLT_VIRTUAL_KEY` | Ja | Virtuell nyckel som bolt + policy (bild) använder mot gatewayen. |
| `AZURE_API_BASE` / `AZURE_API_KEY` / `AZURE_API_VERSION` | Nej* | Azure OpenAI (EU) — chatt + bild + Claude/frontier (via Foundry). `api_version` krävs. |
| `ENEO_BASE_URL` / `ENEO_API_KEY` | Nej | Eneo-granskning; tom = endast strukturkontroll. |
| `ENTRA_TENANT_ID` | Nej** | Entra tenant-GUID (SSO). |
| `OAUTH2_PROXY_CLIENT_ID` | Nej** | Entra app client-ID (SSO). |
| `OAUTH2_PROXY_CLIENT_SECRET` | Nej** | Entra app client-secret (SSO). |
| `OAUTH2_PROXY_COOKIE_SECRET` | Nej** | 32-byte base64 (genereras, se `env.example`). |

\* Krävs först när moln-/bildmodeller ska användas.
\** Krävs först när SSO aktiveras (F-20).

> **Status:** samtliga filer här är UTKAST och kräver verifiering mot er
> Entra-app respektive Cloudflare-zon innan drift.
