# Sammanfattningsagent

## Syfte
Klistra in lång text eller ladda upp en PDF → få en kort sammanfattning + nyckelpunkter. (Agent-mall: AI-driven)

## Datahantering
Dataklass: intern
Texten bearbetas lokalt i webbläsaren + FormA(I):s lokala AI (formai-coder); inget skickas till moln. Testdata i piloten.

## Beroenden
Standard React-app (Vite). PDF-läsning med pdfjs-dist (lazy-laddad, valfritt). AI via FormA(I):s proxy ./ai/chat.

## Köra lokalt
Byggs och förhandsvisas i FormA(I); publiceras internt bakom inloggning.

## Ändringslogg
- 2026-06-23: skapad från mall 'sammanfattningsagent'
