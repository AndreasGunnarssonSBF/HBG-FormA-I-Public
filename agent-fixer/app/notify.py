"""E-postnotis när ett jobb är klart (best-effort — får ALDRIG krascha workern).

Varför e-post och inte GitHub-notis: PR:en skapas med en administratörs EGNA GitHub-token, så
GitHub ser honom som författare och skickar aldrig notis om ens egna handlingar.
Därför en egen kanal. Konfigureras via env (allt tomt = notiser av, tyst no-op):

  FIXER_SMTP_HOST      t.ex. smtp.office365.com  (tomt => notiser av)
  FIXER_SMTP_PORT      587 (STARTTLS, default) eller 465 (implicit TLS)
  FIXER_SMTP_USER      inloggning (om servern kräver auth; annars tomt)
  FIXER_SMTP_PASS      lösenord/app-lösenord
  FIXER_SMTP_STARTTLS  "true" (default) för port 587; ignoreras för 465
  FIXER_MAIL_FROM      avsändaradress (default = SMTP_USER)
  FIXER_MAIL_TO        mottagare (t.ex. fornamn.efternamn@exempel.se)
"""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage


def _env(name: str, default: str = "") -> str:
    """Läs konfiguration. SMTP-uppgifterna läses via `env_scrub` eftersom de tas bort
    ur `os.environ` vid uppstart — annars hade mejlnotisen slutat fungera när
    hemligheterna städades bort (se env_scrub.py)."""
    from . import env_scrub
    return env_scrub.hemlighet(name, default).strip()


def email_configured() -> bool:
    return bool(_env("FIXER_SMTP_HOST") and _env("FIXER_MAIL_TO")
                and (_env("FIXER_MAIL_FROM") or _env("FIXER_SMTP_USER")))


def send(subject: str, body: str) -> tuple[bool, str]:
    """Skickar ett textmejl. Returnerar (ok, kort statuslogg). Kastar aldrig."""
    if not email_configured():
        return False, "e-post ej konfigurerad (FIXER_SMTP_HOST/FIXER_MAIL_TO saknas) — notis hoppad över"
    host = _env("FIXER_SMTP_HOST")
    port = int(_env("FIXER_SMTP_PORT", "587") or "587")
    user = _env("FIXER_SMTP_USER")
    pw = _env("FIXER_SMTP_PASS")
    mail_from = _env("FIXER_MAIL_FROM") or user
    mail_to = _env("FIXER_MAIL_TO")
    starttls = _env("FIXER_SMTP_STARTTLS", "true").lower() in ("1", "true", "yes")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = mail_from
    msg["To"] = mail_to
    msg.set_content(body)
    ctx = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=30, context=ctx) as s:
                if user:
                    s.login(user, pw)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=30) as s:
                s.ehlo()
                if starttls:
                    s.starttls(context=ctx)
                    s.ehlo()
                if user:
                    s.login(user, pw)
                s.send_message(msg)
        return True, f"e-post skickad till {mail_to}"
    except Exception as e:  # noqa: BLE001 — notiser får aldrig fälla jobbet
        return False, f"e-post misslyckades: {e}"
