# FormA(I)

FormA(I) är en plattform där medarbetare i en kommun eller region bygger egna små webbappar,
chattar med AI och delar det de byggt – på organisationens egen server, med organisationens
inloggning och med klassningen av informationen som styr vilken AI-modell som får se den.

Den byggdes av en svensk kommun för att ersätta osupporterade "vibe coding"-tjänster i molnet
och delas här som öppen källkod så att fler kan köra den själva.

## Inga åtaganden

Koden delas i befintligt skick under [EUPL-1.2](LICENSE). Den kommer utan support, utan garanti
för underhåll eller uppdateringar och utan ansvar för driften hos er (se artikel 7 och 8 i EUPL,
om garanti och ansvar). Varje kommun ansvarar själv för sin installation, sin
informationssäkerhet och sin konsekvensbedömning (DPIA). Läs [BESLUT.md](BESLUT.md) och
[SAKERHET.md](SAKERHET.md) innan ni börjar.

Frågor, erfarenheter och förslag tar vi gärna emot på
[Dela Digitalt](https://deladigitalt.se/delameddig?visakort=4076), offentliga sektorns
mötesplats för att dela digitalt utvecklingsarbete, och som GitHub Issues här i repot. Vi lovar
inte att svara.

## Vad den gör

- **Bygg:** beskriv en app med egna ord. FormA(I) skriver koden, bygger den i en instängd
  container, provkör den och visar den. Du publicerar när du är nöjd – för dig själv, en grupp,
  hela organisationen eller (bara för öppen information) allmänheten.
- **Appar med riktig server:** varje app får eget datalager (`./data`), filer, inloggad
  användare (`./me`), AI-anrop (`./ai`), påminnelser och delade rum – utan egna nycklar och
  utan att appen själv når internet.
- **Chatt** med samma klassning: personuppgifter och intern information går bara till den
  lokala modellen; öppen information får gå till molnmodeller om ni slår på dem.
- **Utbildning före åtkomst:** ingen kommer in utan att ha gått utbildningen och klarat
  kunskapstestet (exempelinnehållet måste ni byta mot ert eget, se [BESLUT.md](BESLUT.md)).
- **Förvaltning:** systemägare per app, livscykelvakt, gallring, integritetsvakt, granskning av
  beroenden, en AI-felfixare som föreslår rättningar som pull requests.

## Kom igång

```bash
git clone <det här repot> /opt/formai && cd /opt/formai
./install.sh          # frågar efter domän, organisation och inloggning, skriver .env och startar
./verifiera.sh        # tjänsterna, modellen och inloggningsspärren
```

Läs [INSTALLATION.md](INSTALLATION.md) först: ni behöver en Linux-server (helst med GPU), en
domän ni styr DNS för, ett TLS-certifikat eller en tunnel, och en app-registrering hos er
inloggningsleverantör (Entra ID eller annan OIDC).

## Dokumenten

| Dokument | För vem | Vad |
|---|---|---|
| [INSTALLATION.md](INSTALLATION.md) | drift | krav, installation steg för steg, felsökning |
| [BESLUT.md](BESLUT.md) | ledning, dataskydd, jurist | det ni måste besluta innan användare släpps in |
| [SAKERHET.md](SAKERHET.md) | informationssäkerhet | hotmodell, skydden, ert ansvar |
| [DRIFT.md](DRIFT.md) | drift | uppdatering, säkerhetskopior, cron, loggar, vanliga åtgärder |
| [ARKITEKTUR.md](ARKITEKTUR.md) | utvecklare | tjänsterna och flödet |
| [config/profil/README.md](config/profil/README.md) | kommunikation | logotyp och färger |
| [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) | alla | bidra, rapportera sårbarheter |
| [TREDJEPART.md](TREDJEPART.md) | jurist, upphandling | licenser för modeller och komponenter |

## Tjänsterna i korthet

En mapp är en container: `forma-ui` (gränssnittet), `policy` (navet: klassning, chatt,
administration), `app-sandbox` (bygger och serverar apparna), `training` (utbildningen och
spärren), `formai-data` (en SQLite per app), `build-runner` + `buildbox` (slängbara byggen),
`fn-gateway` (serverfunktioner), `npm-proxy` (byggens enda väg ut), `docker-vakt`,
`agent-fixer` (felfixaren), `lyssna` (mötesbot, valfri). Runt dem: Traefik, LiteLLM, Ollama,
PostgreSQL, Presidio, oauth2-proxy, Redis, Whisper och en embeddingsmodell.

## Licens

[EUPL-1.2](LICENSE) – Europeiska unionens licens för öppen källkod. Ni får använda, ändra och
dela FormA(I); ändringar ni distribuerar vidare ska delas under samma licens.

Tredjepartskomponenterna (images, npm- och Python-paket, modeller) har egna licenser.
Den lokala modellen hämtas av `install.sh` från Ollamas register – kontrollera dess licens.
