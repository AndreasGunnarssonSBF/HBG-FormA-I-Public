# Byggrecept: formulär + lista / register / logg

Gäller anmälan, ärenden, avvikelser, inventering, beslutslogg, överlämning, ordlista.

**Filer:** src/App.jsx (flikar "Ny anmälan" / "Alla anmälningar" via useState), src/components/ReportForm.jsx, src/components/ReportList.jsx, formai-datamodell.json, ev. formai-behorighet.json.

**Datamodell:** en samling med beställningens fält; fältnamnen på engelska, valen och etiketterna som beställningen skriver dem. `status` med val och standard om listan ska bockas av:
```json
{ "samlingar": { "reports": { "falt": {
  "title": { "typ": "text", "krav": true, "max": 200 },
  "category": { "typ": "text", "val": ["IT","Lokaler","Övrigt"] },
  "status": { "typ": "text", "val": ["ny","pågår","klar"], "standard": "ny" } } } } }
```

**Spara:**
```js
const r = await fetch('./data/reports', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(form) });
if (!r.ok) { setError((await r.json()).detail ?? 'Det gick inte att spara.'); return; }
```
Töm formuläret, visa "Tack! Anmälan är skickad." och ladda om listan.

**Lista:** `GET ./data/reports?order=created_at&order_dir=desc&limit=500` → `records ?? []` (utan `limit` kommer bara de 100 senaste; taket är 1000). Fältvärden ligger i `p.data.title`. Filter i adressen (`?status=ny`, `?q=skrivare`), inte genom att hämta allt. Statusbyte: PUT med HELA `{...p.data, status}`. Datum visas med `new Date(p.created_at).toLocaleDateString('sv-SE')`.

**Behörighet:** säger beställningen att bara vissa ska läsa ("bara handläggare", "mina ärenden"): skriv formai-behorighet.json (regel `inlamning` eller `egna`) och visa tack-text i stället för tom lista. Filtrera ALDRIG på e-post i webbläsaren.

**Fallgropar:** läsa `p.title` i stället för `p.data.title`; PUT med bara ett fält (raderar övriga); localStorage i stället för ./data; personnummerfält som ingen bett om.

**Checklista:** [ ] alla fält från beställningen finns [ ] krav-fält valideras med svensk text [ ] tomt läge "Inga anmälningar än" [ ] testdata om beställningen ber om det [ ] lista uppdateras efter spara.
