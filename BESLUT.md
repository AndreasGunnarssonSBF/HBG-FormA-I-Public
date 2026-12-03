# Beslut ni måste fatta

FormA(I) levereras med säkra standardval, men en del är **er organisations beslut** – juridiskt,
säkerhetsmässigt och ekonomiskt. Ingen av punkterna nedan kan en installation fatta åt er.
Bocka av dem innan användare släpps in.

## 1. Konsekvensbedömning (DPIA)

Användare kommer att skriva personuppgifter i prompter, appar och chatt – oavsett vad
utbildningen säger. Gör en konsekvensbedömning enligt GDPR art. 35 innan drift. Underlag:
[SAKERHET.md](SAKERHET.md) (skydden), [ARKITEKTUR.md](ARKITEKTUR.md) (dataflödet) och avsnitten
nedan. Utse personuppgiftsansvarig verksamhet och förankra hos dataskyddsombudet.

## 2. Informationsklassning → modellval

`config/klassning.yaml` styr vilken modell som får se vad. Tre klasser:

| Klass | Standard | Får gå till |
|---|---|---|
| `öppen` | ja, för ny information som inte innehåller något känsligt | lokal modell, molnmodeller om ni slår på dem |
| `intern` | | **bara** den lokala modellen |
| `personuppgift` | sätts automatiskt när personuppgifter upptäcks | **bara** den lokala modellen |

Golvet – att personuppgifter och intern information stannar lokalt och att publika appar kräver
öppen klass – är inbyggt och ska inte sänkas. Ni kan **skärpa** (t.ex. fler signalord, eller
låta allt räknas som internt). Stäm av klassernas namn och gränser mot er egen
informationsklassning (t.ex. KLASSA).

## 3. Molnmodeller och personuppgiftsbiträdesavtal

Utan `OPENAI_API_KEY`/`ANTHROPIC_API_KEY` används bara den lokala modellen. Slår ni på
molnmodeller:
- de används **bara** för öppen information (klassningen ovan),
- tecknas avtalet av er, med de villkor ni accepterar (dataplats, lagring, träning på data,
  tredjelandsöverföring),
- sätt en budget: `API_DEFAULT_MONTHLY_BUDGET_USD` och LiteLLM:s budgetar.

Även om bara öppen information skickas bör ni ha ett avtal och en riskbedömning.

## 4. Gallring och arkivering

`config/gallring.yaml` har **inga frister ifyllda**: motorn raderar ingenting förrän ni beslutat.
Det är avsiktligt – arkivlagen går före GDPR:s minimering, och gallring kräver gallringsbeslut.
1. Dataskyddssamordnaren/arkivansvarig beslutar frist per uppgiftsslag (prompter, chattloggar,
   transkript, appdata, kostnadsloggar).
2. Fristen förs in i dokumenthanteringsplanen.
3. Först därefter fylls `frist_dagar` i och `aktiverad: true` sätts.

## 5. Roller

| Roll | Var | Gör |
|---|---|---|
| Systemägare för FormA(I) | er förvaltningsmodell | äger plattformen, budget, beslut i den här filen |
| Administratörer | `ADMIN_EMAILS` i `.env` + adminvyn | godkänner publiceringar, ser larm, hanterar användare |
| Systemägare per app | krävs vid delning och publicering | ansvarar för en publicerad app och dess data |
| Informationssäkerhet / DSO | | granskar SÄKERHET.md, DPIA, larmmottagare |
| Drift | | DRIFT.md: uppdateringar, säkerhetskopior, cron |

## 6. Utbildningen, förbindelsen och kunskapstestet – exempel, inte färdiga texter

Ingen kommer in utan att ha gått utbildningen, klarat kunskapstestet och godkänt förbindelsen
(villkoren för att använda FormA(I)). Innehållet som följer med är **exempel**:
`training/app/content.py`, `training/app/innehall/kunskapstest.json` och
`forma-ui/public/utbildning/`. Det skrevs för en annan organisations regler.
**Låt er jurist och dataskyddsombudet gå igenom och anpassa texterna** – särskilt förbindelsen,
som är det användaren skriver under på – innan ni släpper in någon.

Samma gäller mallarna (`config/mallar/`) och guidade turer (`forma-ui/src/tours.json`):
de fungerar som de är, men byt gärna exemplen mot sådant som känns igen hos er.

## 7. Vem får vad

- **Mejldomäner** (`FORMAI_MEJLDOMANER`): vilka konton som släpps in över huvud taget.
- **Funktionsgrupper:** grunden (bygga, chatta, publicera internt) har alla; mer avancerade
  funktioner slås på per grupp i adminvyn. Serverfunktioner (`./fn`) är bara för administratörer.
- **Publicering för allmänheten** kräver öppen klass och administratörens godkännande.

## 8. AI-förordningen och transparens

`config/transparens.yaml` beskriver för användarna vilka modeller som används och hur.
Uppdatera den efter era val i punkt 3. Appar som riktar sig till invånare ska tala om att AI
används. Gör er egen bedömning av riskklass för de appar som byggs – plattformen i sig är ett
verktyg, men en app kan hamna i en högre klass beroende på användning.

## 9. Felfixaren

Felfixaren (`fix.<domän>`) läser felrapporter, föreslår rättningar och öppnar pull requests mot
ert repo. Automatisk driftsättning är **av** (`FIXER_AUTO_DEPLOY=false`). Slå bara på den om ni
har CI som kör proven och en rutin för att granska det som driftsätts.

## 10. Färger, logotyp och tillgänglighet

Standardpaletten klarar WCAG 2.1 AA. Byter ni färger i `config/profil/palett.json` ansvarar ni
för kontrasten (DOS-lagen). Se [config/profil/README.md](config/profil/README.md).
