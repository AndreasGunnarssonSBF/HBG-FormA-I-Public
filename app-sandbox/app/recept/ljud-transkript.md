# Byggrecept: ljud → transkript → sammanfattning

**Filer:** src/App.jsx (uppladdning → transkript → sammanfattning), src/ai.js (askAI och parseJson enligt AI-ANROP).

**1. Skicka filen som FormData med fältet 'file'** (inte rå body, inte JSON, ingen egen Content-Type-header, alltid relativ sökväg):
```js
const fd = new FormData();
fd.append('file', file);
const r = await fetch('./ai/transcribe', { method: 'POST', body: fd });
if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail ?? 'Transkriberingen misslyckades.');
const { text, segments = [] } = await r.json();
```
`<input type="file" accept="audio/*,video/*">`. Långa filer tar flera minuter: visa "Transkriberar … det kan ta några minuter" och inaktivera knappen.

**2. Visa transkriptet med tidsstämplar:**
```js
const mmss = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
segments.map(seg => <p key={seg.start}><span className="time">{mmss(seg.start)}</span> {seg.text}</p>)
```
Det finns INGEN talaridentifiering: inga "Talare 1", inget `speaker`-fält.

**3. Sammanfatta** med askAI och be om JSON `{"summary":"…","decisions":["…"],"actions":["…"]}`, läs med parseJson och visa tom lista som "Inga beslut hittades". Är texten längre än ca 20 000 tecken: sammanfatta delar om 15 000 tecken var för sig och sedan delsammanfattningarna tillsammans. max_tokens högst 2048.

**4. Visa** rubrikerna "Sammanfattning", "Beslut", "Åtgärder" på svenska, en kopiera-knapp per del och raden "🔒 Ljudet behandlas lokalt med svensk Whisper – ingen ljuddata lämnar servern."

**Fallgropar:** `body: file` (rå body hör till ./files, inte hit); `headers: {'Content-Type': 'multipart/form-data'}` (förstör boundary – sätt ingen header); absolut adress till whisper; påhittade talarnamn; transkriptet sparat i ./data utan att någon bett om det.

**Checklista:** [ ] FormData 'file' [ ] mm:ss-tider [ ] laddningsindikator [ ] sammanfattning, beslut och åtgärder från AI [ ] lokal-raden visas.
