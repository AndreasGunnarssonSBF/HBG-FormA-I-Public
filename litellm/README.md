# litellm – AI-gatewayen

Allt prat med AI-modeller passerar här. Gatewayen sköter loggning, budget per virtuell nyckel, modellval och den PII-guardrail som stänger vid fel (fail-closed). Konfigurationen finns i `config.yaml`. Postgres (`DATABASE_URL`) håller nycklar, budgetar och kostnadsloggar.

*README skriven 2026-11-21 i kodgenomgången.*

## Modellerna (se `config.yaml`)

| Namn | Var | Får användas för |
|---|---|---|
| `formai-coder` | lokalt (ollama, Qwen3.8-27B på GPU) | allt, och **det enda** för intern information, personuppgifter och känsligt (beslut 2026-08-31) |
| `formai-cloud` | **OpenAI, USA, trots namnet** | bara öppen information. Namnet används i klassningen och byts inte nu |
| `formai-frontier` | Anthropic (Claude) | öppen information, admin-val. Är också **reserv för formai-cloud** sedan 2026-11-20 (medvetet) |
| `formai-embed`, `formai-image`, `formai-tts` | se config | RAG, bilder, tal |

Klassningen avgör vilken modell som får väljas: policy (`classification.py`) och app-sandbox (`generate.py`) gör det före anropet. Nycklar för känsliga integrationer får bara `formai-coder`.

## PII-maskning, tre ställen som måste hållas lika
`presidio/recognizers.yml`, `pii.py` (i app-sandbox **och** policy, den snabba vägen) och guardrailen i `config.yaml` (reservvägen som stänger vid fel). Ett test jämför listorna. `PERSON` maskas medvetet inte, se LOGG #67.

## Nåbarhet
- Internt: `http://litellm:4000` på formai-net.
- Publikt: `https://forma.<domän>/gateway/v1/…` (routern `formapi`). **Bara `/v1/` släpps igenom** sedan kodgenomgången (F-SAK-11), så admin-delen (`/ui`, `/key/*`) nås inte utifrån.

## Hemligheter
`LITELLM_MASTER_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `AZURE_API_*` och `DATABASE_URL`. Leverantörsnycklarna delas i dag med Claude Code och Eneo, se minnet `project_delade_provider_nycklar`.
