"""Inställningar för **Lyssna** — FormA(I):s mötesbot. Allt utom själva
möteslänken sätts i compose.

Två tak är medvetet konservativa och ska INTE höjas utan en mätning först:
`LYSSNA_MAX_SAMTIDIGA` (en Chromium i ett Teams-möte kostar 1–2 av serverns 6 kärnor)
och `LYSSNA_SEGMENT_SEK` (kortare segment = fler whisper-anrop på samma CPU).
"""
from __future__ import annotations

import os
from . import adresser


class Installningar:
    def __init__(self) -> None:
        self.data_dir = os.environ.get("LYSSNA_DATA", "/data")
        self.whisper_url = os.environ.get("WHISPER_URL", "http://whisper:9000").rstrip("/")
        self.whisper_modell = os.environ.get("WHISPER_MODEL", "PierreMesure/kb-whisper-large-ct2")
        self.sink = os.environ.get("LYSSNA_SINK", "mote")
        self.segment_sek = int(os.environ.get("LYSSNA_SEGMENT_SEK", "30"))
        self.lobby_timeout_sek = int(os.environ.get("LYSSNA_LOBBY_TIMEOUT", "300"))
        self.max_mote_min = int(os.environ.get("LYSSNA_MAX_MOTE_MIN", "180"))
        self.max_samtidiga = int(os.environ.get("LYSSNA_MAX_SAMTIDIGA", "1"))
        # Tystnadsvakt: sa manga minuter utan ny text innan boten gar hem sjalv.
        # Fangar fallet dar arrangoren bara LAMNAR — da fortsatter motet och
        # Teams gransnitt sager ingenting. 10 min ar tilltaget sa att en tyst
        # stund i ett riktigt mote inte kastar ut boten.
        self.tystnad_min = int(os.environ.get("LYSSNA_TYSTNAD_MIN", "10"))
        # Ensam-vakten: sa manga minuter som ENDA deltagaren innan boten gar hem.
        # Tystnadsvakten (10 min) ar trubbig — nagon kan sitta tyst i ett mote. Att
        # vara ensam kvar ar entydigt, och da ska boten inte sitta kvar en kvart och
        # spela in ett tomt rum. Beställaren fick kasta ut den for hand 2026-09-18.
        self.ensam_min = int(os.environ.get("LYSSNA_ENSAM_MIN", "2"))
        # Motesanteckningarna skrivs av policys LOKALA modell. Den ar langsam
        # pa CPU/GPU och ett langt mote ar mycket text — darfor en generos
        # timeout. Misslyckas den gar mejlet anda, med bara .txt-bilagan.
        self.policy_url = os.environ.get("POLICY_URL", "http://policy:8000").rstrip("/")
        self.anteckningar_timeout = int(os.environ.get("LYSSNA_ANTECKNING_TIMEOUT", "600"))
        # Inga parenteser och inget tankstreck: Teams slapper bara igenom bokstaver,
        # siffror, mellanslag och  - ' . _ @  i ett visningsnamn.
        self.namn_prefix = os.environ.get("LYSSNA_NAMN_PREFIX", "Lyssna - FormAI transkribering")
        # Headless är AV med flit: Teams webbklient beter sig annorlunda (och sämre)
        # utan riktig display. Vi kör headful i Xvfb i stället.
        self.headless = os.environ.get("LYSSNA_HEADLESS", "0") == "1"
        # Meddelandet boten skriver i möteschatten när den kommer in. Att boten
        # syns i deltagarlistan är inte nog — den ska säga vad den gör.
        self.chattmeddelande = os.environ.get(
            "LYSSNA_CHATTMEDDELANDE",
            adresser.fyll("Lyssna ([[ORG_GENITIV]] egen transkribering) har anslutit och "
            "skriver ned mötet. Ljudet och texten stannar på organisationens egen server "
            "— inget skickas till någon extern AI-leverantör, och ljudet raderas "
            "så fort det blivit text. Säg till om du vill att den lämnar mötet."),
        )

    @property
    def sessioner_dir(self) -> str:
        return os.path.join(self.data_dir, "sessioner")

    @property
    def spool_dir(self) -> str:
        return os.path.join(self.data_dir, "spool")


settings = Installningar()
