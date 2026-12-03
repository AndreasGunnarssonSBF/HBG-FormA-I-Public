# forma-ui — FormA(I):s egna bygg-GUI (spår B)

Statiskt SPA (Vite + React + TypeScript + Tailwind) som ersätter bolt.diy-frontend.
Exempelbys profil. Återanvänder backend (app-sandbox, LiteLLM, policy) — se
[`../PLAN_B_eget_GUI.md`](../PLAN_B_eget_GUI.md) och DRIFTSATTNING_LOGG #34–#38.

**Status (2026-06-25):** B0–B4 klara och **LIVE** på `https://skapa.formai.example` (bakom dev basic-auth).
Hela frontend-loopen finns: landing → strömmande generering (`/generate` SSE) → live filträd + CodeMirror
→ "Kör på server" (bygg-poll). **Kvar:** preview-iframe på skapa (B4-rest), B5 (mallar/identitet/dela),
B6 (polish/a11y), riktig SSO vid cutover (B8).

## Exempelbys designtokens (verifierade mot kommun.example)
- Bordeaux (primär/stadsvapen): `#76232f`
- Rosa (sekundär/accentband): `#facad6`
- Ljusrosa (bakgrund): `#fff8fa`
- Accent-röd: `#ae0b05`

Definierade i [`tailwind.config.js`](tailwind.config.js). Lås mot organisationens brand-portal vid behov.

## Lokalt
```
npm install
npm run dev      # http://localhost:5174
npm run build    # -> dist/
```
Mot servern lokalt (dev): sätt `VITE_API_BASE` + `VITE_ADMIN_KEY` i en (ej committad) `.env`.
I drift behövs ingen nyckel i klienten — nginx proxar `/apps` och injicerar admin-nyckeln serverside.

## Drift (på skapa.formai.example, sida-vid-sida med bolt)
Via överlägget [`../deploy/skapa/compose.skapa.yml`](../deploy/skapa/compose.skapa.yml):
```
docker compose -f docker-compose.yml -f deploy/skapa/compose.skapa.yml up -d --build forma-ui
```
- Gate: **isolerad Traefik basic-auth** (`SKAPA_BASICAUTH` i serverns `.env`) — INTE oauth2-proxyn
  (skyddar forma:s login). Riktig SSO görs vid cutover (B8).
- nginx (denna container) proxar `/apps`→app-sandbox med `X-Admin-Key` från env (`ADMIN_KEY=${APP_SANDBOX_MASTER_KEY}`)
  och `/consent`→policy. Nyckeln når aldrig webbläsaren.
- Cloudflare DNS + tunnel-ingress för `skapa` är redan lagda (forma bevarad).

## Vägkarta (faser, se PLAN_B)
B0 scaffold ✅ · B2 `/generate`-SSE ✅ · B3 chat + filträd + kod-vy ✅ · B4 bygg + preview-iframe ⏳ (bygg klart,
preview-rest) · B5 mallar/dela/identitet/admin · B6 polish + a11y + code-split · B7 mätning · B8 cutover till
forma.formai.example (+ riktig SSO).
