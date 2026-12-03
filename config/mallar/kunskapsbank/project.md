# Kunskapsbank (RAG)

## Syfte
Lägg in textstycken och ställ frågor — AI:n svarar grundat i materialet (RAG)
med källhänvisning.

## Datahantering
Dataklass: intern
Intern verksamhetsdata. Text och embeddings lagras i plattformens isolerade
datalager per app. Embeddings skapas LOKALT (formai-embed) — inget lämnar servern.
Frågesvar går via den styrda gatewayen (PII maskas mot moln). OBS: läggs känsligt
material in, klassa om appen.

## Beroenden
React, Vite. `./ai/embed` (lokal) + `./ai/chat` + `./data`.

## Köra lokalt
Titta i förhandsvisningen (appen byggs automatiskt). Lägg till ett stycke, ställ en fråga och verifiera att svaret
hänvisar till rätt källa.

## Ändringslogg
- 2026-06-28: skapad från mall "Kunskapsbank (RAG)" (scaffold).
