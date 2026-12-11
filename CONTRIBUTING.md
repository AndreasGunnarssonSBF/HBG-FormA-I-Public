# Bidra till FormA(I)

FormA(I) är en kodbas för alla som kör den. Det som skiljer en kommun från en annan ligger i
konfigurationen (`.env`, `config/`, `config/profil/`), aldrig i en egen gren av koden. Håll det
så: en ändring som bara behövs hos er ska bli en inställning, inte ett undantag i koden.

## Ärenden

- **Fel:** beskriv vad du gjorde, vad som hände och vad du väntade dig, och vilken version.
- **Idéer:** berätta om behovet först, lösningen sedan. Fråga gärna innan du lägger tid på en
  större ändring.
- **Säkerhet:** aldrig i ett publikt ärende – se [SECURITY.md](SECURITY.md).

## Pull requests

1. En ändring per PR, med en beskrivning av varför.
2. Proven ska gå igenom. Python-tjänsterna provas i sin egen image utan nät:
   ```bash
   docker build -t prov/policy policy
   docker run --rm --network none -v "$PWD:/repo:ro" -w /repo/policy prov/policy \
     sh -c "pip install -q pytest pytest-asyncio httpx && python -m pytest tests -q -p no:cacheprovider"
   ```
   Gränssnittet: `cd forma-ui && npm ci && npm test && npm run build`.
3. Ny funktion = nytt prov. Rättat fel = ett prov som hade fångat det.
4. **Golvet för dataskyddet ändras inte:** personuppgifter och intern information stannar på
   den lokala modellen, publika appar kräver öppen klass, ingen kommer in utan inloggning och
   utbildning. En PR som sänker något av det tas inte in; en som skärper gärna.
5. Ingen organisation, domän, person eller nyckel i koden. Adresser kommer ur `FORMAI_DOMAIN`,
   namn ur kommunprofilen (`FORMAI_ORG_*`). Paketvakten (`python3 tools/skanna_paketet.py`,
   workflowen `Paketvakt`) spärrar riktiga id, publika IP-adresser och personmejl. Era egna
   namn och domäner kan ni lägga som Actions-hemligheten `PAKETVAKT_MONSTER` (ett reguljärt
   uttryck), så spärrar den dem också utan att de står i repot.
6. Nya miljövariabler dokumenteras i `env.example` med `[KRÄVS]` eller `[VALFRI]`.

## Språk

Koden, kommentarerna och dokumentationen är på svenska, liksom gränssnittet. Skriv så att en
kollega utan bakgrund förstår varför koden ser ut som den gör.

## Licens

Bidrag tas in under [EUPL-1.2](LICENSE), samma licens som resten av projektet.
