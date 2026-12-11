# Byggrecept: dashboard med nyckeltal och diagram

**Filer:** få och tydliga – src/App.jsx, src/Chart.jsx, src/testdata.js, src/dates.js. Fler filer bara om beställningen kräver det.

**Data – välj EN väg och håll dig till den:**
- **Standard (visa nyckeltal):** 30–60 påhittade rader i `src/testdata.js` som en array, t.ex. `{ category, unit, date:'ÅÅÅÅ-MM-DD', count, amount }`. Räkna nyckeltal och diagram direkt i minnet med `filter`/`reduce` – ingen server behövs. Samma fältnamn överallt: läser du `r.amount` ska testdatan ha `amount`.
- **Bara när appen ska SPARA nya rader** (formulär, import): lagra i `./data/<samling>`, seeda testdatan med _batch när samlingen är tom, och hämta summor från servern:
```js
const filter = category ? `&category=${encodeURIComponent(category)}` : '';
const byCategory = await (await fetch(`./data/events/_sammanstall?grupp=category&summa=amount`)).json();
const byMonth = await (await fetch(`./data/events/_sammanstall?grupp=date:manad&summa=amount${filter}`)).json();
// byMonth.grupper = [{ grupp:'2026-07', antal, summa:{ amount } }], byMonth.totalt
// Grupperna kommer sorterade på antal (flest först), inte på tid: sortera månaderna själv.
const months = [...(byMonth?.grupper ?? [])].sort((a, b) => String(a.grupp).localeCompare(String(b.grupp)));
```
Filtret per kategori är en `<select>` med "Alla kategorier" först; byte av val hämtar om.

**Diagram utan bibliotek (säkrast):** staplar som `<div style={{width: `${100*v/max}%`}}>` eller en inline `<svg viewBox="0 0 600 240">` med `<rect>`/`<polyline>`. Vill du ha bibliotek: `"recharts": "^2.12.7"` i dependencies och ResponsiveContainer med fast höjd (`height={260}`).

**Nyckeltalskort:** en array som renderas med `map`, varje kort med en rubrik:
```js
const kpis = [
  { label: 'Total omsättning', value: total, unit: 'kr', change: percentChange(total, previousTotal) },
  { label: 'Antal ärenden', value: count, unit: '', change: percentChange(count, previousCount) },
];
```
Rubrik (`label`) + stort tal + jämförelse räknad ur testdatan ("+12 % mot förra månaden") – aldrig hårdkodade procent. Tal formateras med `toLocaleString('sv-SE')`; belopp med " kr".

**Fallgropar:** diagram i en behållare utan höjd (blir osynligt); månadsetiketter på engelska (använd `['jan','feb','mar','apr','maj','jun','jul','aug','sep','okt','nov','dec']`); division med noll när totalt är 0; tom data ska ge "Ingen data för valt filter".

**Fallgrop:** varje variabel deklareras (`const`/`let`) innan den används; summera aldrig in i en odeklarerad variabel.

**Checklista:** [ ] varje nyckeltal och diagram som beställningen nämner [ ] filtret gäller nyckeltalen och tidsdiagrammet (lägg `${filter}` på de anropen) [ ] testdata syns direkt [ ] svenska etiketter och talformat.
