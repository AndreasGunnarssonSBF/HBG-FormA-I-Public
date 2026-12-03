# Drift av FormA(I)

Allt nedan körs i installationskatalogen (`/opt/formai`). `COMPOSE_FILE` i `.env` håller
compose-filerna i rätt ordning, så `docker compose …` räcker – lägg aldrig till egna `-f`
(inloggningsfilen måste vara sist, annars loopar inloggningen).

## Vardag

```bash
docker compose ps                     # vad körs, och hälsan
docker compose logs -f --tail=100 policy
docker compose exec ollama ollama ps  # ligger modellen på GPU:n?
./verifiera.sh                        # hela kontrollen
```

Adminvyn i gränssnittet visar hälsovakten, kostnader, användare och appar.

## Uppdatera

```bash
git pull
./install.sh            # behåller .env, renderar konfigurationen på nytt, bygger och startar
./verifiera.sh --bygg
```

Läs `CHANGELOG.md` före uppdateringen. Integritetsvakten larmar efter en uppdatering – det är
väntat; godkänn den nya baslinjen i adminvyn när `verifiera.sh` är grön.

## Cron på värden

`install.sh` skriver två förslag. Läs dem och lägg in:

```bash
crontab crontab.forslag                                   # som driftanvändaren
sudo cp formai-byggnat.cron /etc/cron.d/formai-byggnat    # brandväggen för byggnätet (root)
```

| Jobb | När | Vad |
|---|---|---|
| `backup.sh` | 02:30 | säkerhetskopia av volymerna och databasen |
| `livscykelvakt.sh` | 03:15 | avvecklar övergivna appar (raderar aldrig) |
| `gallring.sh` | 03:30 | gallrar enligt `config/gallring.yaml` – gör inget förrän ni beslutat frister |
| `integritetsvakt.sh` | 06 och 18 | jämför mot baslinjen, larmar vid avvikelse |
| `sjalvlakning.sh` | var 2:a minut | startar om det som fastnat |
| `paminnelser.sh` | var 15:e minut | appars påminnelser |
| `beroendegranskning.sh` | måndagar | kända sårbarheter i beroendena |
| `gpu_vakt.sh` | varje minut (med GPU) | larmar om GPU:n tappas |
| `byggnat_brandvagg.sh` | var 5:e minut, root | byggnätet och funktionsnätet når inte värden |

Nya skript i `scripts/` måste vara körbara (`chmod +x`) – `install.sh` sätter det.

## Säkerhetskopior

`backup.sh` tar en konsistent kopia av allt som inte går att återskapa (SQLite via backup-API:t,
PostgreSQL via `pg_dump`) till `backup/natt/<datum>/` med en manifestfil.

En kopia på samma disk skyddar inte mot att servern försvinner. Gör minst ett av:
- **Krypterad kopia:** installera `age`, lägg en publik age-nyckel i
  `config/backup_age_mottagare.txt` (den privata nyckeln förvaras någon annanstans). Skriptet
  skriver då `backup/krypterad/formai-backup-<datum>.tar.age` som ni hämtar därifrån.
- **`BACKUP_KOPIA`:** ett rsync-mål (annan volym, er lagringsyta) i crontab-miljön.

Innehållet har personuppgifter: okrypterat ska det inte lämna servern.
Prova återställningen: `scripts/aterstall.sh --kontroll` och sedan en riktig återställning på en
provserver.

## Larm och e-post

Vakterna och felfixaren skickar mejl via `FIXER_SMTP_*`. Mottagare: `INTEGRITY_MAIL_TO`
(integritetsvakten), `FIXER_MAIL_TO` (felfixaren), `AUTOMATION_MAIL_TO`. Värden behöver ingen
egen e-postserver.

## Vanliga åtgärder

| Vad | Hur |
|---|---|
| Ny permanent administratör | `ADMIN_EMAILS` i `.env`, sedan `docker compose up -d policy` |
| Byta lokal modell | `FORMAI_LOKAL_MODELL=<tagg> ./install.sh` (kontrollera att den ryms i VRAM) |
| Slå på molnmodeller | nyckel i `.env`, `./install.sh` (lokalt läge stängs av), beslut i BESLUT.md |
| Ny logotyp eller palett | `config/profil/`, sedan `docker compose restart policy` |
| Förnya certifikatet | byt filerna i `certifikat/`, `docker compose restart traefik` |
| Rotera en intern hemlighet | töm raden i `.env`, `./install.sh` (inloggade användare loggas ut om cookie-hemligheten byts) |
| En användares app är trasig | felfixaren, eller adminvyn: tidigare version |

## Lokalt läge

Utan `OPENAI_API_KEY` pekar `install.sh` modellnamnen `formai-cloud` och `formai-frontier` på
den lokala modellen och sätter `FORMAI_OPEN_MODEL=formai-coder`, så att gränssnittet och
bevakningen säger var det körs. Lägger ni in en nyckel och kör `./install.sh` igen återgår båda.
Bild- och talgenerering kräver molnnyckel och svarar med fel utan den.
