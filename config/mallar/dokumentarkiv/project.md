# Dokumentarkiv

## Syfte
Ladda upp och ladda ner dokument. Lagras isolerat per app via plattformens
`./data` — inget lämnar organisationens server.

## Datahantering
Dataklass: intern
Intern verksamhetsdata (dokument). Filer lagras i plattformens isolerade datalager
per app; inget skickas till externa tjänster. OBS: laddas personuppgifter upp,
klassa om appen till "personuppgift".

## Beroenden
React, Vite. Filuppladdning/-nedladdning via plattformens interna `./data`-API (base64).

## Köra lokalt
Titta i förhandsvisningen (appen byggs automatiskt). Ladda upp en fil, ladda ner den igen och verifiera att den matchar.

## Ändringslogg
- 2026-06-28: skapad från mall "Dokumentarkiv" (scaffold).
