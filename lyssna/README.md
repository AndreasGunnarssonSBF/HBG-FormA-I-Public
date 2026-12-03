# lyssna – FormA(I):s mötesbot för Teams

Går med i ett Teams-möte som gäst (Chromium via playwright, PulseAudio och ffmpeg), spelar in ljudet, transkriberar med whisper (`WHISPER_URL`) och mejlar transkriptet till den som beställde. Människor når den bara via policy-sidan `/moten`, som ligger bakom Entra-SSO och funktionsflaggan "moten".

*README skriven 2026-11-21 i kodgenomgången. Mer finns i SUPPORT_UNDERLAG §3 och i minnet `project_lyssna_motesbot`.*

## Drift
- **Var den körs:** på servern, startad med de fem compose-filerna plus `-f deploy/lyssna/compose.lyssna.yml`.
- **Ingen publik adress:** ingen Traefik-router, ingen tunnel-ingress och ingen DNS-post.
- **Tak:** ett möte åt gången, `cpus: 2.0`, `mem_limit: 3g`. Healthcheck `GET /halsa` (`{ok, sink, aktiva, max_samtidiga}`).
- **Starten:** `start.sh` startar skärm, sedan ljud, sedan API.
- **Data:** volymen `lyssnadata` (`LYSSNA_DATA`). Ljudet tas bort när det har blivit text, men transkripten har ingen gallringsfrist (F-GDPR-01).

## Kända fällor (minnet `reference-teams-bot-gastjoin`)
- Botens namn får bara innehålla bokstäver, siffror, mellanslag och `- ' . _ @`.
- Join-knappen kan vara inaktiverad, och `fill()` triggar inte React.
- Chatten går inte fram, och boten märker inte alltid att mötet har slutat.

## Tester
`tests/test_lyssna.py`, med 44 tester per 2026-11-21. Täckningen är 56 %, och `teams.py` samt `session.py` har lägst täckning.

## Konfiguration
`LYSSNA_DATA`, `WHISPER_URL`, `WHISPER_MODEL` (måste matcha `WHISPER__MODEL` i bas-composen) samt `LYSSNA_SMTP_*` och `LYSSNA_MAIL_FROM`.
