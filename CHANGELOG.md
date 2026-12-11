# Ändringar

Varje version som publiceras här får en post: vad som är nytt, vad som ändrats, vad den som
uppdaterar måste göra. Säkerhetsrättningar märks **Säkerhet**.

## 1.0.7 – identitet, behörighet och skydd mot skadliga paket

- **Säkerhet – identiteten kommer bara från inloggningen:** felfixaren, automationsgrinden, bildkostnaden
  och appars AI-kostnad läste på några ställen identiteten ur en header som anroparen själv kunde sätta.
  Nu används bara `X-Auth-Request-Email` från oauth2-proxy. Ändrat i `agent-fixer/app/main.py`,
  `policy/app/routers/automation.py`, `policy/app/routers/core.py` och `app-sandbox/app/routers/runtime.py`.
- **Säkerhet – en ny app får den inloggade som ägare,** inte `owner_email` ur anropet. Tidigare gick det
  att skapa en app i någon annans namn (`app-sandbox/app/routers/manage.py`).
- **Säkerhet – felfixarens ärenden:** `GET /report/{id}` visar ärendet bara för anmälaren, de som ärendet
  gäller, administratörer och automatiska ärenden, och bilagornas sökvägar lämnas inte ut.
- **Säkerhet – skydd mot skadliga och påhittade npm-paket i bygget:** paketnamn som liknar ett känt paket
  byts mot det riktiga, paket utanför tillåtlistan som är yngre än 90 dagar stoppas, npm-alias och
  optional-, peer-, overrides- och workspaces-fälten kontrolleras, låsfilens paketadresser prövas och
  byggboxen installerar bara versioner som är minst 7 dagar gamla (karenstid). Förkontrollen görs på
  samma kopia som byggs, så koden kan inte bytas mellan kontroll och bygge.
- **Härdning:** n8n körs med communitynoder avstängda (`N8N_COMMUNITY_PACKAGES_ENABLED=false`).
- **Nytt, av som standard – hjälp för den lokala kodmodellen** (app-sandbox): byggrecept per apptyp,
  en lokal kodkontroll och en språkkontroll av appens text, med flera. Inget lämnar servern. I vårt prov
  gav `LOKAL_RECEPT=true` och `LOKAL_KODKOLL=true` fler appar som byggdes på första försöket och högre
  kodbetyg. Se `env.example` (avsnittet om den lokala kodmodellen). app-sandbox-imagen får ordlistorna
  `hunspell-sv` och `hunspell-en-us`.
- **Uppdatera:** hämta versionen och bygg om `app-sandbox`, `policy`, `agent-fixer` och byggboxen
  (`docker compose up -d --build app-sandbox policy agent-fixer` med era compose-filer och
  `docker build -t forma-buildbox:local build-runner/buildbox`). Befintliga appar påverkas inte.

## 1.0.6 – symboliska länkar i bygget

- **Säkerhet:** app-sandbox följer inte längre symboliska länkar ur bygget. Appens egen kod körs
  i byggboxen och kunde lägga en länk i `dist/` som pekade på något i app-sandbox, till exempel
  andra appars data eller tjänstens miljövariabler. När bygget kopierades till utkastet
  följdes länken och innehållet serverades som en fil i appen. Nu tas länkarna bort direkt när
  bygget är klart, kopiorna till utkast och versionshistorik följer aldrig en länk, och
  serveringen lämnar aldrig ut en fil utanför appens katalog. Ändrat i `app-sandbox/app/builder.py`,
  `utkast.py`, `versions.py` och `routers/runtime.py`; test i `app-sandbox/tests/test_symlankar.py`.
- **Uppdatera:** hämta versionen och bygg om app-sandbox (`docker compose up -d --build app-sandbox`
  med era compose-filer). Inget annat behöver göras; befintliga appar påverkas inte.

## 1.0.5 – länk till FormA(I)-kortet

- `README.md`: länken till Dela Digitalt går nu till kortet om FormA(I) (4205) i stället för
  det tidigare kortet om vibekodning. Ingen ändring i koden.

## 1.0.4 – kontaktväg

- `README.md`: frågor och förslag tas emot på Dela Digitalt och som GitHub Issues. Ingen
  ändring i koden; den som redan har installerat behöver inte göra något.

## 1.0.3 – nyheter från kodbasen

- **Inga åtaganden:** koden delas i befintligt skick under EUPL-1.2, utan support, utan garanti
  för underhåll eller uppdateringar och utan ansvar för driften hos er (artikel 7–8 i EUPL). Se
  avsnittet i `README.md`. `SECURITY.md` lovar inte längre någon svarstid.
- **Säkerhet:** två sårbara npm-beroenden i `forma-ui` är uppgraderade, båda via exceljs:
  `unzipper` 0.10.14 → 0.12.4 (hög, GHSA-2756-j7rr-9464, Zip Slip) och `glob` 7.2.3 → 14.0.9
  (medel, GHSA-c6wh-w8c3-cv3g, absolut ignore-mönster förbigås). De sitter som overrides i
  `forma-ui/package.json`. Gränssnittet körde aldrig koden i webbläsaren, eftersom exceljs
  färdiga webbläsarbygge används, men låsfilen gjorde att de installerades. `npm audit` ger 0.
- **Säkerhet:** importerad kod klassas efter källkodens personfält. "Lägg in den som den är"
  kunde tidigare ge en öppen app trots e-postfält till handläggare. Nu läser app-sandbox
  personfälten ur koden, och policy ger dem minst klassen personuppgift.
- Mina appar: ägaren eller en admin kan byta namn på en app. Ett nytt bygge skriver inte över
  namnet.
- Ny exakt mall, Planner-förberedaren: gör om ett Excel-ark till en importfil för Planner
  (klass personuppgift). Exakta mallar får nu ha en annan klass än öppen och startar då i rätt spår.
- Gränssnittet säger "Logga in igen" när inloggningen har gått ut, i stället för "Kunde inte nå
  servern".
- `scripts/deploy.sh` driftsätter med compose-filerna i rätt ordning och kontrollerar Traefik-
  etiketterna efter `up`. Felfixaren driftsätter genom det.
- Ollama 0.40.17 → 0.40.21 (krävs för nyare modeller).

Inget att göra vid uppdatering utöver det vanliga (`git pull`, `./install.sh`, `./verifiera.sh
--bygg`, se `DRIFT.md`). Ollama-imagen hämtas på nytt.

## 1.0.2 – provinstallation i GPU-läget

Hela paketet installerat från grunden i GPU-läget (NVIDIA RTX 3060, 12 GB, standardmodellen
`qwen3.8:27b`) och kontrollerat med `verifiera.sh --bygg`: appbyggena i båda spåren går hela vägen.

- `install.sh` väntar (högst 30 min) på att alla tjänster blir friska innan kontrollen körs.
  Första starten hämtar modeller – embeddings ensam ~2 GB – och kontrollen felade tidigare på
  en tjänst som bara laddade ner.
- E2E-sviten (`scripts/e2e_suite.py`, körs av `verifiera.sh --bygg`) skickade identiteten i
  Cloudflare Access-huvudet, som plattformen inte läser längre, och appens data-, fil- och
  AI-anrop helt utan identitet. Den använder nu samma huvud som inloggningen sätter, och
  kontrollerar i stället att Cloudflare-huvudet ensamt **inte** ger någon identitet.
- `INSTALLATION.md`: vad ett kort med mindre än 24 GB VRAM räcker till.

Inget att göra vid uppdatering utöver det vanliga.

## 1.0.1 – rättningar efter en provinstallation från grunden

Hela paketet installerat med `install.sh` på en ren Docker-värd utan GPU (provläget på CPU,
`qwen3:4b`) och kontrollerat med `verifiera.sh`.

- Felfixaren (`agent-fixer`) startade inte på en ny installation: dess datavolym blev root-ägd.
  Imagen skapar nu `/data` med rätt ägare.
- Felfixaren monterade alltid `/opt/formai`. Katalogen är nu `FORMAI_REPO_DIR`, som `install.sh`
  sätter till installationskatalogen.
- Policy, utbildningen och talet till text kunde inte skriva i sina nya datavolymer.
  `install.sh` sätter nu volymernas ägare (projekt-roten som i drift: `root:1000`, sticky-bit).
- App-byggen på CPU föll på "Modelltjänsten svarade inte i tid": modellen behöver minuter för
  att läsa in byggprompten. Utan GPU väntar bygget och gatewayen nu upp till 20 minuter
  (`FORMAI_MAX_STALL_SECS`, `stream_timeout`). Med GPU är det som förut.
- Byte av lokal modell (`FORMAI_LOKAL_MODELL`) slog inte igenom när `install.sh` kördes igen:
  gatewayen läser sin konfiguration bara vid start. `install.sh` startar nu om den.
- `verifiera.sh` larmar nu också för tjänster som startar om i en slinga och för volymer som
  inte går att skriva i. Modellprovet klarar modeller som resonerar innan de svarar, och
  `--bygg` räknas som godkänt bara när alla delprov går igenom. I provläget utan GPU visar
  `--bygg` att kedjan fungerar, men små modeller skriver sällan byggbar kod – appbyggen kräver
  GPU-läget (står nu i `INSTALLATION.md`).
- `TREDJEPART.md`: typsnitten (Roboto, OFL-1.1) har lagts till.

**Att göra vid uppdatering från 1.0.0:** dra in koden och kör `./install.sh` igen (den behåller
er `.env`). Startade felfixaren inte hos er: `docker compose rm -sf agent-fixer`,
`docker volume rm <projekt>_felfixare-data` och kör `./install.sh` igen.

## 1.0.0 – första versionen för andra kommuner

Första publiceringen som öppen källkod (EUPL-1.2).

- `install.sh`: installation med frågor eller helt automatiskt, slumpade interna hemligheter,
  TLS med eget certifikat eller bakom proxy/tunnel, provläge på CPU utan GPU, lokalt läge utan
  molnnycklar, förslag till cron.
- `verifiera.sh`: kontroll av tjänsterna, modellen och inloggningsspärren, och ett helt app-bygge.
- Inloggning med valfri OIDC-leverantör (Entra ID som förval).
- Kommunprofil: namn, ort, mejldomäner, logotyp och palett utan kodändringar.
- Dokumentation: installation, beslut, säkerhet, drift.

Utbildningen, förbindelsen och kunskapstestet är exempel som ska anpassas (se `BESLUT.md`).
