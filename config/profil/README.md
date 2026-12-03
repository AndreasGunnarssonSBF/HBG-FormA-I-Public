# Kommunprofilen: logotyp och palett

Gränssnittet läser filerna här när det körs, via policy (`/profil`). Samma image fungerar
alltså för alla kommuner. Namn, ort och mejldomäner sätts i `.env` (`FORMAI_ORG_*`).
Efter en ändring här: starta om policy (`docker compose … up -d policy`, med alla `-f`).

| Fil | Valfri | Vad |
|---|---|---|
| `logotyp.svg` eller `logotyp.png` | ja | Visas i toppmenyn på en kvadratisk ruta i accentfärgen (40×40 px). Saknas filen visas ingen ruta. |
| `palett.json` | ja | Ersätter färger i gränssnittet och på de serverrenderade sidorna. Saknas filen gäller standardpaletten. |

## palett.json

Samma rollnamn som CSS-variablerna i `forma-ui/src/index.css`, med hexvärden. `ljus` gäller
ljust läge och de serverrenderade sidorna, `mork` gäller mörkt läge.

```json
{
  "ljus": {"accent": "#1B365D", "accent-dk": "#12243D", "band": "#1B365D", "ink": "#1B365D"},
  "mork": {"accent": "#C3D7EE"}
}
```

Bara namn med små bokstäver, siffror och bindestreck och värden som `#RRGGBB` godtas.
Allt annat hoppas över. Kontrollera kontrasten själva: tjänsten omfattas av DOS-lagen och
ska klara WCAG 2.1 AA (4,5:1 för text).
