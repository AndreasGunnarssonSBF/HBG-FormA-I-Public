# Byggrecept: verktyg i webbläsaren (QR, räknare, CSV-tvätt, konverterare)

Allt sker i webbläsaren, offline. Ingen ./data, ingen AI, om beställningen inte ber om att spara eller dela.

**QR-kod** (`"qrcode": "^1.5.4"` i dependencies) – använd bild, inte villkorsrenderad canvas:
```js
import QRCode from 'qrcode';
const [url, setUrl] = useState('');
useEffect(() => {
  if (!text.trim()) { setUrl(''); return; }
  QRCode.toDataURL(text, { width: size, margin: 2, errorCorrectionLevel: 'M' }).then(setUrl).catch(() => setUrl(''));
}, [text, size]);
// {url && <img src={url} alt="QR-kod" />}  <a href={url} download="qr-kod.png">Ladda ner PNG</a>
```
Måste du rita på canvas: rendera `<canvas>` ALLTID (dölj med CSS när den är tom) eller rita i en callback-ref – aldrig i en useEffect som kör innan canvasen finns.

**Filer in och ut:**
```js
const text = await file.text();                         // läsa CSV/text lokalt
const blob = new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' });
const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: 'resultat.csv' });
a.click(); URL.revokeObjectURL(a.href);
```
Svensk CSV: avgränsare `;`, decimalkomma. Tolka både `;` och `,` vid inläsning.

**Historik** ("senaste fem"): useState räcker inom besöket; ska den finnas kvar mellan besök → ./data, inte localStorage.

**Utskrift:** knapp "Skriv ut" → `window.print()` och `@media print { .no-print { display:none } }`.

**Fallgropar:** extern QR-tjänst eller bild-URL (blockeras av CSP); paket som inte finns; tal ur `<input>` är strängar (`Number(v)`); `toFixed` ger punkt – använd `toLocaleString('sv-SE')`.

**Checklista:** [ ] fungerar utan internet [ ] varje funktion i beställningen [ ] nedladdning fungerar [ ] tomt fält ger ingen krasch [ ] svensk text.
