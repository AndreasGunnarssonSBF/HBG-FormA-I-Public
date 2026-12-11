# Byggrecept: gäller ALLA appar

1. KRAVLISTA FÖRST. Skriv beställningens krav som en numrerad lista i en kommentar överst i src/App.jsx. Bygg varje punkt, inget mer. Egna tillägg får aldrig ersätta ett krav. Kontrollera listan innan du avslutar.
2. TESTDATA. Säger beställningen "testdata", "exempeldata" eller "påhittade": lägg 5–10 påhittade poster i src/data/testdata.js och spara dem i ./data när samlingen är tom (se seed nedan). Inga riktiga namn; använd roller ("Handläggare 1", "Lokal A").
3. DATUM. Använd bara dessa hjälpare (src/dates.js). Använd ALDRIG toISOString() för en dag, och jämför aldrig Date mot sträng.
```js
export const toIsoDate = d => `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
export const parseIsoDate = s => { const [y,m,d] = s.split('-').map(Number); return new Date(y, m-1, d); };
export const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate()+n); return x; };
```
Jämför 'ÅÅÅÅ-MM-DD' med 'ÅÅÅÅ-MM-DD' (strängar), eller Date med Date.
4. FILER: ./files tar RÅ body (`headers: {'X-Filename': file.name, 'Content-Type': file.type}, body: file`). ./ai/transcribe och ./ai/dokument tar FormData med fältet 'file'. Blanda inte ihop dem.
5. SEED (en gång, när samlingen är tom):
```js
const rows = (await (await fetch('./data/items')).json())?.records ?? [];
if (rows.length === 0) await fetch('./data/_batch', { method:'POST', headers:{'Content-Type':'application/json'},
  body: JSON.stringify({ operationer: TESTDATA.map(d => ({ op:'skapa', samling:'items', data:d })) }) });
```
6. SVENSKA I GRÄNSSNITTET: Spara, Avbryt, Ta bort, Ändra, Sök, Filtrera, Ladda ner, Ladda upp, Kopiera, Rensa, Skicka, Laddar …, Inga poster än. Aldrig "Submit", "Loading", "Delete", "Dashboard"-rubriker på engelska. Läs igenom alla strängar efter stavfel (å, ä, ö).
7. NAMN I KODEN: funktioner, variabler, komponenter, filnamn och fältnamn på engelska (`clearForm`, `downloadCsv`, `groups`) – bara texten användaren ser är på svenska. Skriv aldrig å, ä eller ö i ett namn i koden. Svenska namn i plattformens exempel ovan (arenden, belopp, titel) är bara illustrationer – välj egna engelska namn. Plattformens fasta namn skrivs exakt: ./data, _sammanstall, grupp, summa, records, grupper, op:'skapa'. Ett namn är ett ord utan mellanslag. Kontrollera att varje `onClick={x}`, `onChange={x}` och varje anrop pekar på en funktion som är definierad med exakt samma namn.
8. Fel visas som en vänlig svensk rad med "Försök igen", aldrig som rå felkod.
9. TILLGÄNGLIGHET: varje fält har `<label htmlFor>`; grupper av radioknappar/kryssrutor i `<fieldset><legend>`; ett val = radioknappar med gemensamt `name`, flera val = kryssrutor. Grå text minst `#595959` på vitt (aldrig #999/#9ca3af). Ta aldrig bort fokusmarkeringen (`outline: none`) utan en synlig ersättning.
10. FÄRGER som CSS-variabler på `:root` (`--bg`, `--text`, `--card`) och `body { background: var(--bg) }` – inte bara på en behållare med maxbredd.
