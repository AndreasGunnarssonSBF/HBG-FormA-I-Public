"""Verktyg agenten får använda — ALLA confined till en given worktree-rot.

Path-guardrail: varje path-parameter resolvas till en absolut path och måste
ligga UNDER worktree-roten, annars nekas anropet (skydd mot att agenten läser/
skriver utanför sin isolerade kopia, t.ex. via `../../etc/passwd`).

`run_cmd` — INNESLUTNING, INTE BLOCKLISTA (omarbetad 2026-09-08)
================================================================
Tidigare kördes agentens kommando med `shell=True` och en blocklista på tio
regexar. Genomlysningen (fynd #1, `GENOMLYSNING_kod_2026-09-08.md`) visade varför
det inte höll:

  • `shell=True` gjorde `;`, `|`, `$(…)` och `>` till giltiga byggstenar — en
    blocklista på kommandonamn kan inte täcka en shell-grammatik.
  • Containern har hela driftskatalogen monterad (`/opt/formai:/repo`) med
    `.env` i, och miljön bär GITHUB_TOKEN, gateway-nyckel och SMTP-lösenord.
    `env` och `cat` stod inte på listan.
  • Ingången (`POST /report`) är öppen för alla inloggade och fritexten går rakt
    in i modellens prompt — alltså en prompt-injektionskanal.

Modellen ska kunna VERIFIERA sitt arbete, inte ha ett skal. Tre lager nu:

  1. **Ingen shell.** Kommandot tolkas med `shlex.split` och körs som argv-lista.
     `;`, `|`, `&&`, `$(…)`, backticks och omdirigering blir vanliga argument som
     ingen tolk expanderar — hela kedjnings-ytan försvinner.
  2. **Allowlist.** Bara verifieringsverb: `python -m py_compile|pytest|compileall|
     json.tool`, `pytest`, och läsande `git`-verb. `python -c` är uttryckligen
     nekat (godtycklig kod). Okänt program → nekas, i stället för tvärtom.
  3. **Avlövad barnprocess.** Egen miljö UTAN hemligheter (så `env`/`printenv`
     inte har något att läcka även om de skulle slinka igenom), och nedsläppta
     rättigheter till en oprivilegierad uid. `.env` på servern är `0600` och ägs
     av `ubuntu` → barnet kan inte läsa den ens om ett kommando skulle nå dit.

Varför lager 3 behövs trots allowlisten: agenten kan **skriva filer** och sedan
köra dem via en tillåten körare — `pytest` exekverar testfiler agenten själv
nyss skapade. Allowlist ensam är därför inte inneslutning. Rättighetsnedsläppet
är det som gör att den vägen ändå inte når hemligheterna.

Blocklistan är kvar som ett andra nät, inte som huvudskydd.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess

MAX_READ_BYTES = 200_000
MAX_OUTPUT_BYTES = 20_000
RUN_CMD_TIMEOUT_SEC = 60

# Oprivilegierad uid/gid för barnprocessen (nobody/nogroup i Debian-baserade images).
# 0 = kör som anroparen (bara för lokal utveckling utan root — se _drop_privileges).
CHILD_UID = int(os.environ.get("FIXER_CMD_UID", "65534"))
CHILD_GID = int(os.environ.get("FIXER_CMD_GID", "65534"))

# Miljön barnet får se. Allt annat — inklusive GITHUB_TOKEN, GATEWAY_API_KEY,
# FIXER_SMTP_PASS och LLM_USER_SALT — utelämnas medvetet.
_CHILD_ENV = {
    "PATH": "/usr/local/bin:/usr/local/sbin:/usr/bin:/bin",
    "HOME": "/tmp",
    "TMPDIR": "/tmp",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "PYTHONDONTWRITEBYTECODE": "1",     # worktree ägs av root; barnet får inte skriva .pyc
    # ...men `py_compile` SKA skriva en .pyc — det är hela dess uppgift — och den
    # hamnar annars i `__pycache__/` intill källfilen, i ett worktree som ägs av root.
    # Som `nobody` gav det "Permission denied" och agentens vanligaste
    # verifieringskommando slutade fungera. Upptäckt vid provkörning i drift
    # 2026-09-08, inte i testsviten. Cachen läggs därför i /tmp (1777).
    "PYTHONPYCACHEPREFIX": "/tmp/pycache",
    "PYTEST_ADDOPTS": "-p no:cacheprovider",   # ingen .pytest_cache i worktree:t
    "GIT_TERMINAL_PROMPT": "0",         # git ska aldrig blockera på inloggning
    # Worktree:t skapas av föräldern (root) men kommandot körs som `nobody`. Utan
    # detta vägrar git med "detected dubious ownership" och varje git-verb faller.
    # Sätts via miljön i stället för i en config-fil som barnet ändå inte får skriva.
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "safe.directory",
    "GIT_CONFIG_VALUE_0": "*",
}

# Windows (dev-maskiner) behöver ett par variabler för att över huvud taget kunna
# starta en process. De bär inga hemligheter. I drift (Linux) tillförs ingenting.
if os.name == "nt":  # pragma: no cover - drift kör Linux
    for _n in ("SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR"):
        if os.environ.get(_n):
            _CHILD_ENV[_n] = os.environ[_n]
    _CHILD_ENV["PATH"] = os.environ.get("PATH", "")

# ALLOWLIST. Nyckel = programnamn, värde = kontrollfunktion för argumenten.
# Håll den kort: allt som läggs till här är något modellen kan köra.
_PY_MODULER = {"py_compile", "pytest", "compileall", "json.tool"}
_GIT_VERB = {"diff", "status", "log", "show", "ls-files", "rev-parse", "blame"}


def _kolla_python(args: list[str]) -> str | None:
    if not args:
        return "python utan argument är inte tillåtet — använd t.ex. 'python -m py_compile fil.py'"
    if args[0] == "-c":
        return "'python -c' kör godtycklig kod och är inte tillåtet"
    if args[0] != "-m":
        return "bara 'python -m <modul>' är tillåtet"
    if len(args) < 2 or args[1] not in _PY_MODULER:
        return f"tillåtna moduler: {', '.join(sorted(_PY_MODULER))}"
    return None


def _kolla_git(args: list[str]) -> str | None:
    if not args or args[0] not in _GIT_VERB:
        return f"tillåtna git-verb: {', '.join(sorted(_GIT_VERB))}"
    return None


def _kolla_pytest(_args: list[str]) -> str | None:
    return None


_TILLATNA_PROGRAM = {
    "python": _kolla_python,
    "python3": _kolla_python,
    "pytest": _kolla_pytest,
    "git": _kolla_git,
}

# Grovt andra nät. Huvudskyddet är allowlisten ovan — det här fångar bara
# uppenbarheter om allowlisten någon gång skulle vidgas oförsiktigt.
_BLOCKED_CMD_PATTERNS = [
    r"\brm\s+-rf\s+/(?!\S)",           # rm -rf / (roten)
    r"\bsudo\b", r"\bsu\b",
    r"\bshutdown\b", r"\breboot\b", r"\bmkfs\b", r"\bdd\s+if=",
    r"\bchmod\s+-R\s+777\s+/(?!\S)",
    r":\(\)\s*\{\s*:\|:&\s*\};:",       # klassisk fork-bomb
    r"\bgit\s+push\b",                  # push sköts av git_ops, inte agenten
    r"\bgit\s+checkout\s+(main|master)\b",
    r"\bgit\s+worktree\b",
    r"\bcurl\b", r"\bwget\b",           # ingen egen nätverksväg förbi gatewayen
]
_BLOCKED_RE = re.compile("|".join(_BLOCKED_CMD_PATTERNS), re.IGNORECASE)


class ToolError(RuntimeError):
    pass


def _resolve(root: str, rel_path: str) -> str:
    root_abs = os.path.realpath(root)
    target = os.path.realpath(os.path.join(root_abs, rel_path or "."))
    if target != root_abs and not target.startswith(root_abs + os.sep):
        raise ToolError(f"path utanför worktree nekad: {rel_path!r}")
    return target


def read_file(root: str, path: str) -> str:
    p = _resolve(root, path)
    if not os.path.isfile(p):
        raise ToolError(f"filen finns inte: {path}")
    with open(p, "rb") as f:
        raw = f.read(MAX_READ_BYTES + 1)
    truncated = len(raw) > MAX_READ_BYTES
    text = raw[:MAX_READ_BYTES].decode("utf-8", errors="replace")
    return text + ("\n...[trunkerad]" if truncated else "")


def write_file(root: str, path: str, content: str) -> str:
    p = _resolve(root, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    return f"skrev {len(content)} tecken till {path}"


def edit_file(root: str, path: str, gammal: str, ny: str) -> str:
    """Ersätt ETT exakt textstycke i en befintlig fil (2026-11-30).

    write_file kräver att modellen skriver ut hela filen, och svaret är begränsat i längd:
    en ändring i en fil på några hundra rader (halsa.py, ~650 rader) blev avhuggen mitt i
    och anmälan föll. Här räcker det att skriva stycket som ändras. Stycket måste finnas
    exakt en gång, så att ändringen aldrig hamnar på fel ställe."""
    p = _resolve(root, path)
    if not os.path.isfile(p):
        raise ToolError(f"filen finns inte: {path} (använd write_file för att skapa en ny fil)")
    if not gammal:
        raise ToolError("'gammal' är tom: ange det exakta stycket som ska ersättas")
    with open(p, encoding="utf-8", newline="") as f:
        text = f.read()
    antal = text.count(gammal)
    if antal == 0:
        # Vanligaste orsaken: radslut. Prova med filens egna radslut innan vi ger upp.
        if "\r\n" in text and "\r\n" not in gammal and text.count(gammal.replace("\n", "\r\n")) == 1:
            gammal, ny = gammal.replace("\n", "\r\n"), ny.replace("\n", "\r\n")
            antal = 1
        else:
            raise ToolError(f"stycket finns inte i {path}. Läs filen igen och kopiera stycket exakt, "
                            "med samma indrag och mellanslag.")
    if antal > 1:
        raise ToolError(f"stycket finns {antal} gånger i {path}. Ta med fler rader runt ändringen "
                        "så att det blir unikt.")
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace(gammal, ny, 1))
    return f"ändrade {path}: ersatte {len(gammal)} tecken med {len(ny)}"


def list_dir(root: str, path: str = ".") -> str:
    p = _resolve(root, path)
    if not os.path.isdir(p):
        raise ToolError(f"katalogen finns inte: {path}")
    entries = []
    for name in sorted(os.listdir(p)):
        if name in (".git",):
            continue
        full = os.path.join(p, name)
        entries.append(name + ("/" if os.path.isdir(full) else ""))
    return "\n".join(entries) or "(tom katalog)"


def grep(root: str, pattern: str, path: str = ".") -> str:
    p = _resolve(root, path)
    try:
        rx = re.compile(pattern)
    except re.error as e:
        raise ToolError(f"ogiltigt regex: {e}")
    hits: list[str] = []
    for dirpath, dirnames, filenames in os.walk(p):
        dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", "__pycache__", ".venv")]
        for fn in filenames:
            fp = os.path.join(dirpath, fn)
            try:
                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    for i, line in enumerate(f, 1):
                        if rx.search(line):
                            rel = os.path.relpath(fp, os.path.realpath(root))
                            hits.append(f"{rel}:{i}:{line.rstrip()[:200]}")
                            if len(hits) >= 200:
                                return "\n".join(hits) + "\n...[trunkerad vid 200 träffar]"
            except OSError:
                continue
    return "\n".join(hits) or "(inga träffar)"


def _kan_slappa_rattigheter() -> bool:
    """Går det att köra barnet som en annan användare? Kräver att VI är root."""
    return hasattr(os, "geteuid") and os.geteuid() == 0 and CHILD_UID > 0


def parse_and_validate(cmd: str) -> list[str]:
    """Tolka kommandot och kontrollera det mot allowlisten. Returnerar argv-listan.

    Separat funktion för att vara direkt testbar — kontrollen är säkerhetslogik och
    ska gå att verifiera utan att starta processer."""
    if _BLOCKED_RE.search(cmd):
        raise ToolError("kommandot innehåller en blockerad operation")
    try:
        argv = shlex.split(cmd)
    except ValueError as e:
        raise ToolError(f"kunde inte tolka kommandot: {e}") from e
    if not argv:
        raise ToolError("tomt kommando")

    program = os.path.basename(argv[0])
    kontroll = _TILLATNA_PROGRAM.get(program)
    if kontroll is None:
        raise ToolError(
            f"'{program}' är inte tillåtet. Verktyget kör bara verifiering: "
            f"{', '.join(sorted(_TILLATNA_PROGRAM))}. "
            "Använd read_file/list_dir/grep för att läsa kod, edit_file för att ändra."
        )
    fel = kontroll(argv[1:])
    if fel:
        raise ToolError(fel)
    return argv


def run_cmd(root: str, cmd: str) -> str:
    """Kör ett VERIFIERINGSkommando i worktree-roten. Se modulens docstring för
    varför detta inte är ett skal längre."""
    argv = parse_and_validate(cmd)
    root_abs = os.path.realpath(root)

    extra: dict = {}
    if _kan_slappa_rattigheter():
        extra = {"user": CHILD_UID, "group": CHILD_GID}
    elif os.environ.get("FIXER_REQUIRE_DROP", "").lower() in ("1", "true", "ja"):
        # I drift SKA rättigheterna kunna släppas. Kan de inte det är inneslutningen
        # borta, och då är det rätt att vägra köra i stället för att köra som root.
        raise ToolError("kan inte släppa rättigheter — kommandot körs inte (fail-closed)")

    try:
        proc = subprocess.run(
            argv,                       # LISTA, ingen shell → ingen kedjning
            shell=False,
            cwd=root_abs,
            timeout=RUN_CMD_TIMEOUT_SEC,
            capture_output=True,
            text=True,
            env=_CHILD_ENV,             # inga hemligheter i barnets miljö
            **extra,
        )
    except subprocess.TimeoutExpired:
        return f"[timeout efter {RUN_CMD_TIMEOUT_SEC}s]"
    except (PermissionError, OSError) as e:
        raise ToolError(f"kunde inte starta kommandot: {e}") from e
    out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
    if len(out) > MAX_OUTPUT_BYTES:
        out = out[:MAX_OUTPUT_BYTES] + "\n...[trunkerad]"
    return f"[exit {proc.returncode}]\n{out}"


TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Läs innehållet i en fil (relativ path från repo-roten).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relativ sökväg, t.ex. app-sandbox/app/main.py"},
        }, "required": ["path"]},
    }},
    {"type": "function", "function": {
        "name": "edit_file",
        "description": ("Ändra en befintlig fil: ersätt ETT exakt textstycke med ett nytt. Stycket måste "
                        "finnas exakt en gång i filen (ta med några rader runt ändringen). Förstahandsvalet "
                        "för att ändra kod; fungerar för filer av alla storlekar."),
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Relativ sökväg, t.ex. policy/app/halsa.py"},
            "gammal": {"type": "string", "description": "Exakt text som finns i filen i dag, med samma indrag."},
            "ny": {"type": "string", "description": "Texten som ska stå i stället (tom sträng tar bort stycket)."},
        }, "required": ["path", "gammal", "ny"]},
    }},
    {"type": "function", "function": {
        "name": "write_file",
        "description": ("Skriv en HEL fil: för nya filer eller mycket små filer. Ändra befintliga filer "
                        "med edit_file, eftersom en stor fil inte får plats i ett svar."),
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"},
            "content": {"type": "string", "description": "Hela filens nya innehåll."},
        }, "required": ["path", "content"]},
    }},
    {"type": "function", "function": {
        "name": "list_dir",
        "description": "Lista filer/mappar i en katalog (relativ path, default repo-roten).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "default": "."},
        }},
    }},
    {"type": "function", "function": {
        "name": "grep",
        "description": "Sök efter ett regex-mönster i filer under en katalog (rekursivt).",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string"},
            "path": {"type": "string", "default": "."},
        }, "required": ["pattern"]},
    }},
    {"type": "function", "function": {
        "name": "run_cmd",
        "description": (
            "Kör ett VERIFIERINGSkommando i repo-roten. Detta är inte ett skal: kommandot "
            "tolkas som en argumentlista, så ';', '|', '&&', '$(...)' och omdirigering "
            "fungerar INTE. Tillåtet: 'python -m py_compile <fil>', 'python -m pytest <sökväg>', "
            "'python -m compileall <sökväg>', 'pytest <sökväg>', samt läsande git-verb "
            "(diff, status, log, show, ls-files, rev-parse, blame). "
            "'python -c' är inte tillåtet. Allt annat nekas. Timeout 60s. "
            "Använd read_file/list_dir/grep för att läsa och edit_file för att ändra."
        ),
        "parameters": {"type": "object", "properties": {
            "cmd": {"type": "string"},
        }, "required": ["cmd"]},
    }},
]

_DISPATCH = {
    "read_file": lambda root, args: read_file(root, args["path"]),
    "write_file": lambda root, args: write_file(root, args["path"], args["content"]),
    "edit_file": lambda root, args: edit_file(root, args["path"], args["gammal"], args["ny"]),
    "list_dir": lambda root, args: list_dir(root, args.get("path", ".")),
    "grep": lambda root, args: grep(root, args["pattern"], args.get("path", ".")),
    "run_cmd": lambda root, args: run_cmd(root, args["cmd"]),
}


def dispatch(root: str, name: str, args: dict) -> str:
    fn = _DISPATCH.get(name)
    if fn is None:
        raise ToolError(f"okänt verktyg: {name}")
    try:
        return fn(root, args)
    except KeyError as e:
        # Ett argument saknas. Oftast blev svaret avhugget mitt i ett write_file med en hel fil
        # (2026-11-30: KeyError 'content' fällde hela anmälan). Ge modellen ett svar den kan
        # göra något åt i stället för att låta felet stoppa jobbet.
        raise ToolError(f"{name} saknar argumentet {e}. Blev svaret avhugget? Ändra stora filer "
                        "med edit_file, ett stycke i taget.") from e
