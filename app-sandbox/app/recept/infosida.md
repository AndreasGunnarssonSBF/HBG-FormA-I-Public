# Byggrecept: informationssida

**Filer:** src/App.jsx, src/data/content.js (all text som konstanter), src/components/Section.jsx, src/App.css. Ingen router: en sida med ankarlänkar (`<a href="#contact">`) eller flikar via useState.

**Struktur (i beställningens ordning):** sidhuvud med rubrik och en mening om syftet → innehållssektioner → bildsektion → kontaktinformation → sidfot med "Senast uppdaterad" (datumet som konstant `LAST_UPDATED = 'ÅÅÅÅ-MM-DD'` i content.js, aldrig `new Date()`). Bara sektioner som beställningen nämner; ber den om vanliga frågor: `<details><summary>`.

**Text:** skriv riktig, saklig svensk text utifrån beställningen – inga "Lorem ipsum", inga "[Infoga text här]". Saknas kontaktuppgifter i beställningen: skriv en färdig kontaktsektion med en roll ("Kontaktcenter", "Ansvarig handläggare"), öppettider och en tydligt märkt exempeladress `exempel@example.org` och numret `000-000 00 00` med texten "(exempel – byt ut före publicering)" en gång under rubriken. Gör ändå sektionen färdig: `mailto:`- och `tel:`-länkar, öppettider och vad man kan få hjälp med. Hitta aldrig på uppgifter som ser riktiga ut.

**Bilder:** inga bild-URL:er från webben (blockeras). Bildsektionen ska se färdig ut: 2–3 illustrationer som inline-SVG med motiv som hör till ämnet (t.ex. hus, träd, människor som enkla former), `role="img"` och `aria-label`, och en `<figcaption>` med saklig text. Aldrig en tom ruta med "Bild kommer här". Bara om beställningen ber om egna bilder: låt ägaren ladda upp dem:
```js
const r = await fetch('./files', { method: 'POST', headers: { 'X-Filename': file.name, 'Content-Type': file.type }, body: file });
const { id } = await r.json();          // RÅ body här – inte FormData
await fetch('./data/images', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ bild_id: id, text: alt }) });
// <img src={`./files/${b.data.bild_id}`} alt={b.data.text} />
```
Visa uppladdningen bara för ägaren: `GET ./me` → `roller.includes('ägare')`.

**Tillgänglighet:** en `<h1>`, sedan `<h2>` i ordning; alt-text på bilder; kontrast minst 4.5:1; länkar med begriplig text ("Läs mer om …", inte "Klicka här"); fungerar på mobil (en kolumn under 700px).

**Fallgropar:** utvecklartext på sidan ("innehållet hämtas från content.js"); externa typsnitt eller iframes (YouTube, kartor – använd en vanlig länk); engelska rubriker som "About" och "Contact".

**Checklista:** [ ] varje sektion som beställningen nämner [ ] ingen lorem ipsum eller påhittade kontaktuppgifter [ ] inga externa resurser [ ] rubrikordning och alt-texter [ ] mobilvy.
