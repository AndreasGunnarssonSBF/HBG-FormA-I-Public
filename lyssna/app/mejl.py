"""Skickar det färdiga transkriptet till den som skickade in boten.

**Mottagaren väljs av servern, inte av klienten.** Adressen kommer från
SSO-identiteten i policy och skickas med när mötet startas — samma princip som
botens namn (regel 1). Ett fritextfält hade gjort tjänsten till en öppen
vidarebefordrare av mötesinnehåll.

⚠️ **Vägen är en pilotlösning, och det är ett medvetet beslut (2026-09-08).**
Reläet som finns konfigurerat i drift är ett privat Gmail-konto. Ett transkript
som går den vägen passerar Google innan det når mottagaren — det stannar alltså
INTE på organisationens server, till skillnad från allt annat i kedjan. Boten säger i
möteschatten att inget skickas till en extern leverantör; det påståendet gäller
ljudet och transkriberingen, inte det här mejlet. Därför står varningen både i
gränssnittet och i varje mejl som skickas.

Byt till organisationens eget relä genom att sätta `LYSSNA_SMTP_*` (de går före
`FIXER_SMTP_*`). Då kan varningen tas bort — men först då.
"""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage
from . import adresser

PILOTVARNING = (
    "OBS: Det här mejlet skickades via ett externt e-postrelä (pilotlösning). "
    "Ljudet och transkriberingen skedde på organisationens egen server, men själva "
    "mejlet har passerat en extern leverantör. Transkribera därför inte möten "
    "med känsliga personuppgifter så länge piloten pågår."
)


def _env(namn: str, standard: str = "") -> str:
    """LYSSNA_* går före FIXER_*. Felfixarens relä är en dev-adress och delas
    bara tills organisationens eget finns på plats."""
    return (os.environ.get("LYSSNA_" + namn)
            or os.environ.get("FIXER_" + namn)
            or standard).strip()


def konfigurerad() -> bool:
    return bool(_env("SMTP_HOST") and (_env("MAIL_FROM") or _env("SMTP_USER")))


def externt_rela() -> bool:
    """True när avsändaren ligger utanför organisationens domän. Styr om pilotvarningen
    ska med — den ska försvinna av sig själv den dagen organisationens relä sätts in,
    inte behöva städas bort för hand."""
    avsandare = (_env("MAIL_FROM") or _env("SMTP_USER")).lower()
    return not adresser.ar_org_mejl(avsandare)


# Över den här längden blir brödtexten en vägg av text i en mobil. Då står bara
# början i mejlet — hela texten ligger ändå alltid i bilagan.
INLINE_MAX = 4000


def filnamn(skapad: str) -> str:
    datum = (skapad or "").split(" ")[0] or "utan-datum"
    return f"motestranskript_{datum}.txt"


def _brodtext(transkript: str, visningsnamn: str, skapad: str) -> str:
    delar = [
        f"Transkript från mötet som {visningsnamn} spelade in.",
        f"Mötet startades {skapad}.",
        "",
        "Två bilagor följer med:",
        f"  · {filnamn(skapad)} — allt som sades, ordagrant",
        "  · mötesanteckningar som Word-fil — sammanfattning, beslut och åtgärder",
        "    (skrivna av organisationens egen modell, INTE korrekturlästa)",
        "",
        "Texten är skriven av KB-Whisper på organisationens egen server. Den är inte",
        "korrekturläst — läs igenom den innan du använder den till något.",
    ]
    if externt_rela():
        delar += ["", PILOTVARNING]
    delar += ["", "-" * 60, ""]
    text = transkript or ""
    if len(text) > INLINE_MAX:
        delar += [text[:INLINE_MAX].rstrip(), "",
                  f"[…texten fortsätter — hela mötet ({len(text)} tecken) ligger i bilagan.]"]
    else:
        delar += [text or "(tomt transkript)"]
    return "\n".join(delar)


def skicka_transkript(mottagare: str, transkript: str, visningsnamn: str,
                      skapad: str, anteckningar: tuple[str, bytes] | None = None
                      ) -> tuple[bool, str]:
    """Returnerar (skickat, forklaring). Kastar aldrig — ett mötestranskript som
    finns kvar på sidan får inte gå förlorat för att mejlet strulade."""
    if not mottagare:
        return False, "ingen mottagare angavs"
    if not konfigurerad():
        return False, "e-post är inte konfigurerad (SMTP_HOST/MAIL_FROM saknas)"
    if not (transkript or "").strip():
        return False, "transkriptet var tomt — inget mejl skickat"

    host = _env("SMTP_HOST")
    port = int(_env("SMTP_PORT", "587") or "587")
    user = _env("SMTP_USER")
    losen = _env("SMTP_PASS")
    avsandare = _env("MAIL_FROM") or user
    starttls = _env("SMTP_STARTTLS", "true").lower() != "false"

    msg = EmailMessage()
    msg["Subject"] = "Mötestranskript från Lyssna"
    msg["From"] = avsandare
    msg["To"] = mottagare
    msg.set_content(_brodtext(transkript, visningsnamn, skapad))
    # Bilagan ÄR leveransen: den går att spara, söka i och skicka vidare.
    # Brödtexten är bara en förhandsvisning. Beställaren saknade bilagan vid
    # första provet 2026-09-08.
    # Skicka STRÄNGEN, inte bytes: bytes + maintype="text" sätter ingen
    # teckenuppsättning och åäö kommer fram förvanskade. Låst av testet.
    msg.add_attachment(transkript or "", subtype="plain",
                       filename=filnamn(skapad))
    # Word-filen ar frivillig: gar sammanfattningen inte att gora ska mejlet
    # anda ga ivag med den ordagranna texten. Halva leveransen slar noll.
    if anteckningar:
        namn, data = anteckningar
        msg.add_attachment(
            data, maintype="application",
            subtype="vnd.openxmlformats-officedocument.wordprocessingml.document",
            filename=namn)

    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(),
                                  timeout=30) as s:
                if user:
                    s.login(user, losen)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=30) as s:
                if starttls:
                    s.starttls(context=ssl.create_default_context())
                if user:
                    s.login(user, losen)
                s.send_message(msg)
    except Exception as e:  # noqa: BLE001 — orsaken ska visas för en människa
        return False, f"{type(e).__name__}: {e}"
    return True, f"skickat till {mottagare}"
