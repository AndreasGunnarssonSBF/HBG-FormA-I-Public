# Byggrecept: enkät + sammanställning

**Filer:** src/data/questions.js (frågorna som konstant), src/components/Survey.jsx, src/components/Results.jsx, src/App.jsx (flikar "Svara" / "Resultat").

**Frågor:**
```js
export const QUESTIONS = [
  { id: 'f1', type: 'single', text: 'Hur nöjd är du med mötet?', options: ['Mycket nöjd','Ganska nöjd','Inte nöjd'] },
  { id: 'f2', type: 'multi', text: 'Vilka delar var bra?', options: ['Innehåll','Tid','Lokal'] },
  { id: 'f3', type: 'text', text: 'Övriga synpunkter' },
  { id: 'f4', type: 'scale', text: 'Hur nöjd är du totalt?', min: 1, max: 5, labels: ['Inte alls nöjd', 'Mycket nöjd'] },
];
```
Använd beställningens frågor ordagrant om de finns. `single` = radioknappar (ett svar), `multi` = kryssrutor, `scale` = radioknappar 1–5 där 1 är lägst och 5 högst; spara talet (`Number`), inte texten.

**Spara ett svar:** en post per inskick i samlingen `responses`, varje fråga som eget fält på toppnivå: `{ f1: 'Ganska nöjd', f2: ['Tid'], f3: '…' }`. Spara inte namn eller e-post (enkäten ska vara anonym om inte beställningen säger annat). Efter inskick: "Tack för ditt svar!" och dölj formuläret.

**Sammanställning:**
- Envalsfrågor: `GET ./data/responses/_sammanstall?grupp=f1` → `grupper: [{ grupp, antal }]`, `totalt`. Visa antal och procent (`Math.round(100*antal/totalt)`) som staplar med CSS-bredd.
- Skalfrågor: `GET ./data/responses/_sammanstall?medel=f4` → `grupper[0]?.medel?.f4` (`grupper` är tom innan någon svarat), visa med en decimal ("3,8 av 5") och fördelningen med `grupp=f4`.
- Flerval: hämta `./data/responses?limit=1000&offset=0` och räkna varje val i listan. Servern ger högst 1000 poster per anrop: kom det 1000, hämta nästa sida med `offset=1000` och så vidare.
- Fritext: visa svaren som lista, nyast först, utan avsändare.
- Visa "Inga svar än" när totalt är 0.

**Valfritt med AI:** knappen "Sammanfatta fritextsvaren" skickar fritexterna till ./ai/chat med askAI (AI-ANROP) och instruktionen "Sammanfatta synpunkterna i 3–5 punkter på svenska. Citera inga enskilda svar."

**Fallgropar:** spara alla svar i ett nästlat objekt (då kan _sammanstall inte gruppera); räkna procent på fel nämnare för flerval (dela med antal svarande, inte antal kryss); radioknappar utan gemensamt name; obligatoriska frågor utan svensk felrad.

**Checklista:** [ ] alla frågor från beställningen [ ] ett svar per inskick i ./data [ ] resultatvy med antal och procent [ ] inga personuppgifter samlas in [ ] svensk text överallt.
