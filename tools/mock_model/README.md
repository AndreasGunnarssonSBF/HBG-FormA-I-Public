# Mockad modell-server + lokal körning (utan GPU)

`server.py` är en OpenAI-kompatibel **mock** som ersätter vLLM vid lokal
utveckling. Den kräver ingen GPU och används av `docker-compose.local.yml`.

## Vad mocken svarar på

- `GET /v1/models` — listar modellen `Qwen3.6-27B-Instruct`.
- `POST /v1/chat/completions` — ekar tillbaka sista user-meddelandet.
- `POST /v1/images/generations` — returnerar en 1x1 PNG (b64).
- `GET /health`.

## Kör mocken fristående

```powershell
pip install -r requirements.txt
python server.py        # lyssnar på :8000
```

## Kör hela lokala stacken (mock + gateway + policy)

Från projektroten:

```powershell
docker compose -f docker-compose.local.yml up --build
```

Detta startar:

- `vllm` — mocken (ingen GPU)
- `litellm` — gatewayen på `localhost:4000` (config: `litellm/config.local.yaml`)
- `policy` — policy-tjänsten på `localhost:8000`

### Verifiera kedjan

```powershell
# Modell via gatewayen (gateway -> mock):
curl http://localhost:4000/v1/chat/completions `
  -H "Authorization: Bearer sk-local-master" `
  -H "Content-Type: application/json" `
  -d '{\"model\":\"formai-coder\",\"messages\":[{\"role\":\"user\",\"content\":\"hej\"}]}'

# Policy-tjänsten:
curl http://localhost:8000/health
curl http://localhost:8000/templates
curl -X POST http://localhost:8000/classification/decide `
  -H "Content-Type: application/json" -d '{\"klass\":\"känslig\"}'
```

Stoppa: `docker compose -f docker-compose.local.yml down`

> OBS: detta är endast för lokal test. Moln- och bildmodeller är inte med i den
> lokala gateway-configen — de testas separat med riktiga nycklar.
