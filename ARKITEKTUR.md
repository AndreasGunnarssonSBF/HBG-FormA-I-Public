# FormA(I) — arkitektur & flöde

En översikt av hur FormA(I) hänger ihop, skriven så att både tekniker och
beställare/IT kan följa med. Installation och drift: `INSTALLATION.md`, `DRIFT.md`.
*Senast genomgången 2026-11-21 (kodgenomgången, se `GENOMGANG/01_oversikt.md` på branchen `kodgenomgang-2026-11`).*

> **Säkerhetsmodellen i en mening:** servern nås bara via Cloudflare-tunneln till Traefik.
> Människor loggar in med organisationens Entra-konto (`@kommun.example`) via oauth2-proxy. Fyra vägar
> har med flit ett annat skydd än SSO: `/app/<id>/` (appgrinden + SSO-cookien), `/gateway/v1/`
> (LiteLLM-nyckel), `formaapi …/v1` (API-nyckel) och `formaapi …/inkorg/bevakning` (Workerns
> nyckel). Identitets-headers från klienten töms först på varje router (`strip-identity`).
> Varje app byggs i en isolerad, slängbar miljö utan hemligheter.

---

## 1. Arkitektur — lager för lager

![FormA(I) arkitektur](docs/arkitektur.svg)

| Lager | Tjänst | Vad den gör |
|-------|--------|-------------|
| **Vägen in** | Användare | Medarbetare öppnar plattformen i webbläsaren med organisationens konto. |
| | Cloudflare Tunnel | Transporten in. Servern har inga öppna portar inåt. |
| | oauth2-proxy + Entra ID | Inloggningen: Traefik forward-auth mot oauth2-proxy, som autentiserar mot organisationens Entra. Domänfilter släpper bara in `@kommun.example`. Sessionerna ligger i Redis (sedan 2026-10-02). |
| | Traefik (edge) | Enda tjänsten mot internet — routar varje adress till rätt tjänst, bakom inloggningen. |
| **Plattformen** (`formai-net`) | forma-ui | Byggytan och "Mina appar": chatt, kodvy, förhandsvisning av **utkastet**, historik, delning och åtkomst. Utbildning och kunskapstest krävs först (`training-gate`, onboarding v2 sedan 2026-11-11). |
| | training | Utbildningen och spärren framför plattformen (`utbildning.<domän>`, forward-auth `/gate`). |
| | agent-fixer | AI-felfixaren (`fix.<domän>`): felanmälan → PR, auto-deploy bara med gröna spärrar (se `agent-fixer/README.md`). |
| | support-portal | Supportportalen (`support.<domän>`, bara admins) med driftläget och `/skarm`. |
| | lyssna | Mötesboten för Teams. Ingen publik adress, nås via policy `/moten`. |
| | policy | Vakten och verktygen: samtycke, dataklassning, granskning, AI-register, integritetsvakt, gallring, Purview-etiketter, funktionsgrupper (vem ser vilka verktyg utöver grunden), chatt, intranät- och SharePoint-sök, bildskapare, transkribering/transkript, Lyssna, omvärldsbevakning, flödesbeställningar, funktionsflaggor, API-nycklar, mejlvägen `/notify/mejl`. |
| | app-sandbox | Bygger, versionerar och serverar apparna på `/app/<id>/` (live) och `/app/<id>/_utkast/` (utkast). Äger appregistret (ägare, delningar, åtkomstnivåer), rummen (`./rum`), påminnelser, bilder och apparnas runtime-API:er. |
| **AI-plan** | LiteLLM-gateway | Telefonväxeln: allt prat med AI passerar — loggning, budget, modellval. Användaridentiteten pseudonymiseras (`LLM_USER_SALT`). |
| | Modeller | **Moln** för öppet innehåll: `formai-cloud` (GPT-5.5, standard för öppet sedan 2026-09-30 — OBS: OpenAI/USA trots namnet), `formai-frontier` (Claude, admin-val). **Lokalt** för intern information och personuppgifter: `formai-coder` = Qwen3.8-27B på GPU (65k kontext). `formai-embed` för RAG, `whisper` (KB-Whisper large, CPU) för tal→text, `formai-image` för bilder. |
| | Presidio | Maskning av personuppgifter (personnummer, svenska telefonnummer, e-post, kort, IBAN) före varje molnanrop — lokalt i app-sandbox/policy, med gatewayens guardrail som fail-closed reserv. |
| **Datalager** | formai-data | En SQLite-fil per app (`./data`, `./files`). |
| | app-sandbox-filer | `_registry.db` (appar, delningar, delningshistorik), `_rum.db` (rum), `versions/` (historik), `_bilder/`, `_paminnelser.json`. |
| | postgres / Redis | Plattformens databas och loggar / SSO-sessioner. |
| **Isolerad byggmiljö** (F-40) | build-runner → socket-proxy → buildbox | Bygget körs i en slängbar `buildbox` på eget nät — non-root, utan internet, utan hemligheter. Docker nås bara via en begränsad proxy. Byggkö med tak (`BUILD_CONCURRENCY`). |
| **Automation** | n8n | Flöden som hämtar utifrån eller körs på schema. Flöden som byggs från en beskrivning landar alltid avaktiverade. |
| **Bevakning** | integritetsvakt (cron 06/18) | Fingeravtryck av kod, konfiguration och images mot en godkänd baslinje, plus PII-larm. Mejlar vid avvikelse. |

**Nätverk:** `formai-net` (plattformens privata nät), `build-net` (bara byggcontainrar; isoleringen
sätts av build-runners `docker run`-flaggor), `socket-net` (internt: build-runner ↔ docker-socket-proxy),
`pii-net` (internt: Presidio + de tjänster som maskar: policy, app-sandbox, agent-fixer, litellm),
`sso-net` (internt: oauth2-proxy ↔ Redis).

---

## 2. Vad händer när användaren skickar en prompt

![Promptflöde](docs/prompt-flode.svg)

**Fas 1 — Generera (chatt med AI)**

1. Användaren skriver i forma-ui (och kan bifoga filer, appbilder eller — i öppna läget —
   klistra in **skärmdumpar** som AI:n får se).
2. **Klassningen** läser texten och bilagorna: öppen → molnmodellen, intern/personuppgift/känslig
   → den lokala modellen. Appens egen klass är ett golv vid ändringar.
3. Text maskas (Presidio) före molnanrop. Skärmdumpar skickas bara i öppna läget, aldrig lokalt.
4. Vid ändringar i en befintlig app får modellen appens **aktuella kod** från servern om samtalet
   blivit för långt, och byggprompten kräver att den ändrar *bara* det som efterfrågas, bryter ut
   stora filer i stället för att fråga om lov, och aldrig ber användaren om kod.

**Fas 2 — Bygga på servern, isolerat (F-40)** — startar automatiskt efter varje svar som
innehåller filer.

5. forma-ui postar källkoden → app-sandbox, tillsammans med **`bas_version`** (versionen fliken
   utgick från). Finns en nyare version svarar servern 409 — en gammal flik kan inte skriva över.
6. **Förkontroll**: auto-fix av trivialiteter + validering. Backend-appar, CDN-mönster, påhittade
   paket, text-"lappar" (MutationObserver-skript i `index.html`, 3e) och Vite-plugin som skriver om
   källkoden vid bygget (3f) underkänns.
7. build-runner → docker-socket-proxy → slängbar `buildbox`: beroende-torrkörning →
   `npm install --ignore-scripts` → `vite build` → rök-test (headless Chromium).
8. **Lyckas det** hamnar appen i **utkastet** (`/app/<id>/_utkast/`) och en ny version sparas i
   historiken. Bara ägaren och admins ser utkastet.
9. **Publicera ändringar** gör utkastet live på `/app/<id>/`. "Släng utkastet" återgår till live.

**Reparationsloopen:** om förkontrollen, bygget eller rök-testet underkänner något matas felen
tillbaka till modellen (högst tre försök). Användaren ser oftast bara slutresultatet.

---

## 3. Vad en byggd app kan anropa

Allt på appens egen origin (CSP `connect-src 'self'`). Nycklar injiceras serverside; identiteten
läses ur SSO-cookien eftersom `/app/`-routern saknar inloggningsheaders.

| Väg | Vad |
|-----|-----|
| `./data/<collection>` | Appens databas. **Delas av alla som har åtkomst till appen** — ingen behörighet per post. |
| `./rum` | Rum där **bara inbjudna** läser och skriver. Servern håller låsen: medlemskap (404 för andra), författaren stämplas men lämnas aldrig ut, läget *dolt* tills värden visar, gallring efter 30 dagar. **Länkläge** (opt-in per rum, 2026-11-17): värden delar `?rum=<id>&kod=<lankkod>`, den inloggade går med via `POST ./rum/<id>/ga-med`; fel kod = 404, värden kan stänga eller byta länk, bara värden ser koden och medlemmarnas adresser. |
| `./files` | Filer (bilder, dokument). |
| `./me` | Vem är inloggad. |
| `./ai/chat`, `./ai/embed`, `./ai/transcribe` | AI-anrop. Klassen styr modellen även här (personuppgift → lokal). Öppna appar som skickar personuppgifter larmar. |
| `./paminnelser` | Plattformen mejlar någon vid en tidpunkt, även när appen är stängd. |
| `./peer/<app>/data` | En annan apps data — bara om användaren har åtkomst till båda. |
| `/app/_vendor/` | Lokalt hostade bibliotek (GeoGebra). |

Utkastet når samma API:er via `/app/<id>/_utkast/…` (omskrivning i `UtkastOmskrivning`).

---

## 4. En apps livscykel

- **Ägare:** byggaren, eller en utpekad systemägare. Appen kan överlåtas.
- **Åtkomst:** *Privat* (ägaren, godkända delningar, admins) · *Hela organisationen* (alla med stadskonto) ·
  *Publik* (utan inloggning). De två öppna kräver admin-godkännande och gäller 3, 6 eller 12
  månader, med påminnelse innan perioden går ut. Admins kommer alltid in. Ägaren kan sänka direkt.
- **Delning:** ägaren begär, en admin godkänner. Ägaren ser vem appen är delad med; tidigare
  mottagare föreslås, och admin-kön märker "tidigare godkänd för samma ägare". Inget
  godkänns automatiskt. En raderad app tar med sig sina delningar (`share_history`).
- **Versioner:** 30 senaste + sparade (stjärnmärkta), etikett per ändring.
- **Livscykelvakt:** påminner efter 30 dagar utan användning, avvecklar efter 90 — raderar aldrig
  (rapportläge tills det slås på).

---

## 5. Varför det är säkert

- **Inget exponeras utåt** utom Traefik, bakom SSO (`@kommun.example`).
- **Nycklar/data stannar på servern** — appar pratar med modeller och datalager *genom*
  serverside-proxyer, aldrig direkt från webbläsaren.
- **Klassningen styr modellen** i både bygg- och körväg; intern information och personuppgifter
  går bara till den lokala modellen. Skärmdumpar skickas bara i öppna läget.
- **Otrodd kod körs instängt:** varje app byggs i en slängbar container utan hemligheter,
  utan internt nät, non-root och read-only; npm-livscykelskript är avstängda; runtime-fel
  fångas av rök-testet innan appen når en användare. Automatisk kodgranskning och
  beroendeskanning på varje app.
- **Begränsad Docker-yta:** build-runner når aldrig den råa Docker-socketen — bara en
  proxy som tillåter container-livscykel och nekar resten.
- **Inbjudan och dolt läge hålls av servern** (`./rum`), inte av appens kod.
- **Integritetsvakten** jämför plattformen mot en godkänd baslinje två gånger per dygn.
- **SharePoint-svar följer SharePoints egna behörigheter:** dokumenten läses live via Graph
  och lagras aldrig durabelt, och kontrolleras mot **den frågande användarens** egen åtkomst.

*Hotmodell och skydden i detalj: `SAKERHET.md`. Det ni själva måste besluta: `BESLUT.md`.*
