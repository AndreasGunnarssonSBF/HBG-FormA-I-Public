from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------------------
# VIKTIGT: Detta är ett MINIMALT backstop-filter, INTE ett fullgott skydd.
#
# Det riktiga skyddet ska komma från:
#   1) moln-bildleverantörens inbyggda innehållssäkerhet (ett skäl till att
#      piloten kör bild via moln), och
#   2) en dedikerad moderationsmodell/-tjänst som du kopplar in vid MODERATION
#      nedan (returnera (False, skäl) vid träff).
#
# Lägg ALDRIG ett kommunalt bildverktyg i drift enbart på den här koden.
# Innehåll som sexualiserar minderåriga, eller annat olagligt/skadligt, ska
# alltid blockeras — och måste backas av riktig moderation, inte en ordlista.
# ---------------------------------------------------------------------------


@dataclass
class SafetyResult:
    allowed: bool
    reason: str = ""


async def check_image_prompt(prompt: str) -> SafetyResult:
    text = (prompt or "").strip()
    if not text:
        return SafetyResult(False, "Tom prompt.")

    # 1) MODERATION (primärt skydd) — koppla in moderationsmodell / leverantörens
    #    säkerhets-API här. Vid träff: return SafetyResult(False, "<skäl>").
    #    Exempel:
    #        flagged, reason = await moderate(text)
    #        if flagged:
    #            return SafetyResult(False, reason)

    # 2) Lokal backstop-heuristik (defense-in-depth, inte tillräckligt i sig).
    #    Fyll listan med era egna policy-termer; håll den konservativ.
    blocklist: set[str] = set()  # t.ex. {"...", "..."}
    low = text.lower()
    for term in blocklist:
        if term and term in low:
            return SafetyResult(False, "Prompten blockerades av innehållssäkerheten.")

    return SafetyResult(True)
