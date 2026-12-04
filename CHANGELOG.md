# Ändringar

Varje version som publiceras här får en post: vad som är nytt, vad som ändrats, vad den som
uppdaterar måste göra. Säkerhetsrättningar märks **Säkerhet**.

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
