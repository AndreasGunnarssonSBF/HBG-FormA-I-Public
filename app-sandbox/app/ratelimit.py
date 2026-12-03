"""Enkel per-användar-rate-limit i minnet (säkerhetsgranskning 2026-08-28, fynd #6).

Glidande fönster (default 60 s) per (bucket, identitet). Skydd mot kostnads-/resurs-DoS
från en inloggad användare som spammar byggda appars AI-anrop. Medvetet enkelt och lokalt
(ingen Redis): app-sandbox är en enda process, och detta är en missbruks-backstop — inte en
exakt kvot. Nyckeln är den Access-verifierade e-posten; saknas identitet används en delad
'anon'-hink (fail-safe: hellre begränsa lite för hårt än inte alls).

Trådsäkert via en lås; O(anrop i fönstret) minne, self-pruning.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

_WINDOW = 60.0
_lock = threading.Lock()
_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def check(bucket: str, identity: str | None, limit: int, now: float | None = None) -> bool:
    """True = tillåt, False = över gränsen. limit<=0 stänger av begränsningen."""
    if limit <= 0:
        return True
    key = (bucket, (identity or "anon").strip().lower() or "anon")
    t = time.monotonic() if now is None else now
    with _lock:
        dq = _hits[key]
        cutoff = t - _WINDOW
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(t)
        if not dq:                       # städa tomma hinkar (minnesläckage-skydd)
            _hits.pop(key, None)
    return True


def reset() -> None:
    """Nolla all räkning (för tester)."""
    with _lock:
        _hits.clear()
