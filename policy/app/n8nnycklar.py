"""n8n-nyckel per användare — så att flödet hamnar hos den som byggde det.

BAKGRUND (2026-09-16): flödesbygget använde EN nyckel för hela plattformen. Ett
API-skapat flöde hamnar i det projekt som nyckelns ägare har, så när en användare byggde ett
flöde landade det i administratörens n8n-vy. Användaren såg inte vad hen byggt och kunde inte aktivera
det. Att dela eller flytta flödet i efterhand går inte: projekt-API:t är licensgrindat
i den här n8n-versionen.

Lösningen är att varje byggare lägger in SIN EGEN nyckel, skapad i n8n under
Inställningar → n8n API. Plattformen lagrar den mot personens identitet och använder den
när just den personen bygger ett flöde. Finns ingen personlig nyckel används
plattformens (`N8N_API_KEY`) som förut — ingen blir av med något.

⚠️ DET HÄR ÄR RIKTIGA AUTENTISERINGSUPPGIFTER, INTE EN PROFILINSTÄLLNING.
Till skillnad från API-nyckellagret (S1) går de INTE att hasha: vi måste kunna skicka
nyckeln vidare till n8n, inte bara känna igen den. Konsekvenser som koden håller sig till:

  * Nyckeln lämnar aldrig servern igen. Endpointen svarar med "finns/saknas" och fyra
    sista tecknen — aldrig hela värdet. Den som tappat bort sin nyckel skapar en ny i
    n8n; vi är inte en lösenordshanterare.
  * Ingen kan läsa eller sätta någon annans nyckel. Identiteten kommer från SSO, inte
    från anropets kropp.
  * Nyckeln loggas aldrig, inte ens maskerad i felmeddelanden.
  * Filen ligger i projekt-volymen med samma skydd som övriga driftdata. Den som kommer
    åt volymen kommer åt nycklarna — precis som med `.env`. Det är avvägningen, och den
    är densamma som plattformen redan gjort för sina egna nycklar.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from .config import settings


def _sokvag() -> str:
    return os.path.join(settings.projects_dir, "_n8n_nycklar.json")


def _norm(email: str | None) -> str:
    return (email or "").strip().lower()


def _las() -> dict:
    try:
        with open(_sokvag(), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001 — saknad/trasig fil → tomt, aldrig krasch
        return {}


def _skriv(data: dict) -> None:
    p = _sokvag()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, p)
    try:
        os.chmod(p, 0o600)   # bäst-möjliga på filsystem som stödjer det
    except OSError:
        pass


def svans(nyckel: str | None) -> str:
    """Fyra sista tecknen — nog för att känna igen sin egen nyckel, inte för att bruka den."""
    n = (nyckel or "").strip()
    return f"…{n[-4:]}" if len(n) >= 4 else "…"


def satt(email: str | None, nyckel: str) -> dict:
    """Spara en persons nyckel. Returnerar status, ALDRIG nyckeln."""
    e = _norm(email)
    n = (nyckel or "").strip()
    if not e:
        raise ValueError("Ingen identitet — nyckeln kan inte knytas till någon.")
    if len(n) < 20:
        # n8n:s nycklar är JWT-liknande och långa. En kort sträng är nästan alltid ett
        # klippfel, och en trasig nyckel ger ett obegripligt 401 långt senare.
        raise ValueError("Det ser inte ut som en n8n-nyckel. Kopiera hela värdet.")
    data = _las()
    data[e] = {
        "nyckel": n,
        "sparad": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "svans": svans(n),
    }
    _skriv(data)
    return {"finns": True, "svans": svans(n), "sparad": data[e]["sparad"]}


def hamta(email: str | None) -> str | None:
    """Personens nyckel, eller None. Används bara för att anropa n8n."""
    post = _las().get(_norm(email))
    return (post or {}).get("nyckel") or None


def status(email: str | None) -> dict:
    """Vad gränssnittet får veta: finns den, och hur slutar den."""
    post = _las().get(_norm(email))
    if not post:
        return {"finns": False}
    return {"finns": True, "svans": post.get("svans") or "…",
            "sparad": post.get("sparad")}


def ta_bort(email: str | None) -> bool:
    data = _las()
    if _norm(email) in data:
        del data[_norm(email)]
        _skriv(data)
        return True
    return False


def agare() -> list[str]:
    """Vilka som lagt in en nyckel — för admin-översikt. Inga nycklar, bara adresser."""
    return sorted(_las().keys())
