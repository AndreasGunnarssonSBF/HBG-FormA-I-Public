# Installera FormA(I)

Räkna med en halv dag första gången, varav det mesta är att vänta på images och modell.
Gör stegen i ordning. `install.sh` gör det tekniska; det som kräver beslut står i
[BESLUT.md](BESLUT.md) och ska vara klart **innan** användare släpps in (inte innan ni provar).

## 1. Det här behöver ni

**Server** (riktvärden för en pilot med några hundra användare):

| | Minst | Bra |
|---|---|---|
| OS | Linux med Docker Engine 24+ och Compose 2.24+ (Ubuntu 22.04/24.04 är provat) | |
| CPU / RAM | 8 vCPU / 32 GB | 16 vCPU / 64 GB |
| Disk | 200 GB SSD | 500 GB SSD (modeller, byggen, säkerhetskopior) |
| GPU | – (provläge på CPU, se nedan) | NVIDIA med 24 GB VRAM (t.ex. L4) eller mer, drivrutin + NVIDIA Container Toolkit |

Utan GPU startar FormA(I) i **provläge**: en liten modell på CPU. Det räcker för att prova och
för att visa, inte för drift – personuppgifter och intern information får bara gå till den
lokala modellen, så den måste orka. I provläget fungerar inloggningen, chatten och hela
byggkedjan, men den lilla modellen skriver sällan appkod som går att bygga (prövat med
`qwen3:4b` och `qwen2.5-coder:7b`), och ett bygge tar 5–20 minuter. Appbyggen kräver GPU-läget.

Ett mindre GPU-kort fungerar men går långsammare: med 12 GB VRAM (RTX 3060) lägger ollama drygt
hälften av standardmodellen på CPU (`docker compose exec ollama ollama ps` visar fördelningen).
Appbyggena går ändå hela vägen (provat från grunden 2026-12-04), men en app tar omkring tio
minuter att generera och bygga. För drift med flera samtidiga användare: 24 GB eller mer.

**Nätverk:**
- In: 80 och 443 (eller ingenting, om en tunnel som Cloudflare Tunnel ansluter utifrån).
- Ut: Docker-registren, Ollamas modellregister (vid installation), npm-registret (byggena går ut
  via `npm-proxy`, som bara släpper npm), er inloggningsleverantör, och – om ni slår på dem –
  molnmodellernas API:er.

**En domän** ni styr DNS för, t.ex. `ai.kommun.se`. FormA(I) använder underdomäner:

| Adress | Vad |
|---|---|
| `forma.<domän>` | huvudgränssnittet |
| `skapa.<domän>` | byggvyn |
| `utbildning.<domän>` | utbildningen och spärren |
| `fix.<domän>` | felfixaren (bara administratörer) |
| `formaapi.<domän>` | det publika API:t (nyckelstyrt, ingen inloggningssida) |
| `<etikett>-app.<domän>` | varje publicerad app i sitt eget ursprung |

Därför behövs en **wildcard**-post (`*.<domän>`) i DNS och ett wildcard-certifikat.

**TLS**, ett av två lägen:
- `egen` – Traefik avslutar TLS med ert certifikat för `*.<domän>`. Lägg det i
  `certifikat/fullchain.pem` och `certifikat/privkey.pem` (se [certifikat/README.md](certifikat/README.md)).
- `proxy` – en tunnel eller lastbalanserare framför servern avslutar TLS och skickar vidare
  till port 80. Då ska servern inte nås direkt utifrån.

**Inloggning (OIDC).** FormA(I) startar aldrig utan inloggning. Registrera en app hos er
leverantör:
- *Entra ID:* App registrations → New. Plattform *Web*. Omdirigerings-URI:er:
  `https://forma.<domän>/oauth2/callback`, `https://skapa.<domän>/oauth2/callback`,
  `https://utbildning.<domän>/oauth2/callback`, `https://fix.<domän>/oauth2/callback`.
  Skapa en klienthemlighet. Notera tenant-id, klient-id och hemligheten. Inga extra
  API-behörigheter behövs (`openid profile email`).
- *Annan leverantör* (Keycloak, Google, Okta …): samma omdirigerings-URI:er, och notera
  issuer-URL:en. E-postadressen måste finnas i claimet `email`.

Bara konton med e-post i de domäner ni anger (`FORMAI_MEJLDOMANER`) släpps in.

## 2. Hämta koden

```bash
sudo mkdir -p /opt/formai && sudo chown "$USER" /opt/formai
git clone <det här repot> /opt/formai && cd /opt/formai
```

`/opt/formai` är standard. Väljer ni en annan katalog fungerar det, men cron-förslaget
(`crontab.forslag`) sätter då sökvägarna åt er.

## 3. Kör installationen

```bash
./install.sh
```

Skriptet:
1. kontrollerar Docker, Compose och GPU,
2. skapar `.env` och frågar efter domän, organisationens namn och ort, mejldomäner,
   administratörer och inloggningen,
3. slumpar alla interna hemligheter (de hittas aldrig på och lämnar aldrig servern),
4. väljer compose-filer efter TLS-läge och GPU och skriver `COMPOSE_FILE` i `.env` – efter det
   räcker `docker compose …` utan `-f`,
5. skriver in domänen i konfigurationen som inte läser `.env` (inloggningsproxyn, nginx),
6. bygger och startar, hämtar den lokala modellen, registrerar byggvägens nyckel i gatewayen,
7. kör `./verifiera.sh`.

Utan frågor (för automatisering): sätt variablerna i miljön och kör
`FORMAI_TLS=egen ./install.sh --icke-interaktiv`. `./install.sh --utan-start` skriver bara
konfigurationen. Skriptet kan köras om; värden som redan finns i `.env` behålls.

## 4. DNS och kontroll

Peka `*.<domän>` (och de namngivna adresserna, om er DNS kräver det) mot servern eller tunneln.
Öppna `https://forma.<domän>`: ni ska skickas till inloggningen och sedan till utbildningen.

```bash
./verifiera.sh          # tjänsterna, modellen och att inget svarar utan inloggning
./verifiera.sh --bygg   # dessutom ett helt app-bygge
```

## 5. Före första användaren

- Gå igenom [BESLUT.md](BESLUT.md): klassning, molnmodeller, gallring, roller – och **byt
  utbildningen, förbindelsen och kunskapstestet** mot texter er jurist har godkänt.
- Logotyp och färger: [config/profil/README.md](config/profil/README.md).
- Lägg in cron (vakter, gallring, säkerhetskopia, byggnätets brandvägg): se [DRIFT.md](DRIFT.md).
- E-post (larm från vakterna och felfixaren): `FIXER_SMTP_*` och `INTEGRITY_MAIL_TO` i `.env`.

## Valfria delar

| Del | Hur |
|---|---|
| Molnmodeller (bara öppen information) | `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` i `.env`, beslut i BESLUT.md |
| Mötesboten `lyssna` | `FORMAI_LYSSNA=ja ./install.sh` (Teams, kräver egen app-registrering) |
| Flödesbygge (n8n) | profilen `n8n`: `docker compose --profile n8n up -d` |
| SharePoint / intranät som kunskapskälla | `SHAREPOINT_LIVE`, `SP_GRAPH_*`, `INTRANET_BASE_URL` i `.env` |

## Vanliga problem

| Symptom | Orsak |
|---|---|
| Inloggningen loopar | `COMPOSE_FILE` saknar sso-filen sist, eller omdirigerings-URI:n stämmer inte med adressen |
| `ollama` startar inte | ingen GPU men CPU-filen saknas i `COMPOSE_FILE` – kör `./install.sh` igen |
| Byggen hänger på `npm ci` | servern når inte npm-registret (brandvägg ut) |
| 404 på en app-adress | wildcard saknas i DNS eller certifikatet |
| Modellen svarar långsamt | provläget på CPU, eller modellen får inte plats i VRAM (`docker compose exec ollama ollama ps`) |
| "OIDC_ISSUER_URL saknas" | `.env` saknar inloggningen – kör `./install.sh` |
