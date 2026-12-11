# Byggrecept: bokning / kalender / schema

**Filer:** src/App.jsx (vyval), src/dates.js (från gemensamt), src/components/WeekView.jsx, src/components/BookingForm.jsx, src/data/testdata.js, formai-datamodell.json.

**Datamodell** (samling `bookings`): `{ resource, date:'ÅÅÅÅ-MM-DD', start:'HH:MM', end:'HH:MM', title }`. Resurser som konstant i src/data/resources.js om inte beställningen säger att de ska kunna ändras (då samling `resources`).

**Veckan:** måndag som första dag.
```js
const startOfWeek = d => addDays(d, -((d.getDay() + 6) % 7));
const days = Array.from({length: 7}, (_, i) => addDays(startOfWeek(selected), i));
const r = await fetch(`./data/bookings?date__gte=${toIsoDate(days[0])}&date__lte=${toIsoDate(days[6])}&limit=500`);
```
Dagnamn: `['Måndag','Tisdag','Onsdag','Torsdag','Fredag','Lördag','Söndag']`. Knappar: "Föregående vecka", "Idag", "Nästa vecka". Visa veckonummer bara om du räknar ISO-vecka rätt.

**Krock:** samma resurs, samma datum och tiderna överlappar:
```js
const hasConflict = b => bookings.some(x => x.data.resource === b.resource && x.data.date === b.date
  && b.start < x.data.end && x.data.start < b.end && x.id !== b.id);
```
'HH:MM' jämförs som strängar (nollutfyllda). Visa varningen vid formuläret INNAN POST, och kontrollera också att end > start. Bokas en dag utanför visad vecka: hämta den dagens bokningar först (`./data/bookings?date=${b.date}&resource=${encodeURIComponent(b.resource)}`) och kontrollera mot dem.

**Veckovyn:** varje cell är en `<button>` med `aria-label` ("Lokal A, måndag 8 dec"); klick öppnar formuläret med den dagen och resursen ifyllda. Seeda testdata en gång (`const seeded = useRef(false)`), annars dubblas den i React StrictMode.

**Testdata:** skapa datum relativt idag (`toIsoDate(addDays(new Date(), n))`) så att de syns i aktuell vecka.

**Fallgropar:** `new Date('2026-03-02')` tolkas som UTC; `toISOString().slice(0,10)` ger fel dag efter kl. 23/24 lokal tid. Lagra aldrig Date-objekt i ./data. Avbokning = DELETE ./data/bookings/<id> efter `confirm('Vill du avboka?')`. Ska regeln om fullbokat inte gå att fuska med och SERVERFUNKTIONER finns i prompten: kontrollera där.

**Checklista:** [ ] veckan börjar på måndag [ ] krockvarning fungerar [ ] testdata syns i denna vecka [ ] allt sparas i ./data [ ] all text på svenska.
