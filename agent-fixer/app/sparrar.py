"""Spärrar mellan "agenten har gjort en ändring" och "ändringen får driftsättas själv".

En ändring får bara gå vidare till automatisk driftsättning om ALLA spärrar är gröna:
  1. **Tester gröna** — testsviten för varje tjänst som ändrats körs i worktree:t och
     går igenom. Kan sviten inte köras här (t.ex. forma-ui, som kräver node) räknas det
     som EJ grönt: det vi inte har kört vet vi ingenting om.
  2. **Inga säkerhetskritiska filer** — se `KRITISKA`. Ändringar där kräver alltid en
     människa, oavsett hur gröna testerna är.
  3. **Liten ändring** — högst `MAX_FILER` filer och `MAX_RADER` ändrade rader. En stor
     ändring på ett automatiskt fel är en gissning, inte en rättning.

Spärrarna avgör ALDRIG om en PR skapas — PR:en skapas alltid, med spärrarnas utfall i
beskrivningen, så att den som granskar ser exakt varför den inte gick ut av sig själv.

Testerna körs med samma inneslutning som agentens `run_cmd` (avlövad miljö, uid 65534):
testfilerna ligger i worktree:t och kan vara skrivna av agenten.
"""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field

from .git_ops import _run, changed_files

MAX_FILER = int(os.environ.get("FIXER_AUTO_MAX_FILES", "5"))
MAX_RADER = int(os.environ.get("FIXER_AUTO_MAX_LINES", "150"))
TEST_TIMEOUT = int(os.environ.get("FIXER_TEST_TIMEOUT_SEC", "900"))

# Tjänster vars testsvit grinden kan köra i felfixarens container.
TESTBARA = ("app-sandbox", "policy", "agent-fixer", "training")

# (mönster, skäl). Mönstret matchas som prefix ELLER delsträng i sökvägen (gemener).
KRITISKA: tuple[tuple[str, str], ...] = (
    ("agent-fixer/", "felfixaren själv — den får aldrig ändra sina egna spärrar"),
    ("deploy/", "driftsättning och routing"),
    (".github/", "CI och repo-inställningar"),
    ("docker-compose", "tjänsternas miljö, nät och hemligheter"),
    ("dockerfile", "byggbilder"),
    ("nginx.conf", "routing och vilka nycklar som injiceras"),
    ("litellm/", "AI-gatewayen: modeller, budget, PII-guardrail"),
    ("presidio/", "PII-igenkänning"),
    ("pii", "PII-maskning"),
    ("classification", "klassningen styr vart data får skickas"),
    ("klassning", "klassningen styr vart data får skickas"),
    ("auth", "inloggning och behörighet"),
    ("sso", "inloggning"),
    ("oauth", "inloggning"),
    ("_common.py", "delad identitets- och behörighetskod"),
    ("egress", "vilka adresser appar får nå"),
    ("ratelimit", "skydd mot överbelastning"),
    ("secret", "hemligheter"),
    (".env", "hemligheter"),
    ("requirements", "beroenden (leveranskedjan)"),
    ("package.json", "beroenden (leveranskedjan)"),
    ("package-lock.json", "beroenden (leveranskedjan)"),
    ("config/", "plattformens regler (gallring, kopplingar, funktioner)"),
    ("scripts/", "driftskript"),
    ("migrations", "databasschema"),
    # Kodgenomgången 2026-11-21 (F-SAK-07): åtkomstkod som tidigare inte fångades av
    # mönstren ovan. En promptinjektion i en felanmälan hade kunnat "rätta" grinden till
    # att släppa in alla och få ändringen driftsatt automatiskt.
    ("routers/sharing.py", "appgrinden /access/gate, delningar och överlåtelse"),
    ("routers/runtime.py", "appars åtkomstkoll (_har_atkomst) för data, filer och AI"),
    ("registry.py", "vem som äger och har åtkomst till en app (has_access)"),
    ("admins.py", "vem som är admin eller DS-admin"),
    ("behorighet", "behörighet per post"),
    ("rum.py", "rummens lås och inbjudningar"),
    ("training/app/main.py", "utbildningsspärren framför hela plattformen"),
    # Testerna är spärrens domare. Agenten kan skriva i tests/ – en ändrad conftest.py
    # eller en ny testfil med kod på modulnivå kan göra sviten grön oavsett vad koden gör.
    # Varje ändring i tester stoppar därför automatisk driftsättning (PR:en finns kvar
    # för en människa att granska och merga).
    ("/tests/", "testerna avgör om spärren är grön – ändrade tester kräver granskning"),
    ("conftest.py", "testernas uppsättning – kan göra hela sviten grön"),
)


@dataclass
class Utfall:
    filer: list[str] = field(default_factory=list)
    rader: int = 0
    kritiska: list[str] = field(default_factory=list)       # "fil — skäl"
    tester: dict[str, str] = field(default_factory=dict)     # tjänst -> grönt/rött/kunde inte köras
    testlogg: dict[str, str] = field(default_factory=dict)
    for_stor: str = ""

    @property
    def tester_grona(self) -> bool:
        return bool(self.tester) and all(v == "grönt" for v in self.tester.values())

    def hinder(self) -> list[str]:
        """Allt som stoppar automatisk driftsättning (tom lista = får gå ut)."""
        h = [f"säkerhetskritisk fil: {k}" for k in self.kritiska]
        if self.for_stor:
            h.append(self.for_stor)
        if not self.tester:
            h.append("ingen testsvit täcker ändringen")
        for tjanst, utfall in self.tester.items():
            if utfall != "grönt":
                h.append(f"tester {tjanst}: {utfall}")
        return h

    def markdown(self) -> str:
        rader = ["| Spärr | Utfall |", "|---|---|"]
        rader.append(f"| Storlek | {len(self.filer)} filer, {self.rader} rader"
                     f"{' — ' + self.for_stor if self.for_stor else ' ✅'} |")
        rader.append("| Säkerhetskritiska filer | "
                     + ("; ".join(self.kritiska) + " ⛔" if self.kritiska else "inga ✅") + " |")
        if self.tester:
            for t, u in self.tester.items():
                ikon = "✅" if u == "grönt" else "⛔"
                rader.append(f"| Tester `{t}` | {u} {ikon} |")
        else:
            rader.append("| Tester | ingen testsvit täcker ändringen ⛔ |")
        h = self.hinder()
        rader.append("")
        rader.append("**Får driftsättas automatiskt:** " + ("ja" if not h else "nej — " + "; ".join(h)))
        return "\n".join(rader)


def kritiska_filer(filer: list[str]) -> list[str]:
    ut = []
    for f in filer:
        lf = f.lower().replace("\\", "/")
        for monster, skal in KRITISKA:
            if lf.startswith(monster) or monster in lf:
                ut.append(f"{f} — {skal}")
                break
    return ut


def _andrade_rader(wt: str) -> int:
    """Tillagda + borttagna rader mot HEAD, inklusive nya (ospårade) filer."""
    _run(["git", "add", "-A", "--intent-to-add"], cwd=wt)
    out = _run(["git", "diff", "--numstat", "HEAD"], cwd=wt)
    total = 0
    for rad in out.splitlines():
        delar = rad.split("\t")
        if len(delar) >= 2:
            for d in delar[:2]:
                total += int(d) if d.isdigit() else 200   # binärfil räknas som stor
    return total


def _tjanst(fil: str) -> str:
    return fil.replace("\\", "/").split("/", 1)[0]


def _kor_tester(wt: str, tjanst: str) -> tuple[str, str]:
    from .gate import _barn_uppsattning
    katalog = os.path.join(wt, tjanst)
    if not os.path.isdir(os.path.join(katalog, "tests")):
        return "kunde inte köras (ingen tests/-katalog)", ""
    try:
        proc = subprocess.run(
            ["python", "-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider", "tests"],
            cwd=katalog, capture_output=True, text=True, timeout=TEST_TIMEOUT, **_barn_uppsattning())
    except subprocess.TimeoutExpired:
        return f"rött (timeout {TEST_TIMEOUT}s)", ""
    logg = ((proc.stdout or "") + (proc.stderr or ""))[-3000:]
    if proc.returncode == 0:
        return "grönt", logg
    if proc.returncode in (2, 3, 4) and "ModuleNotFoundError" in logg:
        return "kunde inte köras (beroende saknas i felfixarens container)", logg
    if proc.returncode == 5:
        return "kunde inte köras (inga tester hittades)", logg
    return f"rött (exit {proc.returncode})", logg


def utvardera(wt: str) -> Utfall:
    u = Utfall()
    u.filer = changed_files(wt)
    u.kritiska = kritiska_filer(u.filer)
    try:
        u.rader = _andrade_rader(wt)
    except Exception:  # noqa: BLE001
        u.rader = 10**6
    if len(u.filer) > MAX_FILER or u.rader > MAX_RADER:
        u.for_stor = f"för stor ändring (gräns {MAX_FILER} filer / {MAX_RADER} rader)"
    tjanster = sorted({_tjanst(f) for f in u.filer})
    for t in tjanster:
        if t in TESTBARA:
            u.tester[t], u.testlogg[t] = _kor_tester(wt, t)
        elif t == "forma-ui":
            u.tester[t] = "kunde inte köras här (kräver node — byggs först vid driftsättning)"
        # Filer utanför tjänsterna (dokument i roten m.m.) har ingen svit.
    return u
