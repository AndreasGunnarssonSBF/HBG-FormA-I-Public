# config/ — mallar & policy-regler

Monteras i policy-tjänsten (`./config:/app/config:ro` i `docker-compose.yml`).
Innehåller mallar och regler för `project.md`-grinden och dataklassningen.

## Tänkt innehåll

- **Mallar (F-06):** startpunkter med förifylld `project.md` per apptyp —
  16 pilotmallar (se `mallar/index.yaml` och `Nya Pilotmallar för Vibe Coding.md`;
  ersatte 2026-06-07/09 de fyra ursprungliga exempelmallarna).
- **Gallring:** `gallring.yaml` — hur länge varje uppgiftsslag sparas och vad som
  raderas när fristen gått ut. Fristerna sätts av DS-admins på `/gallring` och sparas
  som override i projekt-volymen; filen här är baseline och gallrar ingenting.
- **Klassningsregler (F-11/F-12):** mappning dataklass → tillåtna modeller
  (känslig → endast `formai-coder`; öppen → moln/frontier tillåts).

Se `Kravspec_Byggare.md` (avsnitt 3.1, 3.2) och `Plan_Lokalt_arbete.md` (steg 3-4).
