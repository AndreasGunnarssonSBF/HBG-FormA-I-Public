# Tredjepartskomponenter

FormA(I):s egen kod är under [EUPL-1.2](LICENSE). Plattformen kör också komponenter från andra,
med egna licenser. Listan gäller standardinstallationen (genomgången 2026-12); bekräfta
villkoren själva innan drift – licenser ändras mellan versioner.

## Modeller

| Modell | Används till | Licens |
|---|---|---|
| Qwen3 (`qwen3:4b`, provläget) | lokal språkmodell | Apache-2.0 |
| `qwen3.8:27b` (GPU-läget, förval) | lokal språkmodell | Apache-2.0 (licenslagret i Ollamas register) |
| KB-Whisper large (KBLab, CTranslate2-konvertering) | tal till text | Apache-2.0 |
| multilingual-e5-large (intfloat) | embeddings (sökning) | MIT |

Väljer ni en annan lokal modell (`FORMAI_LOKAL_MODELL`) gäller dess licens.
Molnmodeller (om ni slår på dem) styrs av ert avtal med leverantören.

## Images och tjänster

| Komponent | Licens | Att tänka på |
|---|---|---|
| Traefik | MIT | |
| LiteLLM | MIT (öppna delen) | enterprise-funktionerna har egen licens och används inte |
| Ollama | MIT | |
| PostgreSQL | PostgreSQL License | |
| Redis 7.4 (inloggningens sessioner) | RSALv2 / SSPLv1 | fritt för intern användning; begränsningen gäller att sälja Redis som tjänst. Valkey (BSD) är en ersättare om ni hellre vill ha en OSI-licens |
| oauth2-proxy | MIT | |
| Microsoft Presidio | MIT | |
| speaches (Whisper-servern) | MIT | |
| text-embeddings-inference | Apache-2.0 | |
| BusyBox | GPL-2.0 | används bara för att skapa nät vid start |
| n8n (valfri, profilen `n8n`) | Sustainable Use License | inte öppen källkod i OSI-mening; intern användning är tillåten |

## Typsnitt

| Typsnitt | Hur | Licens |
|---|---|---|
| Roboto | byggs in i gränssnittet från `@fontsource/roboto` och serveras från er egen server (ingen Google Fonts) | SIL Open Font License 1.1 |
| Archivo | bara namngivet som förstahandsval för rubriker; följer inte med – finns det inte på datorn används Roboto | SIL Open Font License 1.1 |

Vill ni ha er egen typografi: lägg typsnittet först i `font-family` i `forma-ui/src/index.css`
och kontrollera att licensen tillåter webbanvändning.

## Paket

Python- och npm-beroendena står i respektive tjänsts `requirements.lock` och
`package-lock.json`. De är övervägande MIT, BSD och Apache-2.0. Kör en licensgenomgång med
era egna verktyg om er organisation kräver det (t.ex. `pip-licenses`, `license-checker`).
