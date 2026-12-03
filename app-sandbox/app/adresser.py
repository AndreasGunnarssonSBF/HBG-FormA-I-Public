# -*- coding: utf-8 -*-
"""FormA(I):s adresser och kommunprofil, härledda ur några få inställningar.

Tjänsterna bor på underdomäner till samma bas: forma, skapa, utbildning, fix,
formaapi och n8n. Basen kommer från miljövariabeln FORMAI_DOMAIN, som sätts i
serverns .env och skickas in av compose. Utan den gäller formai.example, alltså
precis dagens beteende.

Kommunprofilen (FORMAI_ORG_NAMN, FORMAI_ORG_ORT, FORMAI_MEJLDOMANER) säger vems
plattformen är: namnet i texter och AI-prompter, och vilka mejladresser som
räknas som organisationens egna ("hela organisationen", mejlmottagare). Utan variablerna
gäller Exempelbys värden, alltså dagens beteende. En annan kommun sätter sina.

Skriv aldrig in en adress, ett organisationsnamn eller en mejldomän rakt i koden
igen — importera härifrån. Annars är vi tillbaka i att en ändring kräver en
genomsökning av hela repot.

Den här filen är med flit identisk i policy, app-sandbox, training, agent-fixer
och lyssna: tjänsterna är egna containrar utan delat bibliotek. Ändrar du den,
ändra den i alla fem (policy/tests/test_adresser_profil.py kontrollerar det).
"""
from __future__ import annotations

import os

# Basdomänen. `.strip(". ")` gör att både "formai.example" och ".formai.example " funkar,
# så att en slarvig rad i .env inte ger adresser med dubbla punkter.
DOMAN: str = (os.getenv("FORMAI_DOMAIN") or "formai.example").strip().strip(".")


def url(vard: str) -> str:
    """https://<vard>.<doman> — utan avslutande snedstreck."""
    return f"https://{vard}.{DOMAN}"


FORMA = url("forma")              # huvudingången, säkra miljön
SKAPA = url("skapa")              # öppna miljön (eget GUI)
UTBILDNING = url("utbildning")    # utbildningstjänsten
FIX = url("fix")                  # AI-felfixaren
FORMAAPI = url("formaapi")        # publika API:et
N8N = url("n8n")                  # automationen

# Värdnamnen utan schema, för jämförelser mot X-Forwarded-Host och liknande.
FORMA_VARD = f"forma.{DOMAN}"
SKAPA_VARD = f"skapa.{DOMAN}"


# --- Kommunprofil -----------------------------------------------------------------

def _genitiv(namn: str) -> str:
    """Svensk genitiv: "Exempelby kommun" → "Exempelby kommuns", "Exempelby kommun" →
    "Exempelby kommuns". Slutar namnet på s, x eller z läggs inget till."""
    return namn if not namn or namn[-1].lower() in "sxz" else namn + "s"


# Organisationens namn som det skrivs i löptext: "medarbetare i Exempelby kommun".
ORG_NAMN: str = (os.getenv("FORMAI_ORG_NAMN") or "Exempelby kommun").strip()
# Genitiv, för "Exempelby kommuns AI-byggverkstad". Sätt FORMAI_ORG_GENITIV om regeln
# ovan blir fel för ert namn.
ORG_GENITIV: str = (os.getenv("FORMAI_ORG_GENITIV") or _genitiv(ORG_NAMN)).strip()
# Orten, för "i Exempelby" (var verksamheten och invånarna finns).
ORG_ORT: str = (os.getenv("FORMAI_ORG_ORT") or "Exempelby").strip()

# Organisationens egna mejldomäner, kommaseparerade. Den första är huvuddomänen och
# används i exempel och platshållare. Adresser på de här domänerna räknas som
# organisationens: de släpps in på appar delade med "hela organisationen" och får ta emot mejl.
MEJLDOMANER: tuple[str, ...] = tuple(
    d.strip().lower().lstrip("@")
    for d in (os.getenv("FORMAI_MEJLDOMANER") or "kommun.example").split(",")
    if d.strip().lstrip("@")
)
MEJLDOMAN: str = MEJLDOMANER[0] if MEJLDOMANER else "exempel.se"

# Driftleverantören, som den nämns i användartexter: "Servern drivs av <…> och står i Sverige".
DRIFTLEVERANTOR: str = (os.getenv("FORMAI_DRIFTLEVERANTOR") or "er driftleverantör").strip()


def _karta_mitt(varde: str | None) -> str:
    """"lat,lon" → "62.387, 16.325". Fel form eller utanför jordklotet ger standardvärdet."""
    try:
        lat, lon = (float(x) for x in (varde or "").split(","))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return f"{lat:g}, {lon:g}"
    except ValueError:
        pass
    return "62.387, 16.325"


# Kartans mittpunkt i appar som byggs med karta (byggprompten), t.ex. FORMAI_KARTA_MITT=62.387,16.325.
KARTA_MITT: str = _karta_mitt(os.getenv("FORMAI_KARTA_MITT"))


def _modellnamn(varde: str | None, standard: str) -> str:
    """Ett modellnamn i gatewayen ("formai-coder", "qwen3:4b") – annat ger standardvärdet."""
    v = (varde or "").strip()
    ok = 0 < len(v) <= 64 and v[0].isalnum() and all(c.isalnum() or c in "._:-/" for c in v)
    return v if ok else standard


# Öppna spårets modell: vad öppen information byggs och besvaras med när ingen annan modell
# begärts (gatewayens modellnamn). Standard = molnmodellen. En installation utan molnnycklar
# sätter den lokala modellen här, så att gränssnittet säger var det faktiskt körs.
# Klassningen gäller som förut: allt som inte är öppet går till den lokala modellen ändå.
OPPEN_MODELL: str = _modellnamn(os.getenv("FORMAI_OPEN_MODEL"), "formai-cloud")


def ar_org_mejl(adress: str | None) -> bool:
    """True om adressen ligger exakt på en av organisationens mejldomäner.

    Exakt domän efter @: `x@sub.kommun.example` och `x@kommun.example.evil.com`
    räknas INTE. Tom lista (felstavad variabel) ger False för alla — fail-closed."""
    a = (adress or "").strip().lower()
    return any(a.endswith("@" + d) for d in MEJLDOMANER)


def exempel_mejl(lokal: str = "fornamn.efternamn") -> str:
    """En exempeladress på huvuddomänen, för platshållare och prompter."""
    return f"{lokal}@{MEJLDOMAN}"


# Platshållare i texter och prompter. Hakparenteser i stället för {} så att de går att
# blanda med str.format-mallar och JSON/JS-exempel utan att krocka.
PLATSHALLARE: dict[str, str] = {
    "[[ORG_NAMN]]": ORG_NAMN,
    "[[ORG_GENITIV]]": ORG_GENITIV,
    "[[ORG_ORT]]": ORG_ORT,
    "[[MEJLDOMAN]]": MEJLDOMAN,
    "[[DRIFTLEVERANTOR]]": DRIFTLEVERANTOR,
    "[[KARTA_MITT]]": KARTA_MITT,
}


def fyll(text: str) -> str:
    """Byter platshållarna mot kommunprofilens värden:
    fyll("medarbetare i [[ORG_NAMN]]") → "medarbetare i Exempelby kommun"."""
    for nyckel, varde in PLATSHALLARE.items():
        text = text.replace(nyckel, varde)
    return text
