# Planner-förberedaren

## Syfte
Gör om ett Excel-ark (t.ex. årsavstämningar med verksamheterna) till en färdig importfil för Planner:
ett kort per rad. Själva korten skapas av ett Power Automate-flöde (Excel Online → Planner), så appen
behöver ingen behörighet mot Microsoft 365. (Förvaltningsmall: Tvärfunktionell)

Flöde i appen: läs in .xlsx/.csv eller klistra in rader → koppla kolumner till Titel, Beskrivning,
Startdatum, Forfallodatum, Ansvarig och Bucket → granska och rätta (valfritt: AI skriver beskrivning och
checklista) → ladda ner .xlsx med tabellen `Kort`, som flödet läser.

## Datahantering
Dataklass: personuppgift
Underlaget innehåller kollegors namn och e-postadresser. Allt behandlas i webbläsaren och inget sparas i
FormA(I) (ingen `./data`). Klassad 'personuppgift', så AI-anrop går bara till den lokala modellen.
Ansvarig-kolumnen skickas aldrig till AI:n, och e-post och telefonnummer i fritext maskas före anrop.

## Beroenden
Standard React-app utan extra bibliotek. Egen zip-/xlsx-läsning och -skrivning i `src/lib/`
(webbläsarens DecompressionStream). Exportfilen är en riktig Excel-tabell, inte bara celler.

## Köra lokalt
Mallen är `exakt`: FormA(I) bygger skelettet som det är, i säker lane, utan att modellen skriver om det.
Byggs och förhandsvisas i FormA(I); publiceras internt bakom inloggning.
`npm install && npx vite build --base=./`. AI-knapparna fungerar bara inne i FormA(I) (`./ai/chat`).

## Ändringslogg
- 2026-12-08: mall skapad (scaffold) för GIS-enhetens årsavstämningar → Planner.
