# agent-fixer – AI-felfixaren (`fix.<domän>`)

Tar emot felanmälningar från medarbetare (`fix.formai.example`) och från appar (knappen "Skicka till Fixa" och obs-loggen). En AI-agent felsöker i en **kopia** av repot och föreslår en rättning som PR på GitHub. Vid verdiktet `BUGG_FIXAD` och gröna spärrar kan rättningen driftsättas automatiskt (`FIXER_AUTO_DEPLOY`).

*README skriven 2026-11-21 i kodgenomgången, där den saknades. Fördjupning finns i `PLAN_AI_felfixare.md`.*

## Säkerhetsmodellen (läs innan du ändrar något)

| Lager | Var | Vad |
|---|---|---|
| Intag | `intake.py`, `main.py` | intagsnyckeln (`FIXER_INTAKE_KEY`, jämförs i konstant tid), dagstak (`FIXER_INTAKE_MAX_JOBS_PER_DAY`), tröskel för klientfel (`FIXER_INTAKE_CLIENT_MIN_USERS` personer), sanering av promptinjektion (`sanering.py`) |
| Verktyg | `tools.py` | `read_file`/`write_file` bara inne i worktree (`realpath`). `run_cmd` är en allowlist (`python -m py_compile\|pytest…`, några git-verb) utan shell, körs som uid 65534 och med avlövad miljö |
| Hemligheter | `env_scrub.py` | hemligheterna tas bort ur `os.environ` efter import, så att barnprocesser inte ärver dem |
| Spärren | `sparrar.py` | auto-deploy bara om: ≤ `FIXER_AUTO_MAX_FILES` filer och ≤ `FIXER_AUTO_MAX_LINES` rader, **inga kritiska filer** (`KRITISKA`: åtkomstkod, compose, nginx, PII, klassning, beroenden, **tester**…) och gröna tester |
| Deploy | `deploy.py` | SSH med en forcerad kommandorad på servern, som bara tar emot tjänstnamn ur serverns egen allowlist |

**Ändras `KRITISKA`:** lägg till i listan, ta aldrig bort utan ett uttryckligt beslut. Ändringar i `tests/` stoppar auto-deploy med flit, eftersom testerna är spärrens domare.

## Köra lokalt
Tjänsten startas i drift av `deploy/felfixare/compose.felfixare.yml` (en overlay till `docker-compose.yml`). Själva felfixaren går inte att köra meningsfullt lokalt utan GitHub-token och gateway.

## Tester
```bash
# som i kodgenomgången: tjänstens egen image + pytest, utan nät
docker build -t granskning/agent-fixer:base agent-fixer
docker run --rm --network none -v "$PWD:/repo:ro" -w /repo/agent-fixer granskning/agent-fixer:base \
  sh -c "pip install -q pytest pytest-asyncio httpx && python -m pytest tests -q -p no:cacheprovider"
```
Det är 125 tester per 2026-11-21. `tests/test_sidan.py` kontrollerar att sidans JavaScript (en Python-sträng i `main.py`) inte innehåller backslash.

## Konfiguration (miljövariabler, se `env.example`)
- **AI och spårning:** `FIXER_MODEL`, `GATEWAY_BASE_URL`, `GATEWAY_API_KEY` och `LLM_USER_SALT` (pseudonym i kostnadsloggen).
- **GitHub:** `GITHUB_TOKEN` och `GITHUB_OWNER_REPO`. Token behöver Contents och Pull requests, se minnet om att mäta token rätt.
- **Repo och arbetskopior:** `FIXER_REPO_DIR` (driftens checkout, monterad som `/repo`), `FIXER_WORKTREES_DIR` och `FIXER_DATA`.
- **Deploy:** `FIXER_AUTO_DEPLOY`, `FIXER_DEPLOY_SSH_HOST`, `FIXER_DEPLOY_SSH_USER` och `FIXER_DEPLOY_SSH_KEY_PATH`.
- **Intag:** `FIXER_INTAKE_KEY`, `FIXER_INTAKE_MAX_JOBS_PER_DAY` och `FIXER_INTAKE_CLIENT_MIN_USERS`.
- **Barnprocesser:** `FIXER_CMD_UID`, `FIXER_CMD_GID` och `FIXER_REQUIRE_DROP`.
- **Mejl:** `FIXER_SMTP_*`, `FIXER_MAIL_FROM` och `FIXER_MAIL_TO`.
- **Maskning:** `FIXER_PRESIDIO_ANALYZER_URL` och `FIXER_PRESIDIO_ANONYMIZER_URL`.

## Ägare
Ägare och godkännare av PR:er är en öppen fråga (`GENOMGANG/00_sammanfattning.md`, fråga 2).
