"""Plattformens ENDA utgående e-postväg.

Före 2026-09-10 fanns SMTP-koden bara inne i `integrity.py`, och n8n hade sin egen
credential-hantering vid sidan om. Två sändare betyder två ställen att ändra den dag
organisationen ger oss en riktig relay — och två ställen att glömma.

Sedan 2026-11-18 skickar plattformen som `"FormA(I)" <noreply@formai.example>` via Resend
(`FIXER_SMTP_HOST=smtp.resend.com`, port 465, användare `resend`, lösenordet = API-nyckeln;
domänen signeras med DKIM `resend._domainkey.formai.example`, Resends EU-region). Före det var
avsändaren ett privat Gmail-konto — mejlen såg ut som nätfiske och kanalen hade dött med
kontot. Bytet gjordes i `.env` på ett ställe, precis som modulen är byggd för; samma
inställningar läses av felfixaren (agent-fixer) och Lyssna. Gamla värden: `.env.bak-gmail-*`.

Kvar på sikt: en relay i organisationens M365 (PLAN_mejlutskick.md) så att avsändaren kan vara
@kommun.example — Resend är fortfarande en extern leverantör.
"""
from __future__ import annotations

import os
import re
import smtplib
import ssl
from email.message import EmailMessage

from . import adresser

# Mottagardomäner som får ta emot. En endpoint som skickar mejl är en spam-relay om
# vem som helst får stå som mottagare — och det värsta som kan hända oss är att
# plattformen används för att mejla utomstående i organisationens namn.
TILLATNA_DOMANER = tuple(
    d.strip().lower()
    # Utan NOTIFY_ALLOWED_DOMAINS gäller organisationens egna domäner (FORMAI_MEJLDOMANER).
    for d in (os.environ.get("NOTIFY_ALLOWED_DOMAINS") or ",".join(adresser.MEJLDOMANER)).split(",")
    if d.strip()
)

_EPOST_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default) or default


def konfigurerad() -> bool:
    return bool(_env("FIXER_SMTP_HOST"))


def mottagare_ok(adress: str) -> bool:
    """Giltig adress OCH på en tillåten domän. Båda krävs."""
    a = (adress or "").strip().lower()
    if not _EPOST_RE.match(a):
        return False
    doman = a.rsplit("@", 1)[-1]
    return any(doman == d or doman.endswith("." + d) for d in TILLATNA_DOMANER)


def skicka(till: str, amne: str, text: str, kontrollera_doman: bool = True,
           html: str | None = None) -> tuple[bool, str]:
    """Skicka ett mejl. Returnerar (ok, notis) — kastar aldrig.

    `html` lägger till en formaterad version SOM ALTERNATIV — aldrig i stället för
    `text`. Mejlet blir multipart/alternative: läsaren visar HTML om den kan, annars
    texten. Skäl att aldrig skicka bara HTML: skärmläsare, mejlklienter som blockerar
    HTML, och skräppostfilter som betygsätter HTML-only-post hårdare. Avsändaren är
    ännu ett gmail-konto (se modulens topp) — vi har inget spamrykte att slösa med.

    Anroparen ska kunna logga utfallet utan att förlora sin egen händelse om posten
    inte gick fram; det var därför integritetsvakten aldrig tappade en körning bara för
    att mejlet fastnade.

    `kontrollera_doman=False` används av interna larm vars mottagare står i vår egen
    `.env` (INTEGRITY_MAIL_TO). Domänlistan finns för att stoppa adresser som kommer in
    över nätet — att låta den tysta integritetsvakten för att någon satt en annan
    mottagaradress vore att bygga in ett larm som kan slockna av misstag.
    """
    if not konfigurerad():
        return False, "e-post ej konfigurerad (FIXER_SMTP_HOST saknas)"
    if not (till or "").strip():
        return False, "ingen mottagare angiven"
    if kontrollera_doman and not mottagare_ok(till):
        return False, f"mottagaren tillåts inte (endast {', '.join(TILLATNA_DOMANER)})"

    host = _env("FIXER_SMTP_HOST")
    port = int(_env("FIXER_SMTP_PORT", "587") or "587")
    user, pw = _env("FIXER_SMTP_USER"), _env("FIXER_SMTP_PASS")
    avsandare = _env("FIXER_MAIL_FROM") or user
    starttls = _env("FIXER_SMTP_STARTTLS", "true").lower() in ("1", "true", "yes")

    msg = EmailMessage()
    msg["Subject"] = (amne or "(utan ämne)")[:200]
    msg["From"] = avsandare
    msg["To"] = till
    msg.set_content(text or "")
    if html:
        msg.add_alternative(html, subtype="html")

    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=30,
                                  context=ssl.create_default_context()) as s:
                if user:
                    s.login(user, pw)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=30) as s:
                if starttls:
                    s.starttls(context=ssl.create_default_context())
                if user:
                    s.login(user, pw)
                s.send_message(msg)
    except Exception as e:  # noqa: BLE001 — mejlfel får aldrig fälla anroparens flöde
        return False, f"kunde inte skicka: {type(e).__name__}: {e}"
    return True, f"skickat till {till}"
