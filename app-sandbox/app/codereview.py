"""Automatisk kodgranskning av genererad app-kod (juridik/säkerhet).

Svarar på frågan: "Hur kontrollerar vi AUTOMATISKT att koden är ok och riskfri?"
Detta är det STATISKA säkerhetslagret — en deterministisk scan av appens KÄLLKOD som
producerar en **auditbar verdikt** per app (GODKÄND / ANMÄRKNING / AVVISAD) med
spårbara fynd (allvarlighet, typ, fil, rad, utdrag). Körs i bygg-pipelinen och lagras
per app så att en människa (admin/jurist) kan granska + skriva under.

Skiljt från:
  * `appcheck.py` (preflight) — BYGG-korrekthet (backend/native/Expo/fejk-paket blockas).
  * `redlines.py` (policy) — FÖRBJUDEN ANVÄNDNING (EU AI Act art. 5 + organisationens linjer) mot
    app-BESKRIVNINGEN.
  * runtime-CSP (`connect-src 'self'`) — neutraliserar exfiltrering i drift.
Den här modulen granskar SJÄLVA KODEN för risk-mönster oavsett beskrivning.

Verdikt-logik (defense-in-depth, människa beslutar på HÖG):
  * AVVISAD  — minst ett HÖG-fynd (hemlighet, eval/dynamisk kod, extern exfiltrering).
  * ANMÄRKNING — minst ett MEDEL-fynd (innerHTML/XSS-vektor, extern resurs).
  * GODKÄND  — inga fynd.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field

SRC_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".html", ".vue", ".svelte")
_SKIP_DIRS = ("node_modules", "dist", "build", "out", ".git", ".npm-cache")
_MAX_FILE = 600_000  # hoppa absurt stora filer (minifierade bundlar etc.)

# (allvarlighet, typ, regex, förklaring). HÖG = blockerande risk; MEDEL = granska; LÅG = info.
CHECKS: list[tuple[str, str, "re.Pattern[str]", str]] = [
    # --- HÖG: hårdkodade hemligheter -----------------------------------------
    ("HÖG", "hemlighet", re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
     "Möjlig API-nyckel (sk-…) hårdkodad i koden."),
    ("HÖG", "hemlighet", re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
     "Möjlig AWS-nyckel hårdkodad."),
    ("HÖG", "hemlighet", re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
     "Möjlig GitHub-token hårdkodad."),
    ("HÖG", "hemlighet", re.compile(r"\bsk_live_[0-9A-Za-z]{16,}\b"),
     "Möjlig Stripe live-nyckel hårdkodad."),
    ("HÖG", "hemlighet", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
     "Möjlig Google API-nyckel hårdkodad."),
    ("HÖG", "hemlighet", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
     "Möjlig Slack-token hårdkodad."),
    ("HÖG", "hemlighet", re.compile(r"-----BEGIN[ A-Z]*PRIVATE KEY-----"),
     "Privat nyckel inbäddad i koden."),
    ("HÖG", "hemlighet",
     re.compile(r"""(?i)\b(api[_-]?key|apikey|secret|password|passwd|client[_-]?secret|access[_-]?token)\b\s*[:=]\s*['"][^'"\n]{12,}['"]"""),
     "Hårdkodad hemlighet/lösenord (nyckel = '…')."),
    # --- HÖG: dynamisk kodexekvering -----------------------------------------
    ("HÖG", "dynamisk-kod", re.compile(r"\beval\s*\("),
     "eval() — exekverar godtycklig kod (XSS/injektionsrisk)."),
    ("HÖG", "dynamisk-kod", re.compile(r"\bnew\s+Function\s*\("),
     "new Function() — dynamisk kodexekvering."),
    ("HÖG", "dynamisk-kod", re.compile(r"\b(setTimeout|setInterval)\s*\(\s*['\"]"),
     "setTimeout/Interval med sträng-kod (eval-liknande)."),
    ("HÖG", "dynamisk-kod",
     re.compile(r"""\b(require\(\s*['"]child_process['"]\s*\)|from\s+['"]child_process['"])"""),
     "child_process — försök att köra systemkommandon (ska inte finnas i en frontend)."),
    # --- HÖG: extern nätverkstrafik (exfiltrering) ---------------------------
    ("HÖG", "extern-trafik",
     re.compile(r"""\bfetch\s*\(\s*['"`]https?://"""),
     "fetch() mot EXTERN URL — byggda appar ska bara nå ./ (CSP blockerar i drift; flaggas för granskning)."),
    ("HÖG", "extern-trafik",
     re.compile(r"""\baxios\s*(?:\.\s*(?:get|post|put|delete|patch|request))?\s*\(\s*['"`]https?://"""),
     "axios mot EXTERN URL — kontrollera att data inte skickas ut."),
    ("HÖG", "extern-trafik", re.compile(r"\bnew\s+WebSocket\s*\(\s*['\"`]wss?://"),
     "WebSocket mot extern host."),
    ("HÖG", "extern-trafik", re.compile(r"\bnew\s+EventSource\s*\(\s*['\"`]https?://"),
     "EventSource mot extern host — kan ta emot/skicka data ut."),
    ("HÖG", "extern-trafik", re.compile(r"\bnavigator\.sendBeacon\s*\("),
     "sendBeacon — kan skicka data ut."),
    ("HÖG", "extern-trafik",
     re.compile(r"""\bnew\s+XMLHttpRequest\b"""),
     "XMLHttpRequest — kontrollera att den bara når ./."),
    # --- MEDEL: XSS-/HTML-injektionsvektorer ---------------------------------
    ("MEDEL", "html-injektion", re.compile(r"\bdangerouslySetInnerHTML\b"),
     "dangerouslySetInnerHTML — XSS-risk om innehållet inte saneras."),
    ("MEDEL", "html-injektion", re.compile(r"\.innerHTML\s*="),
     "innerHTML-tilldelning — XSS-risk vid dynamiskt innehåll."),
    ("MEDEL", "html-injektion", re.compile(r"\b(document\.write|insertAdjacentHTML)\s*\("),
     "document.write/insertAdjacentHTML — XSS-risk."),
    # --- MEDEL: osäker cross-origin-kommunikation ----------------------------
    ("MEDEL", "meddelande", re.compile(r"""\.postMessage\s*\(\s*[^,]+,\s*['"]\*['"]"""),
     "postMessage med målorigin '*' — meddelandet kan läsas av valfri origin."),
    # --- MEDEL: externa resurser i markup ------------------------------------
    ("MEDEL", "extern-resurs",
     re.compile(r"""<(script|iframe|link|img|form)\b[^>]*\b(src|href|action)\s*=\s*['"]https?://""", re.I),
     "Extern resurs i HTML (script/iframe/link/img/form) — byggda appar är offline."),
    # --- LÅG: spårning/lagring (informativt) ---------------------------------
    ("LÅG", "spårning", re.compile(r"\b(localStorage|sessionStorage|document\.cookie)\b"),
     "Lokal lagring/cookie — kontrollera att inga personuppgifter lagras oskyddat."),
]

# Multiline-medvetna checkar — körs mot HELA filen (ej rad-för-rad). Markup-vektorer som
# externa embeds skrivs ofta över flera rader i JSX, så rad-scanningen (CHECKS) missar dem.
# `[^<]*?` korsar radbrytningar men stannar vid nästa tagg. Se DRIFTSATTNING_LOGG (Spotify-bugg).
_MULTILINE_CHECKS = [
    ("MEDEL", "extern-resurs",
     re.compile(r"""<(?:iframe|embed|object|video|audio|source|track)\b[^<]*?\b(?:src|data)\s*=\s*['"]https?://""", re.I),
     "Externt inbäddat innehåll (iframe/embed/media med extern URL, flera rader) — byggda appar är offline."),
]

# Serverfunktioner (server/*.js, 2026-11-22): körs på SERVERN i Deno, inte i webbläsaren.
# Sandlådan (inget nät utom fn-gateway, inga rättigheter) gör att mönstren nedan inte kan
# skada, men de visar att koden försöker något den inte får – det ska en människa se.
# Förkontrollen (appcheck.kontrollera_server) stoppar samma saker före bygget; granskningen
# finns kvar för appar som laddats upp förbi förkontrollen och som spår i rapporten.
_SERVER_CHECKS = [
    ("HÖG", "server-rattighet", re.compile(r"\bDeno\s*\.\s*(run|Command|env|readFile|readTextFile|writeFile|"
                                           r"writeTextFile|open|connect|listen|serve|dlopen|remove|mkdir)\b"),
     "Serverfunktionen försöker använda filsystem, processer, miljö eller nätverk direkt."),
    ("HÖG", "server-beroende",
     re.compile(r"""\bfrom\s*['"](?:https?:|npm:|jsr:|node:)|\bimport\s*\(\s*['"](?:https?:|npm:|jsr:|node:)"""),
     "Serverfunktionen hämtar kod utifrån (npm/jsr/node/URL). Fas 1 tillåter inga beroenden."),
    ("LÅG", "server-utskrift", re.compile(r"\bconsole\s*\.\s*(log|info|warn|error|debug)\s*\("),
     "Utskrift i en serverfunktion. Den syns aldrig (plattformen loggar bara app, funktion, tid "
     "och status) – skriv inte ut användardata."),
]

_VERDICT_RANK = {"GODKÄND": 0, "ANMÄRKNING": 1, "AVVISAD": 2}


@dataclass
class Finding:
    severity: str
    kind: str
    file: str
    line: int
    detail: str
    excerpt: str

    def as_dict(self) -> dict:
        return {"severity": self.severity, "kind": self.kind, "file": self.file,
                "line": self.line, "detail": self.detail, "excerpt": self.excerpt}


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        sevs = {f.severity for f in self.findings}
        if "HÖG" in sevs:
            return "AVVISAD"
        if "MEDEL" in sevs:
            return "ANMÄRKNING"
        return "GODKÄND"

    def counts(self) -> dict:
        c = {"HÖG": 0, "MEDEL": 0, "LÅG": 0}
        for f in self.findings:
            c[f.severity] = c.get(f.severity, 0) + 1
        return c

    def as_dict(self) -> dict:
        c = self.counts()
        return {
            "verdict": self.verdict,
            "counts": c,
            "summary": _summary(self.verdict, c),
            "findings": [f.as_dict() for f in self.findings],
            "scanned_at": round(time.time(), 1),
            "version": 1,
        }


def _summary(verdict: str, c: dict) -> str:
    if verdict == "GODKÄND":
        return "Inga risk-mönster hittades i koden."
    if verdict == "ANMÄRKNING":
        return f"{c['MEDEL']} mönster att granska (t.ex. HTML-injektion/extern resurs). Ingen blockerande risk."
    return (f"{c['HÖG']} HÖG-risk-fynd (hemlighet/dynamisk kod/extern trafik) — kräver mänsklig "
            "granskning innan publik drift.")


def _iter_files(src_dir: str):
    # supabase/, .bolt/ … och en Replit-exports gamla server byggs och körs aldrig här
    from .appcheck import PLATTFORMSKATALOGER, ar_replit_serverfil, fran_replit
    replit = fran_replit(src_dir)
    for root, dirs, files in os.walk(src_dir):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS
                   and not (root == src_dir and d in PLATTFORMSKATALOGER)]
        for f in files:
            if f.endswith(SRC_EXT):
                p = os.path.join(root, f)
                if replit and ar_replit_serverfil(src_dir, os.path.relpath(p, src_dir)):
                    continue
                yield p


# ---- lagring (persistent per app, EJ under appens served root → ej publikt) -----
def _safe(pid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", pid or "").strip("-") or "app"


def store_path(apps_dir: str, pid: str) -> str:
    return os.path.join(apps_dir, "_codereviews", _safe(pid) + ".json")


def save(apps_dir: str, pid: str, report: dict) -> None:
    # En admins granskning gäller de fynd hen såg. Samma fynd igen (ett ombygge, en rad som
    # flyttat) behåller den; ett nytt fynd kräver en ny granskning.
    tidigare = load(apps_dir, pid) or {}
    if fingeravtryck(tidigare) == fingeravtryck(report):
        for nyckel in ("manniskogranskning", "begard"):
            if nyckel in tidigare:
                report.setdefault(nyckel, tidigare[nyckel])
    p = store_path(apps_dir, pid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False)


def load(apps_dir: str, pid: str) -> dict | None:
    try:
        with open(store_path(apps_dir, pid), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:  # noqa: BLE001
        return None


# ---- Spärren: AVVISAD blir inte live utan en människa (2026-11-03) ---------------------
#
# Förut lagrades verdikten bara, och startsidans löfte "träffar måste granskas av en människa
# innan publicering" stämde inte. Bygget får fortfarande gå (förhandsvisningen är ägarens
# egen). Det är steget ut till andra som stoppas.

def fingeravtryck(report: dict) -> str:
    """Vilka HÖG-fynd rapporten har. Radnumret ingår inte, så att en rad som flyttat inte
    gör en granskning ogiltig."""
    fynd = sorted((f.get("kind", ""), f.get("file", ""), f.get("excerpt", ""))
                  for f in report.get("findings", []) if f.get("severity") == "HÖG")
    return hashlib.sha256(json.dumps(fynd, ensure_ascii=False).encode("utf-8")).hexdigest()


def sparrad(report: dict) -> bool:
    if report.get("verdict") != "AVVISAD":
        return False
    granskning = report.get("manniskogranskning") or {}
    return granskning.get("fingeravtryck") != fingeravtryck(report)


def sparrbesked(report: dict) -> str:
    fynd = [f for f in report.get("findings", []) if f.get("severity") == "HÖG"]
    typer = ", ".join(sorted({f.get("kind", "") for f in fynd}))
    antal = "1 allvarligt fynd" if len(fynd) == 1 else f"{len(fynd)} allvarliga fynd"
    return (f"Publiceringen stoppades: kodgranskningen hittade {antal} ({typer}). "
            "Det som redan är publicerat är oförändrat. Ta bort det från koden, eller vänta tills "
            "en admin har granskat fynden. Begäran ligger hos admin nu.")


def prova(apps_dir: str, pid: str, kalla: str, av: str = "",
          regler: dict[str, str] | None = None) -> dict | None:
    """Granska koden på nytt och spara rapporten. Returnerar rapporten om den stoppas, annars
    None. Den lagrade verdikten räcker inte: "Återgå hit" byter kod utan att bygga."""
    rapport = review(kalla, regler)
    save(apps_dir, pid, rapport)
    if not sparrad(rapport):
        return None
    rapport["begard"] = {"av": (av or "").strip().lower(), "tid": round(time.time(), 1)}
    save(apps_dir, pid, rapport)
    return rapport


def godkann(apps_dir: str, pid: str, av: str, motivering: str) -> dict | None:
    """En admin har läst fynden och tar ansvar för dem. None = det finns inget att granska."""
    rapport = load(apps_dir, pid)
    if not rapport or rapport.get("verdict") != "AVVISAD":
        return None
    rapport["manniskogranskning"] = {
        "av": (av or "").strip().lower(), "tid": round(time.time(), 1),
        "motivering": motivering.strip()[:2000], "fingeravtryck": fingeravtryck(rapport),
    }
    save(apps_dir, pid, rapport)
    return rapport


def vantar_pa_granskning(apps_dir: str) -> list[tuple[str, dict]]:
    """Appar där någon försökt publicera och stoppats. Ett AVVISAT utkast som ingen försökt
    publicera är ägarens eget experiment och hör inte hemma i admins kö."""
    katalog = os.path.join(apps_dir, "_codereviews")
    ut = []
    for namn in sorted(os.listdir(katalog)) if os.path.isdir(katalog) else []:
        rapport = load(apps_dir, namn[:-5]) if namn.endswith(".json") else None
        if rapport and rapport.get("begard") and sparrad(rapport):
            ut.append((namn[:-5], rapport))
    return ut


# Behörighet per post (steg 3, 2026-11-20): en app som filtrerar ./data på e-post eller
# användare i webbläsaren tror ofta att den skyddar andras poster — men alla med åtkomst kan
# ändå läsa allt via ./data. Varning (MEDEL, aldrig blockering) när samlingen saknar en regel.
_PERSONFILTER = re.compile(
    r"""(?:\./|['"`/])data/([A-Za-z0-9][A-Za-z0-9_-]*)\?[^'"`\n]*?\b(?:email|epost|e_post|mejl|user|anvandare|användare|skapad_av|skapare|owner|agare|ägare)="""
)
_WEBBFILTER = re.compile(r"""\.filter\s*\([^)\n]{0,160}?\.(?:email|epost|mejl)\s*===?""")
_BEHORIGHET_RAD = ("Mina appar → Behörighet: välj t.ex. \"Var och en ser bara sitt\" för samlingen, "
                   "så håller servern låset.")


def _behorighetsfynd(rel: str, lines: list[str], regler: dict[str, str]) -> list[Finding]:
    ut: list[Finding] = []
    skyddade = {s for s, r in regler.items() if r != "delad"}
    for i, line in enumerate(lines, 1):
        if len(line) > 4000:
            continue
        for m in _PERSONFILTER.finditer(line):
            if m.group(1) not in skyddade:
                ut.append(Finding(
                    severity="MEDEL", kind="behorighet", file=rel, line=i,
                    detail=(f"Samlingen \"{m.group(1)}\" filtreras på person i webbläsaren, men alla med "
                            f"åtkomst kan ändå läsa alla poster via ./data. {_BEHORIGHET_RAD}"),
                    excerpt=line.strip()[:160]))
                break
        else:
            if not skyddade and _WEBBFILTER.search(line):
                ut.append(Finding(
                    severity="LÅG", kind="behorighet", file=rel, line=i,
                    detail=("Listan filtreras på e-post i webbläsaren. Om syftet är att dölja andras poster "
                            f"är det inget skydd. {_BEHORIGHET_RAD}"),
                    excerpt=line.strip()[:160]))
    return ut


def review(src_dir: str, regler: dict[str, str] | None = None, serverfunktioner: bool = False) -> dict:
    """Statisk säkerhetsscan av appens källkod. Returnerar en auditbar verdikt-dict.
    `regler` = appens behörighetsregler per samling (registret), för behörighetsvarningen.
    `serverfunktioner` = ägaren har funktionen: server/ granskas också som serverkod."""
    rep = Report()
    regler = regler or {}
    for path in _iter_files(src_dir):
        try:
            if os.path.getsize(path) > _MAX_FILE:
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                body_full = fh.read()
                lines = body_full.splitlines()
        except Exception:  # noqa: BLE001
            continue
        rel = os.path.relpath(path, src_dir).replace(os.sep, "/")
        rep.findings.extend(_behorighetsfynd(rel, lines, regler))
        checks = CHECKS + _SERVER_CHECKS if serverfunktioner and rel.startswith("server/") else CHECKS
        for i, line in enumerate(lines, 1):
            if len(line) > 4000:  # minifierad rad — hoppa (för att inte spamma)
                continue
            for severity, kind, rx, detail in checks:
                if rx.search(line):
                    rep.findings.append(Finding(
                        severity=severity, kind=kind, file=rel, line=i, detail=detail,
                        excerpt=line.strip()[:160],
                    ))
        # Multiline-pass: fångar markup-vektorer (externa embeds) som sträcker sig över flera
        # rader och därför aldrig matchar i rad-scanningen ovan. Radnummer från match-offset.
        seen: set[tuple[str, int]] = set()
        for severity, kind, rx, detail in _MULTILINE_CHECKS:
            for m in rx.finditer(body_full):
                ln = body_full.count("\n", 0, m.start()) + 1
                if (kind, ln) in seen:
                    continue
                seen.add((kind, ln))
                rep.findings.append(Finding(
                    severity=severity, kind=kind, file=rel, line=ln, detail=detail,
                    excerpt=lines[ln - 1].strip()[:160] if ln - 1 < len(lines) else "",
                ))
    return rep.as_dict()
