# E2E-sviterna för Skapa / app-sandbox

Fyra skript som legat otrackade på servern sedan bygg-arbetet i juni–juli 2026 och
lagts in i repot 2026-09-08. De testar det som enhetstesterna **inte kan** visa:
att en app faktiskt genereras av en riktig modell, byggs, och att dess runtime och
grindar fungerar.

## Det viktigaste: de körs INNE i containern

Alla fyra når `localhost:8090` (app-sandbox själv), och två av dem behöver dessutom
tjänstenamn på `formai-net` (`ollama:11434`, `policy:8000`). `e2e_suite.py` och
`bench.py` **importerar app-sandbox egna moduler** (`app.main.reg`, `app.generate`).

**Från värden fungerar de inte.** Kör dem så här:

```bash
docker exec -e AK=<admin-nyckel> formai-app-sandbox-1 python3 /app/scripts/e2e_suite.py
```

`AK` är admin-nyckeln (samma som `X-Admin-Key`). Den läses ur miljön — **skriv den
aldrig i skripten**, de ligger i git.

## Vad var och en gör

| Skript | Frågan den svarar på |
|---|---|
| `e2e_suite.py` | Fungerar det som ska fungera? Generering, bygge, `./data` CRUD, `./files` (byte-perfekt), `./me` via båda identitetshuvudena, `./ai/chat`, hela delningsflödet, och att öppna lanen får bädda in iframes |
| `e2e_suite_b.py` | Håller grindarna? Klassningsmatrisen, tom app faller, JS-krasch faller, externt `<script>` i main-frame faller, påhittat npm-paket nekas, **dataisolering mellan appar**, och reparationsloopen |
| `e2e_repair.py` | Reparationsloopen ensam — lättare att köra om när man petar på prompten |
| `bench.py` | Vilken byggmodell ska vi ha? Samma prompt mot flera modeller, `keep_alive: 0` mellan varven så man mäter modellen och inte GPU-cachen |

**Svit B är den som är lätt att underskatta.** Den testar sådant som är *tyst* när
det slutar fungera: att app B inte kan läsa app A:s data, och att iframe-isoleringen
inte har ett hål bredvid sig i form av ett externt script i main-frame. Ingen
användare rapporterar de felen — de rapporteras av en incident.

## Två saker att veta innan du kör

**De lämnar spår.** Apparna `e2e-suite-*` och `e2e-b-*` ligger kvar i sandboxen
efteråt. Städa dem om de är i vägen.

**De kostar riktiga modellanrop och riktig GPU-tid.** `bench.py` laddar tre modeller
i tur och ordning på en GPU som normalt håller `qwen3.8:27b` — kör den inte mitt i
en arbetsdag utan att veta att plattformen står still under tiden.
