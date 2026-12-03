"""2026-11-20: OpenAI-kontot hade slut på krediter. Larmet sa "modellen svarade oläsligt"
och pekade på profilen, så användaren trodde att hennes bevakning var trasig."""
from datetime import date

import httpx

from app import bevakning

IDAG = date(2026, 11, 20)


def _profil():
    return {"id": "p1", "namn": "Test", "format": "signal", "agare": ["a@exempelby.se"],
            "urval": {"modell": "formai-cloud", "prompt": "Bedöm {idag}", "sats": 2,
                      "max_tokens": 100, "reasoning_effort": ""}}


def _fel(status, kropp):
    req = httpx.Request("POST", "http://litellm:4000/v1/chat/completions")
    svar = httpx.Response(status, text=kropp, request=req)
    return httpx.HTTPStatusError(f"{status}", request=req, response=svar)


def _kor(fel):
    def anropa(*a):
        raise fel
    poster = [{"kalla": "A", "titel": f"T{i}", "lank": f"https://x/{i}"} for i in range(3)]
    return bevakning.poangsatt(_profil(), poster, IDAG, anropa)


def test_slut_pa_krediter_namns_i_larmet():
    res = _kor(_fel(429, '{"error":{"message":"You have no credits remaining."}}'))
    assert res["tomma"] == res["satser"] == 2
    assert "slut på krediter" in res["tjanstfel"]
    brev = bevakning.formatera_larm(_profil(), res, IDAG)
    assert "slut på krediter" in brev["text"] and "oläsligt" not in brev["text"]
    assert "inte i din bevakning" in brev["text"]
    assert "AI-tjänsten svarade inte" in brev["html"]


def test_andra_fel_far_egen_text():
    assert "överbelastad" in _kor(_fel(429, "rate limit"))["tjanstfel"]
    assert "nekade åtkomst" in _kor(_fel(401, "bad key"))["tjanstfel"]
    assert "serverfel 503" in _kor(_fel(503, "x"))["tjanstfel"]
    assert "gick inte att nå" in _kor(httpx.ConnectError("x"))["tjanstfel"]


def test_olasligt_svar_ger_gamla_texten():
    def anropa(*a):
        return "inte json", "stop"
    poster = [{"kalla": "A", "titel": "T", "lank": "https://x/1"}]
    res = bevakning.poangsatt(_profil(), poster, IDAG, anropa)
    assert res["tjanstfel"] == ""
    assert "oläsligt" in bevakning.formatera_larm(_profil(), res, IDAG)["text"]
