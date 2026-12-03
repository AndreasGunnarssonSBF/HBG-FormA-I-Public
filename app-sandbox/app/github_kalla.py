"""GitHub-repo som källa för importen (2026-11-23).

Lovable, Bolt, Replit, Base44 och v0 kan alla lägga projektet i ett GitHub-repo. Förut fick
användaren ladda ner en ZIP och välja den; nu räcker adressen. Servern hämtar repots zip och
skickar den vidare oförändrad. Webbläsaren packar upp den precis som en vald ZIP
(`packaUppZip`), och importen går sedan genom samma bygge som allt annat.

Bara publika repon på github.com, och bara från `codeload.github.com`. Adressen tolkas till
ägare, repo, gren och mapp med strikta mönster, och hämtadressen byggs av dem. Det som
användaren skrev blir aldrig en URL som servern anropar (ingen SSRF). Ingen token och ingen
inloggning: ett privat repo svarar 404 och användaren får laddat ner ZIP:en själv.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MAX_BYTE = 40 * 1024 * 1024   # zippen; node_modules ligger sällan i ett repo
HAMTA_FRAN = "https://codeload.github.com"

_AGARE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_SEGMENT = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


class GithubFel(ValueError):
    """Adressen går inte att tolka som ett GitHub-repo."""


@dataclass(frozen=True)
class Kandidat:
    agare: str
    repo: str
    ref: str          # "HEAD" = repots standardgren
    undermapp: str    # "" = hela repot

    @property
    def url(self) -> str:
        ref = self.ref if self.ref == "HEAD" else f"refs/heads/{self.ref}"
        return f"{HAMTA_FRAN}/{self.agare}/{self.repo}/zip/{ref}"

    @property
    def tag_url(self) -> str:
        return f"{HAMTA_FRAN}/{self.agare}/{self.repo}/zip/refs/tags/{self.ref}"


def _segment_ok(s: str) -> bool:
    return bool(_SEGMENT.match(s)) and s not in (".", "..")


def tolka(adress: str) -> list[Kandidat]:
    """Adress → kandidater att prova i ordning.

    Tar emot `https://github.com/o/r`, `github.com/o/r.git`, `o/r`, `git@github.com:o/r.git`
    och `…/tree/<gren>/<mapp>`. En gren kan innehålla `/` (feature/x), så `tree/a/b/c` ger
    kandidaterna gren `a` med mapp `b/c`, gren `a/b` med mapp `c` och gren `a/b/c`.
    """
    s = (adress or "").strip()
    if not s or len(s) > 500 or any(c.isspace() for c in s):
        raise GithubFel("Skriv adressen till repot, till exempel https://github.com/organisationens-team/min-app.")
    s = re.sub(r"^git@github\.com:", "github.com/", s, flags=re.I)
    s = re.sub(r"^(?:https?://)?(?:www\.)?", "", s, flags=re.I)
    s = s.split("#", 1)[0].split("?", 1)[0].rstrip("/")
    delar = s.split("/")
    if delar and delar[0].lower() == "github.com":
        delar = delar[1:]
    elif delar and "." in delar[0]:
        raise GithubFel("Bara repon på github.com går att hämta. Ligger koden någon annanstans: "
                        "ladda ner den som ZIP och välj filen under Ladda upp filer.")
    if len(delar) < 2:
        raise GithubFel("Adressen behöver både ägare och repo, till exempel github.com/organisationens-team/min-app.")
    agare, repo = delar[0], re.sub(r"\.git$", "", delar[1], flags=re.I)
    if not _AGARE.match(agare) or not _REPO.match(repo) or repo in (".", ".."):
        raise GithubFel("Det där ser inte ut som en adress till ett GitHub-repo.")
    rest = delar[2:]
    if not rest:
        return [Kandidat(agare, repo, "HEAD", "")]
    if rest[0] not in ("tree", "archive") or len(rest) < 2:
        raise GithubFel("Använd adressen till repot eller till en mapp i det (…/tree/main/mapp).")
    seg = rest[1:]
    if rest[0] == "archive":   # github.com/o/r/archive/refs/heads/main.zip
        ref = re.sub(r"\.zip$", "", "/".join(seg))
        ref = re.sub(r"^refs/(heads|tags)/", "", ref)
        seg = ref.split("/")
    if not all(_segment_ok(x) for x in seg):
        raise GithubFel("Grenen eller mappen i adressen har tecken som inte går att använda.")
    return [Kandidat(agare, repo, "/".join(seg[:i]), "/".join(seg[i:]))
            for i in range(1, len(seg) + 1)]
