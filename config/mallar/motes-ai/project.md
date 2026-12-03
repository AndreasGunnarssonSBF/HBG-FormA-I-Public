# Mötes-AI (transkribering)

## Syfte
Transkribera och sammanfatta möten lokalt (Whisper). (Förvaltningsmall: Tvärfunktionell)

## Datahantering
Dataklass: personuppgift
Kan hantera personuppgifter — klassad 'personuppgift', så endast lokal modell (formai-coder) används och inget innehåll skickas till moln. Testdata i piloten.

## Beroenden
Standard React-app. Transkribering via FormA(I):s relativa endpoint `./ai/transcribe` (app-sandbox proxar till lokal KB-Whisper på `http://whisper:9000`), sammanfattning via `./ai/chat`. Appen får ALDRIG anropa `http://whisper:9000` direkt — CSP `connect-src 'self'` tillåter bara appens egen origin. Ingen talaridentifiering (diarization): svaret är `{text, segments:[{start,end,text}], language}`.

## Köra lokalt
Byggs och förhandsvisas i FormA(I); publiceras internt bakom inloggning.

## Ändringslogg
- 2026-06-07: skapad från mall 'motes-ai'
- 2026-08-17: bytt från den onåbara adressen `http://whisper:9000/transcribe` till `./ai/transcribe`; löftet om talaridentifiering borttaget (finns inte i tjänsten)
