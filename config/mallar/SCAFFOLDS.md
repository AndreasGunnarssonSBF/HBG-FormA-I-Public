# Mall-scaffolds (spår A3) — körbara kod-skelett

**Status:** påbörjat 2026-06-24 · **Tillhör:** `PLAN_Stabil_plattform.md` spår A3/A4.

Tidigare var en mall bara en `project.md` (prompt-frö) → modellen byggde hela appen från
grunden. Det fäller svaga modeller (lokala `formai-coder`). Ett **scaffold** är en redan körbar
Vite+React-app med tydliga `SLOT:`-markörer som modellen *fyller i / gör diffar mot* istället
för att författa allt. Mycket högre träffsäkerhet på svag modell.

## Klara scaffolds (byggda grönt lokalt 2026-06-24)
- `infosida/scaffold` (öppen) — statisk sida, inga data/AI.
- `enkat/scaffold` (intern) — frågor + sammanställning, lagrar i `./data/svar`.
- `internt-formular/scaffold` (intern) — formulär + lista, lagrar i `./data/anmalningar`.
- `dashboard/scaffold` (intern) — KPI-kort + inline-SVG-diagram på testdata, filter.

Registrerade i `index.yaml` via nytt fält `scaffold: <id>/scaffold`.

## Konventioner (gäller alla scaffolds — håll bygg-pipelinen grön)
- **Vite + React, relativ bas** (`vite.config.js`: `base:'./'`); `index.html` i roten, entry `src/main.jsx`.
- **`vite` + `@vitejs/plugin-react` i devDependencies** (preflight lägger dem annars, men ha med dem).
- **Vanlig CSS, INTE Tailwind** — undviker postcss/ESM-config-fällor (avviker medvetet från
  project.md:s "Tailwind"-rad till förmån för byggsäkerhet).
- **Inga externa bibliotek/CDN** — offline. Dashboard ritar diagram med inline-SVG (ingen chart-dep).
- **Lagring via `./data/<collection>`** (relativ proxy; nyckel serverside). API: `POST` skapa,
  `GET` lista (`?limit=&offset=`), `GET/PUT/DELETE /{id}`, `GET ./data/_collections`. Hjälpare:
  `src/lib/data.js` (`list`/`create`).
- **AI via `./ai/chat` / `./ai/embed`** (ej använt i dessa fyra; mönster för t.ex. klarsprak/triage).
- **`SLOT:`-kommentarer** markerar var modellen anpassar (frågor, fält, kategorier, innehåll, datakälla).

## A4-status (2026-06-24)
- **Steg 1 ✅ DRIFTSATT (`a3359d6`):** policy-endpoint `GET /templates/{id}/scaffold` +
  `read_template_scaffold()`; e2e-harnessens `SCAFFOLD=1`-läge (inline + merge). **Smoke:** dashboard
  scaffold-läge på lokala modellen → bygge `done` (fri-gen-baslinje var 0/3). Mätning pågår.
- **Detaljer + produkt-wiring:** se `PLAN_A4_scaffold_handoff.md`.

## Nästa steg — A4 (produkt-wiring; ej gjort än)
1. **`policy/app/templates.py:instantiate()`** skriver idag bara `project.md`. Utöka: om mallen har
   `scaffold`-fält → kopiera scaffold-filträdet till projektet (via app-sandbox `/files`) så appen
   börjar i ett byggbart läge.
2. **Byggar-läget (bolt-prompt / api.chat):** när ett projekt har ett scaffold → instruera modellen
   att GÖRA DIFFAR mot befintliga filer + fylla `SLOT:`-markörer, INTE skriva om allt. (Diff-i-känt-
   skelett slår fri generering för svag modell.)
3. **Mät** med `app-sandbox/tests/e2e_mallar.py` (scaffold-läge vs fri generering) per modell.
4. Konvertera fler mallar (de med kod-tunga prompter först; se `MALL_PROMPT_ANALYS.md`).

## Verifiera ett scaffold lokalt
```
cp -r config/mallar/<id>/scaffold /tmp/x && cd /tmp/x && npm install && npx vite build --base=./
```
Eller via bygg-pipelinen: POST filerna till app-sandbox `/apps/<pid>/build` (jfr `e2e_publish.py`).
