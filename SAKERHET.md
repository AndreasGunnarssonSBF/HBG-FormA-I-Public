# Säkerhet i FormA(I)

För informationssäkerhet och den som gör er riskanalys. Beskriver vad plattformen skyddar mot,
hur, och vad som är ert ansvar. Sårbarheter rapporteras enligt [SECURITY.md](SECURITY.md).

## Vad som ska skyddas

| Tillgång | Exempel |
|---|---|
| Information användarna skriver | prompter, chattar, bilagor, transkript – kan innehålla personuppgifter |
| Appars data | varje apps datalager (`./data`), filer, rum |
| Hemligheter | nycklar till gatewayen, molnmodeller, inloggningen, databaserna |
| Servern | värden, Docker, nätverket bakom |
| Förtroendet | att en publicerad app är den som godkändes, att ingen kommer in utan utbildning |

## Hotmodell

| Hot | Exempel |
|---|---|
| Främmande kod i byggen | ett npm-paket med skadligt installationsskript; AI-genererad kod som gör något oväntat |
| En elak eller trasig app | en app som försöker läsa andra appars data, nå internet eller servern |
| Informationsläckage till moln | personuppgifter som skickas till en amerikansk molnmodell |
| Obehörig åtkomst | någon utanför organisationen, eller utan genomgången utbildning |
| Insider / misstag | en användare som publicerar internt material för allmänheten |
| Manipulation i drift | ändrad kod, config eller image på servern |
| Prompt-injektion | text i ett dokument som försöker styra modellen |

## Skydden

1. **Inloggning framför allt.** Traefik släpper ingenting till gränssnittet utan inloggning via
   er OIDC-leverantör (oauth2-proxy), och bara konton i era mejldomäner. Identiteten sätts av
   proxyn; huvuden utifrån som påstår en identitet tas bort (`strip-identity`).
   `verifiera.sh` kontrollerar att inget svarar utan inloggning.
2. **Utbildningsspärr.** Efter inloggningen släpper `training` bara in den som klarat utbildning,
   kunskapstest och förbindelse.
3. **Klassningen styr modellen.** Klassen (öppen, intern, personuppgift, känslig) sätts av
   användaren och av automatisk igenkänning (signalord och igenkänning av personuppgifter). Intern information och
   personuppgifter går bara till den lokala modellen – i byggen, chatten och i byggda appars
   `./ai`. Personuppgifter maskas lokalt innan något skickas till ett moln.
4. **Instängda byggen.** Varje bygge körs i en slängbar container: inga hemligheter, inget
   internt nät, inte root, skrivskyddat filsystem, npm-livscykelskript avstängda. Byggnätet är
   `internal` och når bara `npm-proxy`, som bara släpper npm-registret. Byggnätet får inte öppna
   anslutningar till värden (`byggnat_brandvagg.sh`). Ett rök-test fångar runtime-fel innan appen
   når en användare.
5. **Begränsad Docker-yta.** Bygg- och funktionstjänsterna når aldrig Docker-socketen direkt,
   bara `docker-vakt`, som tillåter container-livscykel och nekar resten. Traefik läser Docker
   genom en egen, läsande proxy.
6. **Appar i egna ursprung.** Varje publicerad app körs på `<etikett>-app.<domän>`, så att
   webbläsaren håller apparna isär. Appar når modeller och data bara genom serverns API:er –
   aldrig med egna nycklar, aldrig direkt mot internet. Content-Security-Policy begränsar resten.
7. **Behörighet i servern, inte i appen.** Vem som får se och ändra en post, ett rum eller en
   delad app avgörs av servern (`./data`, `./rum`), inte av appens kod.
8. **Publicering kräver öppen klass och en systemägare.** Appar för allmänheten måste vara
   klassade som öppna; delning och publicering kräver en ansvarig systemägare.
9. **Integritetsvakt och hälsovakt.** Två gånger per dygn jämförs kod, konfiguration och images
   mot en godkänd baslinje (bara hashar, aldrig innehåll). Avvikelser larmar.
10. **Felfixaren är innesluten.** Den arbetar i en egen worktree, utan skal, som oprivilegierad
    användare, och föreslår ändringar som pull requests. Automatisk driftsättning är av.
11. **Serverfunktioner (`./fn`)** körs i en container per anrop på ett internt nät; enda vägen ut
    är en gateway som bara släpper plattformens egna API:er. Bara administratörer får skapa dem.

## Kvarstående risker

- **Den lokala modellen kan ha fel.** Automatisk klassning är ett stöd, inte en garanti. Den
  kompletterar användarens eget val och utbildningen.
- **Molnmodeller** (om ni slår på dem) innebär överföring till leverantören, oftast i USA –
  därför bara öppen information. Ert avtal avgör resten.
- **AI-genererad kod** kan ha brister som rök-testet och granskningen inte fångar. Appar som
  hanterar personuppgifter bör granskas av någon som kan koden innan bred spridning.
- **Värden** är ert ansvar: en angripare med root på servern når allt.

## Ert ansvar

- Patcha värden (OS, Docker, NVIDIA-drivrutinen) och uppdatera FormA(I) regelbundet (DRIFT.md).
- Håll `.env` hemlig (`chmod 600`, aldrig i git) och rotera nycklar vid misstanke.
- Brandvägg: bara 80/443 in (eller ingenting bakom tunnel), SSH bara från ert nät.
- Lägg in cron för vakterna, gallringen, säkerhetskopian och byggnätets brandvägg.
- Ta emot larmen (`INTEGRITY_MAIL_TO`, `FIXER_MAIL_TO`) och agera på dem.
- Säkerhetskopior krypterade och utanför servern, och prova återställning.
- Logga och följ upp administratörsåtgärder enligt era rutiner.
