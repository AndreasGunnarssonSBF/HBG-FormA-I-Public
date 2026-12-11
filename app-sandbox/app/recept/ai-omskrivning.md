# Byggrecept: AI-omskrivning (klarspråk, sammanfattning, utkast, mejlsvar)

Text in → text ut. Behöver svaret delas i fält: använd receptet AI-strukturering.

**Filer:** src/App.jsx (split-view: vänster inmatning, höger resultat), src/ai.js (askAI enligt AI-ANROP), src/App.css (grid, två kolumner, en kolumn under 800px).

**Anrop:**
```js
const { text, truncated } = await askAI(SYSTEM, input, 2000);
setResult(text);
```

**Systeminstruktion (exempel klarspråk):** "Skriv om texten till klarspråk på svenska: korta meningar, vanliga ord, aktiv form, du-tilltal. Behåll all sakinformation, alla datum, belopp och paragrafer. Lägg inte till något. Svara bara med den omskrivna texten." Skriv instruktionen efter beställningens mål (målgrupp, ton, längd).

**Flöde:** knapp "Skriv om" (inaktiv när fältet är tomt eller under laddning) → "Skriver om …" → resultat. Knapparna "Kopiera" (`navigator.clipboard.writeText`, visa "Kopierat!") och "Rensa". Långa texter (över ca 15 000 tecken): dela på stycken, kör delarna i tur och ordning och slå ihop resultaten. Fler varianter (t.ex. "Kortare", "Mer formell"): samma anrop med ett tillägg i instruktionen.

**Fallgropar:** max_tokens över 2048; läsa `json.content` i stället för `choices[0].message.content`; inledningar som "Här är texten:" – be om bara texten; engelsk systeminstruktion ger engelskt svar; sparar inmatad text i ./data fast ingen bett om det.

**Checklista:** [ ] split-view som beställt [ ] laddningsindikator [ ] kopiera-knapp [ ] felmeddelande på svenska [ ] instruktionen följer beställningens målgrupp och ton.
