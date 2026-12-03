# presidio – igenkänning av personuppgifter

`presidio-analyzer` och `presidio-anonymizer` (`mcr.microsoft.com/presidio-*:2.2.362`) körs på det interna nätet `pii-net`. `recognizers.yml` lägger till svenska mönster, bland annat personnummer (`SE_PERSONNUMMER`) och svenska telefonnummer (`SE_TELEFONNUMMER`).

*README skriven 2026-11-21 i kodgenomgången.*

## Var maskningen sker
1. **Snabba vägen, lokalt:** `pii.py` i app-sandbox och policy maskar innan något skickas till en molnmodell.
2. **Reservvägen, som stänger vid fel:** LiteLLM:s guardrail i `litellm/config.yaml` anropar presidio här.

**En entitet måste stå på alla tre ställena:** `recognizers.yml`, `pii.py` och `litellm/config.yaml`. Annars maskas den när allt fungerar men inte när den lokala maskningen fallerar, alltså precis när det behövs. Ett test jämför listorna.

## Medvetna begränsningar
- **`PERSON` (namn) maskas inte.** Engelsk NER tog vanliga svenska ord för namn, och `<PERSON>` hamnade i genererad kod (LOGG #67). Klassningen styr personuppgifter till den lokala modellen.
- **Telefonmönstren** kräver en inledande `0` eller `+46` och förbjuder en siffra direkt före eller efter. Annars äter de personnummer och belopp.

## Prov
`app-sandbox/tests/e2e_pii_telefon.py` (mot de riktiga sidovagnarna).
