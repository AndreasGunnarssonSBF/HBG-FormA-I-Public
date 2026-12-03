# Dokument-Q&A (RAG)

## Syfte
Ladda upp en PDF och ställ frågor om innehållet — svar med sidhänvisning. (Agent-mall: AI-driven, RAG)

## Datahantering
Dataklass: intern
Bearbetar uppladdade dokument lokalt i webbläsaren + via FormA(I):s lokala AI (formai-coder). Inget innehåll skickas till moln. Testdata i piloten.

## Beroenden
Standard React-app (Vite). PDF-läsning med pdfjs-dist (lazy-laddad). AI via FormA(I):s proxy ./ai/embed (embeddings) och ./ai/chat (svar).

## Köra lokalt
Byggs och förhandsvisas i FormA(I); publiceras internt bakom inloggning.

## Ändringslogg
- 2026-06-23: skapad från mall 'dokument-qa'
