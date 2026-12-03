# Härdningslager för tredjepartsimages (2026-11-21)

Leverantörens senaste image hade kvar kända sårbarheter (trivy, fixbara kritiska/höga) i
operativsystem- eller Python-paket. Varje mapp här bygger ett tunt lager ovanpå leverantörens
image, låst till digest i `FROM`, som bara uppdaterar paket — ingen funktion ändras.

| Mapp | Ovanpå | Vad lagret gör |
|---|---|---|
| `embeddings` | text-embeddings-inference (cpu) | Debian-säkerhetsuppdateringar |
| `presidio` | presidio-analyzer/-anonymizer 2.2.362 | Debian-uppdateringar + Python-paket (cryptography, urllib3 m.fl.) |
| `whisper` | speaches 0.8.3-cpu | Ubuntu-uppdateringar; webbgränssnittet av (`ENABLE_UI=false`), gradio och pillow borttagna; Python-paket uppgraderade |
| `postgres` | postgres 16.16 | Debian-uppdateringar; `gosu` borttagen, postgres körs direkt som `postgres` (ingen root) |
| `traefik-socket-proxy` | tecnativa/docker-socket-proxy v0.5.0 | Alpine-uppdateringar |

**Underhåll (månadsrutinen):** bygg om lagren utan cache (`docker compose … build --no-cache
--pull <tjänst>`), skanna med trivy och driftsätt. När leverantören släpper en ny version:
byt digest i `FROM`. Ett lager som inte längre behövs (leverantören är ren) tas bort och
tjänsten går tillbaka till `image:` i compose.
