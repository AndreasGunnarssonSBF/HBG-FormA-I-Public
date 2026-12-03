# Utbildningstjänst (egen adress: `utbildning.formai.example`)

Liten FastAPI-tjänst som levererar FormA(I):s **obligatoriska** utbildning på en
**egen adress**, skild från byggytan. Två spår:

- **Byggare** — krävs för att få tillgång till FormA(I).
- **Granskare** — för plattformsteamet/ansvariga som granskar och godkänner appar.

## Vad utbildningen täcker (v3)

Byggarspåret, sex kapitel + kunskapstest:

| Kap | Innehåll |
|-----|----------|
| 1 | Vad FormA(I) är — och **vad det inte kan** (inga verksamhetssystem, ingen SLA, inga myndighetsbeslut, inte för skyddade personuppgifter) |
| 2 | Så fungerar AI:n: **vad en LLM är** (förutsäger nästa ord), **hallucinationer**, kunskapsgräns, icke-determinism, bias, **prompt-injektion** |
| 3 | **Trafikljuset 🟢🟡🔴** + beslutsträdet + dataklassningen som styr modellvalet |
| 4 | **Vad du får och inte får göra**: personuppgifter, sekretess, hemligheter, offentlighetsprincipen, upphovsrätt/bilder, tillgänglighet, kostnad/energi |
| 5 | **De nio säkerhetsanordningarna** — och uttryckligen vad de *inte* skyddar mot |
| 6 | Ditt ansvar i praktiken: märkning, deploy-grind, ägarskap/livscykel, **incidenter (personuppgiftsincident, 72 h)**, checklista |

Granskarspåret: rollen och tre försvarslinjer, trafikljuset ur granskarvyn,
bedöma gula appar, bias-checklistan, röda linjer/eskalering, ägare och
AI-registret, beslut och dokumentation — plus eget kunskapstest.

### De nio säkerhetsanordningarna

Namngivna så att de går att komma ihåg (kapitel 5, `_NINE_ROWS` i `app/content.py`):

1. **Grinden** — inloggning (Entra-SSO) + admin godkänner delningar
2. **Klassaren** — automatisk dataklassning av beskrivning *och* bifogade filer
3. **Stoppskylten** — röda linjer / AI-förordningens art. 5 blockeras
4. **Kanalväljaren** — känsligt byggs bara med den lokala modellen
5. **Maskeraren** — PII-maskering (Presidio) som skyddsnät mot molnet
6. **Kodgranskaren** — säkerhetsscan av genererad kod före publicering
7. **Karantänen** — isolerat bygge + eget datalager per app
8. **Munkorgen** — CSP/egress-lås: apparna kan inte ringa hem
9. **Loggboken** — project.md, ägare, AI-registret, loggar, budgetvakt, integritetsvakt, gallring

## Hur access låses upp automatiskt

Det räcker **inte** att kryssa "jag har läst" (så var det i v2 — man kunde klicka
igenom utan att läsa). Avklarande sker bara genom att **klara kunskapstestet**:

- minst **80 %** rätt, **och**
- **alla** frågor märkta `VIKTIG` (`kritisk=True` i `app/quiz.py`) rätt.

De kritiska frågorna är de där ett felsvar kan orsaka verklig skada:
personuppgifter i molnet, röda linjer, inklistrade hemligheter, prompt-injektion,
publicerad hallucination, ohanterad personuppgiftsincident.

Rättning sker serverside — rätta svar skickas aldrig till webbläsaren. Fel svar
ger förklaring per fråga och obegränsat många nya försök.

Traefik kör en forward-auth-grind (`/gate`) framför FormA(I), kedjad **efter** SSO
och samtyckesgrinden — på **båda** forma-ui-hostarna (annars kan man kringgå
utbildningen via `skapa.formai.example`):

```
sso → sso-headers → training-gate
```

- Klarat byggarspårets test → `/gate` svarar **204** → in i FormA(I).
- Annars → **303** till `https://utbildning.formai.example` (fail-closed; ingen
  identitet räknas som ej avklarad).

`GATE_EXEMPT` (kommaseparerade mejladresser) finns för att den som driftsätter
inte ska låsa ut sig själv. Håll listan kort — varje undantag är ett hål i grinden.

## Endpoints

| Metod | Väg | Gör |
|-------|-----|-----|
| GET | `/` | Startsida med spår, antal kapitel/frågor och åtkomststatus |
| GET | `/utbildning/{track}?k=N` | Kapitel N (1-baserat, klampas till intervallet) |
| GET | `/utbildning/{track}/test` | Kunskapstestet (frågorna slumpas per visning) |
| POST | `/test` | Rättar testet; godkänt → avklarande registreras |
| POST | `/complete` | **Deprekerad** — 303 till testet (en kryssruta låser inte upp något) |
| GET | `/status` | JSON: avklarade spår, `has_access`, senaste testresultat |
| GET | `/completions` | JSON: alla avklaranden med poäng (HR/plattformsteamet — lägg bakom SSO) |
| ANY | `/gate` | Forward-auth-mål: 204 om byggarspårets test klarats, annars 303 |
| GET | `/health` | Hälsokoll |

Identitet kommer från `Cf-Access-Authenticated-User-Email` eller
`X-Auth-Request-Email` (samma mönster som policy-tjänstens samtyckesgrind).

## Innehåll & versionering

- Kapitel och moduler: `app/content.py`
- Frågebank och rättning: `app/quiz.py`
- Illustrationer: `app/graphics.py` + `app/graphics_extra.py`

Höj `TRAINING_VERSION` i `app/store.py` vid väsentlig innehållsändring → tidigare
avklaranden räknas inte längre och användaren får gå om utbildningen. Avklaranden
går dessutom ut efter `VALID_DAYS` (default 365) → årlig omcertifiering.

## Förhandsvisning för granskning

Hela innehållet, inklusive testfrågor med **rätt svar markerade**, i en
fristående fil:

```bash
python tools/forhandsvisning.py ../FormAI_Utbildning_forhandsvisning.html
```

## Miljövariabler

- `STORE_PATH` (default `/app/data/_training.json` — montera volymen `trainingdata`)
- `REQUIRED_TRACK` (default `byggare`)
- `FORMA_URL` (default `https://forma.formai.example`)
- `SELF_URL` (default `https://utbildning.formai.example`)
- `VALID_DAYS` (default `365`; `0` = ingen förfallotid)
- `GATE_EXEMPT` (default tom; kommaseparerade mejladresser som slipper grinden)

## Kör lokalt

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
pytest -q            # 20 tester
```

I drift byggs tjänsten av `docker-compose.yml` (`build: ./training`) och nås
internt på `:8000`; Traefik exponerar `utbildning.formai.example` bakom SSO. Grinden
kedjas på forma-ui-routrarna i `deploy/sso/compose.sso.yml`.
