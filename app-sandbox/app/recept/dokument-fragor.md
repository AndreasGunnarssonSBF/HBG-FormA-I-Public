# Byggrecept: frågor till dokument (PDF + embeddings)

**package.json:** `"pdfjs-dist": "^4.7.76"` i dependencies (annars failar bygget).

**Filer:** src/App.jsx (uppladdning → status → frågefält → svar med källor), src/pdf.js, src/search.js, src/ai.js (askAI enligt AI-ANROP).

**1. Läs PDF:en (lazy, först när en fil valts):**
```js
const pdfjs = await import('pdfjs-dist');
pdfjs.GlobalWorkerOptions.workerSrc = (await import('pdfjs-dist/build/pdf.worker.min.mjs?url')).default;
const pdf = await pdfjs.getDocument({ data: await file.arrayBuffer() }).promise;
for (let page = 1; page <= pdf.numPages; page++) {
  const t = (await (await pdf.getPage(page)).getTextContent()).items.map(i => i.str).join(' ');
  // dela t i stycken om ca 800 tecken: { page, text }
}
```
Har nästan alla sidor under ca 30 tecken är PDF:en inskannad: skicka filen till ./ai/dokument med `FormData` (`fd.append('file', file)`, ingen Content-Type-header) och använd svarets `text` (sidnummer saknas då – skriv "sida okänd").

**2. Embeddings, 32 stycken per anrop:**
```js
const r = await fetch('./ai/embed', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ input: batch.map(b => b.text) }) });
const vectors = (await r.json()).data.map(d => d.embedding);
const cos = (a, b) => { let s=0, x=0, y=0; for (let i=0;i<a.length;i++){ s+=a[i]*b[i]; x+=a[i]*a[i]; y+=b[i]*b[i]; } return s/Math.sqrt(x*y); };
```
**3. Fråga:** embedda frågan, ta de 4 bästa styckena, skicka till ./ai/chat med instruktionen "Svara bara utifrån utdragen. Ange källa som [sida N]. Står svaret inte där: säg att dokumentet inte tar upp det." Visa svaret och vilka sidor det bygger på.

Index hålls i minnet (useState); spara inte dokumentets text i ./data om ingen bett om det. Skriv i appen: "Dokumentet behandlas lokalt på organisationens server."

**Fallgropar:** glömd dependency-rad; statisk import av pdfjs; alla stycken i ett enda embed-anrop (tak 200 000 tecken); fråga innan indexeringen är klar (inaktivera fältet, visa "Läser sida 3 av 12 …").

**Checklista:** [ ] [sida N] i svaren [ ] förloppsindikator [ ] fel på svenska [ ] inskannad PDF hanteras.
