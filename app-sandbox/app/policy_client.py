"""Anropar policy-tjänstens auto-klassning efter publicering (F-11, Option 1).

Tvingar fram dataklassning serverside så att en publicerad app aldrig fastnar på
"ej klassad". Best-effort: ett klassnings-fel får ALDRIG fälla ett lyckat bygge.
"""
from __future__ import annotations

import httpx

from . import ai_client as ai
from . import llm_user
from .config import settings
from .generate import MAX_USER_CHARS_ABSOLUTE


async def is_admin(email: str | None) -> bool:
    """Fråga policy om användaren är (LLM-)admin (S3, GENOMGANG). Används för att server-side
    neka molnmodeller för icke-admins — oberoende av UI. **Fail-closed:** fel/timeout/okänd
    identitet → False, så ingen av misstag får molnmodell."""
    if not email or not settings.policy_url:
        return False
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(settings.policy_url.rstrip("/") + "/admin/status",
                            headers={"X-Auth-Request-Email": email})
        if r.status_code == 200:
            return bool(r.json().get("is_admin"))
    except Exception:  # noqa: BLE001 — policy nere/timeout → fail-closed
        return False
    return False


_FUNKTION_CACHE: dict[tuple[str, str], tuple[float, bool]] = {}
_FUNKTION_CACHE_SEK = 30.0


async def har_funktion(fid: str, email: str | None) -> bool:
    """Är funktionen `fid` påslagen för `email`? Policys /funktioner slår ihop flaggan
    (funktioner.py) och funktionsgruppen (funktionsgrupper.py) per person.
    **Fail-closed:** policy nere, okänt id eller ingen identitet → False. Cachas 30 s,
    så att en flagga som slås av biter inom en halv minut."""
    import time
    if not email or not settings.policy_url:
        return False
    nyckel = (fid, email.strip().lower())
    nu = time.monotonic()
    traff = _FUNKTION_CACHE.get(nyckel)
    if traff and nu - traff[0] < _FUNKTION_CACHE_SEK:
        return traff[1]
    svar = False
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(settings.policy_url.rstrip("/") + "/funktioner",
                            headers={"X-Auth-Request-Email": nyckel[1]})
        if r.status_code == 200:
            svar = any(f.get("id") == fid and f.get("pa") is True
                       for f in (r.json().get("funktioner") or []) if isinstance(f, dict))
    except Exception:  # noqa: BLE001 — policy nere/timeout → fail-closed
        return False
    _FUNKTION_CACHE[nyckel] = (nu, svar)
    return svar


# Klass → tillåtna modeller. Cachas kort: ./ai/chat kan anropas i en loop av en app,
# och klassningspolicyn ändras sällan (en yaml som läses om vid ändring).
_MODELL_CACHE: dict[str, tuple[float, list[str], str]] = {}
_CACHE_SEK = 300.0


async def tillatna_modeller(klass: str | None) -> tuple[list[str], str] | None:
    """Vilka modeller får en app med den här dataklassen använda? (policy äger regeln)

    Returnerar `(tillåtna, förvald)` eller None när klassen är okänd/policy inte svarar.
    Anroparen ska då falla tillbaka på den LOKALA modellen — aldrig på den begärda.

    Reglerna får inte dupliceras här: klassning.yaml säger t.ex. att 'intern' inte når
    frontier (USA-infra), och det är policy som äger den listan. Se
    policy/app/classification.py::decide_model.
    """
    k = (klass or "").strip().lower()
    if not k or not settings.policy_url:
        return None
    import time
    nu = time.monotonic()
    traff = _MODELL_CACHE.get(k)
    if traff and nu - traff[0] < _CACHE_SEK:
        return traff[1], traff[2]
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.post(settings.policy_url.rstrip("/") + "/classification/decide",
                             json={"klass": k})
        if r.status_code != 200:
            return None
        d = r.json()
        tillatna = [str(m) for m in (d.get("allowed_models") or [])]
        forvald = str(d.get("default_model") or "")
        if not tillatna or not forvald:
            return None
    except Exception:  # noqa: BLE001 — policy nere → anroparen kör lokalt (fail-closed)
        return None
    _MODELL_CACHE[k] = (nu, tillatna, forvald)
    return tillatna, forvald


async def iterationsmodell(app_klass: str | None, text: str,
                           requested_model: str,
                           etiketter: list | None = None,
                           project_id: str | None = None) -> tuple[str, str] | None:
    """Modell + klass för en ÄNDRING i en redan klassad app. None = policy svarade inte.

    Anroparen ska då falla tillbaka på den vanliga klassningen (fail-closed): ett tyst
    policy-fel får aldrig bli en tyst uppgradering till moln. Med project_id höjer policy
    appens sparade klass när ändringen innehåller faktiska uppgifter (K-2, 2026-11-21).
    """
    if not settings.policy_url:
        return None
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.post(settings.policy_url.rstrip("/") + "/classification/iteration",
                             json={"app_klass": app_klass, "text": text[:MAX_USER_CHARS_ABSOLUTE],
                                   "requested_model": requested_model,
                                   "etiketter": etiketter or [],
                                   "project_id": project_id or ""})
        if r.status_code != 200:
            return None
        d = r.json()
        modell, klass = d.get("effective_model"), d.get("klass")
        if not modell:
            return None
        return str(modell), str(klass or "")
    except Exception:  # noqa: BLE001 — policy nere → vanlig klassning tar över
        return None


async def rod_linje(text: str, project_id: str | None = None) -> str | None:
    """Stoppar en röd linje den här beskrivningen? Skälet som text, annars None.

    Spärren måste sitta här och inte bara i promptrutan: fram till 2026-11-02 stod det i
    rutan att beskrivningen "får inte byggas", men både generering och bygge körde ändå och
    träffen loggades bara i efterhand. FAIL-CLOSED: går kontrollen inte att göra byggs inget.
    Träffen loggas av policy (`/redlines/check`)."""
    if not settings.policy_url:
        return None
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.post(settings.policy_url.rstrip("/") + "/redlines/check",
                             json={"description": (text or "")[:MAX_USER_CHARS_ABSOLUTE],
                                   "project_id": project_id})
        r.raise_for_status()
        d = r.json()
    except Exception:  # noqa: BLE001
        return "Beskrivningen kunde inte kontrolleras mot organisationens röda linjer just nu. Försök igen om en stund."
    if d.get("blocked"):
        return str(d.get("reason") or "Beskrivningen rör en användning som inte är tillåten.")
    return None


async def registrera_etiketter(project_id: str, etiketter: list) -> None:
    """Skriv bilagornas Purview-etiketter i appens project.md (policy äger formatet och
    avgör om de påverkar klassen). Best-effort: ett fel här får aldrig störa bygget."""
    if not settings.policy_url or not etiketter:
        return
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.post(settings.policy_url.rstrip("/") + "/classification/etiketter",
                             json={"project_id": project_id, "etiketter": etiketter})
            r.raise_for_status()
    except Exception as e:  # noqa: BLE001 — registreringen är best-effort
        print(f"[policy_client] etiketter kunde inte registreras for {project_id}: {e}", flush=True)


async def is_data_admin(email: str | None) -> bool:
    """Fråga policy om användaren är DS-Admin (dataskydds-admin). Används för att gata
    egress-allowlist-administrationen (samma roll som klassningsorden). **Fail-closed.**"""
    if not email or not settings.policy_url:
        return False
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(settings.policy_url.rstrip("/") + "/classification/status",
                            headers={"X-Auth-Request-Email": email})
        if r.status_code == 200:
            return bool(r.json().get("is_data_admin"))
    except Exception:  # noqa: BLE001 — policy nere → fail-closed
        return False
    return False


async def classify_app(project_id: str, title: str, description: str, summary: str = "",
                       requested_class: str | None = None,
                       kallkod_falt: list[str] | None = None) -> None:
    """Trigga policyns klassning + '## Översikt' för en nyss publicerad app. Sväljer alla fel.
    requested_class ('öppen') = användarens Skapa-lane-val; hedras bara om inga PII-signaler.
    kallkod_falt = personfälten i importerad kod (kallsignaler.personfalt); kan bara höja."""
    if not settings.policy_url:
        return
    payload = {
        "project_id": project_id,
        "title": title or project_id,
        # Hela beskrivningen klassas (se generate.py) — persondata får inte gömma sig
        # bakom en trunkering. Klassningen är offline substrängs-matchning.
        "description": (description or title or "").strip()[:MAX_USER_CHARS_ABSOLUTE],
        "summary": (summary or "").strip()[:12000],
        "requested_class": requested_class,
    }
    if kallkod_falt:
        payload["kallkod_falt"] = list(kallkod_falt)
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(settings.policy_url + "/classification/classify-app", json=payload)
            r.raise_for_status()
    except Exception as e:  # noqa: BLE001 — klassning är best-effort, aldrig blockerande
        print(f"[policy_client] klassning misslyckades for {project_id}: {e}", flush=True)


async def ensure_project_md(project_id: str, title: str = "") -> None:
    """Skapa project.md (byggdagboken) så fort ett bygge STARTAR — innan publicering.
    Idempotent serverside (rör aldrig en befintlig fil). Best-effort: ett fel får aldrig
    störa själva genereringen."""
    if not settings.policy_url:
        return
    try:
        params = {"title": title.strip()[:200]} if title.strip() else {}
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.post(
                settings.policy_url.rstrip("/") + f"/project-md/{project_id}/ensure",
                params=params,
            )
            r.raise_for_status()
    except Exception as e:  # noqa: BLE001 — byggdagboken är best-effort, aldrig blockerande
        print(f"[policy_client] ensure project.md misslyckades for {project_id}: {e}", flush=True)


async def resolve_open_lane(description: str, requested_open: bool) -> bool:
    """Skapa öppen lane: avgör om appen FAKTISKT hamnar i öppna lanen. True bara om användaren
    bad om det OCH klassningen säger 'öppen' (dvs inga person-/känslig-/insamlings-signaler som
    bouncar tillbaka). Återanvänder guard-model (skriver inget). Fail-safe: fel/osäkert → False
    (säker lane). Avgör öppen-lane-prompt + att förkontrollen släpper allowlistade embeds."""
    if not requested_open or not settings.policy_url:
        return False
    try:
        async with httpx.AsyncClient(timeout=6) as c:
            r = await c.post(settings.policy_url.rstrip("/") + "/classification/guard-model",
                             json={"description": (description or "")[:MAX_USER_CHARS_ABSOLUTE],
                                   "requested_model": settings.ai_standard_model, "requested_class": "öppen"})
        if r.status_code == 200:
            return (r.json().get("klass") or "") == "öppen"
    except Exception:  # noqa: BLE001 — policy nere → fail-safe säker lane
        return False
    return False


# --- Server-side översikt (Alt B): generera när bolt inte skickar någon --------
_KEEP_EXT = (".html", ".md", ".txt", ".json", ".js", ".jsx", ".ts", ".tsx", ".css")


def _excerpt(files: list, max_total: int = 6000) -> str:
    """Plocka läsbara källfiler (package.json/README/index/App först) som underlag."""
    def rank(p: str) -> int:
        p = p.lower()
        if p.endswith("package.json"):
            return 0
        if "readme" in p:
            return 1
        if p.endswith("index.html"):
            return 2
        if "app." in p or "main." in p:
            return 3
        return 5

    out: list[str] = []
    total = 0
    for f in sorted(files or [], key=lambda f: rank(str(getattr(f, "path", "")))):
        p = str(getattr(f, "path", ""))
        if getattr(f, "encoding", "utf8") == "base64" or not p.lower().endswith(_KEEP_EXT):
            continue
        c = (getattr(f, "content", "") or "")
        if "node_modules/" in p or "/dist/" in p:
            continue
        if len(c) > 2500:
            c = c[:2500] + " …"
        chunk = f"--- {p} ---\n{c}\n"
        if total + len(chunk) > max_total:
            break
        out.append(chunk)
        total += len(chunk)
    return "\n".join(out)


async def _modell_for_text(text: str, onskad: str) -> str:
    """Klassningsgrinden för ett systemanrop: den önskade modellen om texten får gå dit,
    annars den lokala. Fail-closed: policy nere/timeout → lokal."""
    if not settings.policy_url:
        return settings.ai_chat_model
    try:
        async with httpx.AsyncClient(timeout=6) as c:
            r = await c.post(settings.policy_url.rstrip("/") + "/classification/guard-model",
                             json={"description": (text or "")[:MAX_USER_CHARS_ABSOLUTE],
                                   "requested_model": onskad})
        if r.status_code == 200:
            j = r.json()
            return (j.get("effective_model") or settings.ai_chat_model) if j.get("changed") else onskad
    except Exception:  # noqa: BLE001 — policy nere → fail-closed lokal
        pass
    return settings.ai_chat_model


async def gen_overview(title: str, description: str, files: list) -> str:
    """Generera en kort svensk översikt av appen för byggdagboken (best-effort).

    Modellen följer klassningen: öppet innehåll → GPT-5.5 (pilotbeslut 2026-09-30), annars
    lokalt. Förut ALLTID lokalt — ~700 tokens efter varje bygge, alltså en minut till av
    den enda GPU-strömmen, även för appar som redan byggts i molnet."""
    if not settings.gateway_api_key:
        return ""
    try:
        excerpt = _excerpt(files)
        modell = await _modell_for_text(f"{title}\n{description}\n{excerpt}", settings.ai_standard_model)
        msgs = [
            {"role": "system", "content":
                "Du skriver en kort, saklig ÖVERSIKT på svenska (2–4 stycken) av vad en webbapp "
                "gör, för en byggdagbok (project.md). Ta med: syfte, huvudfunktioner och kort "
                "vilken teknik/vilka beroenden. Löpande text utan kod och utan rubriker. "
                "Max ~1500 tecken."},
            {"role": "user", "content":
                f"Apptitel: {title}\nKort beskrivning: {description}\n\nUtdrag ur appens filer:\n{excerpt}"},
        ]
        # Systemjobb (byggdagboken) — ingen mänsklig avsändare i kedjan. Egen bucket i
        # spend-loggen så att den inte blandas med användarnas anrop.
        status, data = await ai.chat(msgs, modell, 0.2, 700, user_email=llm_user.SYSTEM)
        if status == 200 and isinstance(data, dict):
            return (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
    except Exception as e:  # noqa: BLE001 — översikt är best-effort
        print(f"[policy_client] overview-generering misslyckades: {e}", flush=True)
    return ""
