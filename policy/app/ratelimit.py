"""Rate limit per API-nyckel — glidande fönster i minnet (S1, PLAN §8 "två tak").

Två tak, inte ett: detta är taket i **anrop per minut**, som slår till på sekunder och
stoppar en skenande loop *innan* månadsbudgeten i gatewayen hinner brännas. Budgettaket
(`max_budget` på den virtuella LiteLLM-nyckeln) är det andra taket och skyddar plånboken.

Systerfil: `app-sandbox/app/ratelimit.py` (samma mönster, egen image — inget delat paket).
Skillnaden mot systern är avsiktlig: här behöver vi **hur många anrop som återstår** för
att kunna svara med `X-RateLimit-Remaining` och `Retry-After`, så `check()` returnerar ett
resultatobjekt i stället för en bool.

Medvetet i minnet, ingen Redis: policy-tjänsten körs som EN uvicorn-process (se
`policy/Dockerfile` — inget `--workers`), så räkningen är global för tjänsten. Två saker
följer av det, och båda är dokumenterade avvägningar snarare än förbiseenden:

1. Räkningen nollas vid omstart/driftsättning. En konsument kan alltså få ett extra
   fönster precis efter en deploy. Acceptabelt — detta är en missbruks-backstop, inte en
   exakt kvot, och det riktiga kostnadstaket sitter i gatewayen.
2. Läggs `--workers > 1` till i framtiden blir taket per process (n gånger för generöst).
   Då ska denna modul bytas mot en delad räknare (Redis eller en SQLite-tabell) —
   se DOC_API_nyckellager_S1.md §7.

Trådsäkert via ett lås; minnet är O(anrop i fönstret) och städar sig självt.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass

#: Fönstrets längd i sekunder. "Per minut" i all utåtriktad dokumentation.
WINDOW = 60.0

_lock = threading.Lock()
_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)


@dataclass
class RateResult:
    """Utfall av en rate limit-kontroll.

    `remaining` = hur många anrop som återstår i fönstret EFTER detta anrop (0 när taket
    just nåddes). `retry_after` = sekunder till att det äldsta anropet faller ur
    fönstret, avrundat uppåt — det värde konsumenten ska vänta innan nästa försök.
    """
    allowed: bool
    remaining: int
    limit: int
    retry_after: int = 0


def check(bucket: str, identity: str | None, limit: int, now: float | None = None) -> RateResult:
    """Räkna ett anrop och avgör om det får släppas igenom.

    `bucket` skiljer olika slags trafik åt (t.ex. "api" mot en framtida "api-image" med
    hårdare tak). `identity` är nyckelns id — inte e-post, inte IP: taket följer nyckeln,
    eftersom det är nyckeln som har budgeten och beslutet bakom sig.

    `limit <= 0` stänger av begränsningen (används i tester och för interna anropare).
    Saknad identitet hamnar i en delad "anon"-hink — fail-safe: hellre begränsa lite för
    hårt än att en väg utan identitet blir obegränsad.
    """
    if limit <= 0:
        return RateResult(allowed=True, remaining=-1, limit=limit)

    key = (bucket, (identity or "anon").strip().lower() or "anon")
    t = time.monotonic() if now is None else now
    with _lock:
        dq = _hits[key]
        cutoff = t - WINDOW
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit:
            retry = int(WINDOW - (t - dq[0])) + 1
            if not dq:                              # tömdes av städningen ovan
                _hits.pop(key, None)
            return RateResult(allowed=False, remaining=0, limit=limit, retry_after=max(1, retry))
        dq.append(t)
        return RateResult(allowed=True, remaining=max(0, limit - len(dq)), limit=limit)


def reset() -> None:
    """Nolla all räkning (för tester)."""
    with _lock:
        _hits.clear()
