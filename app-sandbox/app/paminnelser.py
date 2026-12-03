"""Påminnelser som en byggd app kan lägga själv — plattformens svar på "meddela mig".

Bakgrund (2026-09-23): en verksamhet beskrev en uppföljningstjänst där 22 områden har
olika frekvens och ansvarig handläggare ska påminnas när det är dags. Svaret var tills nu
"det där är ett n8n-flöde, inte en app" — och beställaren invände med rätta:

    *"FormA(I) är en vibecoding-plattform och våra användare ska inte kunna n8n eller
    att en app ska delas i 3 delar."*

Den som beskriver vad hen vill ha ska få det. Alltså flyttar plattformen gränsen i
stället för att be människan anpassa sig till den: appen lägger en påminnelse, och
plattformen ser till att den skickas — också när ingen har appen öppen.

**Vad detta INTE är:** en väg ut på internet. Påminnelsen går till en adress i organisationen
(samma domänspärr som allt annat utskick), texten skrivs av appen, och ingenting hämtas
utifrån. Behöver man hämta från en extern källa är det fortfarande ett flöde i n8n.

⚠️ PERSONUPPGIFTER I PÅMINNELSER: texten mejlas, och mejl lämnar plattformen. En
påminnelse ska säga *att* något ska göras och *var* det finns — aldrig referera
innehållet i ett känsligt underlag. Apparna får den regeln i systemprompten, och
`rimlig_text()` håller emot det grövsta (personnummer).
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone

from .config import settings

# Hur ofta en påminnelse återkommer. Namnen är de verksamheten använder — "kvartalsvis",
# inte "P3M" — eftersom de skrivs av en modell som fått en beskrivning på svenska.
UPPREPNINGAR: dict[str, int | None] = {
    "en gång": None,
    "dagligen": 1,
    "veckovis": 7,
    "varannan vecka": 14,
    "månadsvis": 30,
    "kvartalsvis": 91,
    "halvårsvis": 182,
    "årligen": 365,
}

# Ett personnummer i ett mejl är inte en påminnelse, det är ett läckage.
PERSONNUMMER = re.compile(r"\b(19|20)?\d{6}[-+]?\d{4}\b")

MAX_PER_APP = 500          # en app som lägger fler än så har fastnat i en loop
MAX_TEXT = 4000


def _sokvag() -> str:
    return os.path.join(settings.apps_dir, "_paminnelser.json")


def _las() -> list[dict]:
    p = _sokvag()
    if not os.path.exists(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, list) else []
    except Exception:  # noqa: BLE001 — trasig fil får inte fälla en app
        return []


def _skriv(rader: list[dict]) -> None:
    p = _sokvag()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rader, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def _nu() -> datetime:
    return datetime.now(timezone.utc)


def _tolka_tid(nar: str) -> datetime:
    """"2026-10-01" eller "2026-10-01T08:00" → UTC-tidpunkt. Ett datum utan klockslag
    blir 08:00 lokal morgon: en påminnelse som kommer 02:00 läses inte av någon."""
    text = (nar or "").strip()
    if not text:
        raise ValueError("Tidpunkten saknas.")
    try:
        if len(text) == 10:
            d = datetime.fromisoformat(text).replace(hour=8, minute=0)
        else:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError("Tidpunkten går inte att tolka (använd 2026-10-01 "
                         "eller 2026-10-01T08:00).") from e
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def rimlig_text(amne: str, text: str) -> None:
    """Sista spärren mot att känsligt innehåll åker ut i ett mejl."""
    if PERSONNUMMER.search(f"{amne} {text}"):
        raise ValueError(
            "Påminnelsen innehåller vad som ser ut som ett personnummer. En påminnelse "
            "ska säga ATT något ska göras och var det finns — inte återge innehållet.")
    if len(text or "") > MAX_TEXT:
        raise ValueError(f"Texten är för lång (max {MAX_TEXT} tecken).")


def lagg(project_id: str, till: str, amne: str, text: str, nar: str,
         upprepning: str = "en gång", skapad_av: str | None = None) -> dict:
    """Lägg en påminnelse. Höjer ValueError med en text som är skriven för att visas."""
    upp = (upprepning or "en gång").strip().lower()
    if upp not in UPPREPNINGAR:
        raise ValueError(f"Okänd upprepning '{upprepning}'. Välj en av: "
                         + ", ".join(UPPREPNINGAR))
    if not (till or "").strip() or "@" not in till:
        raise ValueError("Ogiltig mottagaradress.")
    if not (amne or "").strip():
        raise ValueError("Ämnesraden saknas.")
    rimlig_text(amne, text)
    forfaller = _tolka_tid(nar)

    rader = _las()
    if sum(1 for r in rader if r.get("app_id") == project_id and r.get("aktiv")) >= MAX_PER_APP:
        raise ValueError(f"Appen har redan {MAX_PER_APP} aktiva påminnelser.")
    rad = {
        "id": uuid.uuid4().hex[:12],
        "app_id": project_id,
        "till": till.strip().lower(),
        "amne": amne.strip(),
        "text": (text or "").strip(),
        "forfaller": forfaller.isoformat(timespec="seconds"),
        "upprepning": upp,
        "aktiv": True,
        "skapad": _nu().isoformat(timespec="seconds"),
        "skapad_av": (skapad_av or "").strip().lower() or None,
        "skickad_senast": None,
        "antal_skick": 0,
    }
    rader.append(rad)
    _skriv(rader)
    return rad


def lista(project_id: str, inkludera_avstangda: bool = False) -> list[dict]:
    rader = [r for r in _las() if r.get("app_id") == project_id]
    if not inkludera_avstangda:
        rader = [r for r in rader if r.get("aktiv")]
    return sorted(rader, key=lambda r: r.get("forfaller") or "")


def ta_bort(project_id: str, paminnelse_id: str) -> bool:
    """Stänger av påminnelsen (raderar inte historiken — samma princip som vakten)."""
    rader = _las()
    traff = False
    for r in rader:
        if r.get("app_id") == project_id and r.get("id") == paminnelse_id and r.get("aktiv"):
            r["aktiv"] = False
            r["avstangd"] = _nu().isoformat(timespec="seconds")
            traff = True
    if traff:
        _skriv(rader)
    return traff


def forfallna(nu: datetime | None = None) -> list[dict]:
    """Påminnelser som ska skickas nu. Ren läsning — skickandet görs av köraren."""
    tid = nu or _nu()
    ut = []
    for r in _las():
        if not r.get("aktiv"):
            continue
        try:
            if _tolka_tid(r.get("forfaller") or "") <= tid:
                ut.append(r)
        except ValueError:
            continue  # trasig rad blockerar inte de andra
    return ut


def kvittera(paminnelse_id: str, lyckades: bool, nu: datetime | None = None) -> dict | None:
    """Bokför ett utskick och flytta fram (eller stäng av) påminnelsen.

    Misslyckat utskick flyttar INTE fram tiden — då försöker nästa körning igen. En
    påminnelse som tappas för att mejlservern hickade är värre än en som kommer sent.
    """
    tid = nu or _nu()
    rader = _las()
    traff = None
    for r in rader:
        if r.get("id") != paminnelse_id:
            continue
        traff = r
        if not lyckades:
            r["sista_fel"] = tid.isoformat(timespec="seconds")
            break
        r["skickad_senast"] = tid.isoformat(timespec="seconds")
        r["antal_skick"] = int(r.get("antal_skick") or 0) + 1
        r.pop("sista_fel", None)
        dagar = UPPREPNINGAR.get(r.get("upprepning") or "en gång")
        if dagar is None:
            r["aktiv"] = False
        else:
            # Räkna framåt från den FÖRFALLNA tiden, inte från nu: annars glider en
            # månadsvis påminnelse några timmar varje gång körningen är sen.
            nasta = _tolka_tid(r["forfaller"]) + timedelta(days=dagar)
            while nasta <= tid:
                nasta += timedelta(days=dagar)
            r["forfaller"] = nasta.isoformat(timespec="seconds")
        break
    if traff:
        _skriv(rader)
    return traff
