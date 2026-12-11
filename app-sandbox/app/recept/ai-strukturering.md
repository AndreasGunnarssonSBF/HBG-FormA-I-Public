# Byggrecept: AI-strukturering (triage, protokoll, extrahera till fält)

Gäller beställningar som "Anteckningar -> Närvarande/Beslut/Åtgärder", "kategori och prioritet", "dra ut datum och belopp". Pilen betyder: AI:n LÄSER texten och FYLLER rubrikerna. Bygg ALDRIG manuella flikar eller tomma fält som användaren själv ska fylla i.

**Filer:** src/App.jsx (vänster: textarea + knapp "Strukturera"; höger: en sektion per rubrik), src/ai.js (askAI och parseJson enligt AI-ANROP).

**Be om JSON och läs den tåligt:**
```js
const SYSTEM = `Du läser mötesanteckningar på svenska. Svara ENDAST med JSON, utan förklaring:
{"present":["…"],"decisions":["…"],"actions":[{"what":"…","who":"…","when":"…"}]}
Använd tom lista när något saknas. Hitta inte på något som inte står i texten.`;
const { text } = await askAI(SYSTEM, notes, 2000);
let result; try { result = parseJson(text); } catch { setError('AI-svaret gick inte att läsa. Försök igen.'); return; }
```
Rendera med säkra standardvärden: `(result.decisions ?? []).map(...)`.

**Triage:** JSON `{"category":"…","priority":"låg|medel|hög","reason":"…"}`; lista de tillåtna kategorierna i instruktionen. Flera rader: dela på `\n`, filtrera tomma, anropa en rad i taget (inte parallellt i hundratal), visa ett kort per rad med färgtagg per prioritet. Normalisera prioritet med `.toLowerCase()` innan jämförelse.

**Export (om beställd):** CSV med `;` och BOM `'﻿'` så att Excel visar å, ä, ö; eller "Kopiera som text".

**Fallgropar:** be om JSON men visa råtexten; anta att fälten alltid finns; engelska nycklar i gränssnittet (visa "Närvarande", "Beslut", "Åtgärder", inte `present`); temperature över 0.3 ger ojämn JSON.

**Checklista:** [ ] AI fyller varje rubrik från beställningen [ ] tom lista visas som "Inga beslut hittades" [ ] laddningsindikator [ ] kopiera-knapp [ ] felrad om JSON inte går att läsa.
