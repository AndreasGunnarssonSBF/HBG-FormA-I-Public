"""Bildvägen ska maska PII före moln, precis som chatt-vägen (app-sandbox/app/pii.py).

Bakgrund: policy/app/gateway.py byggde sin payload utan 'guardrails', så bildprompter gick
omaskerade till molnleverantören trots att chatt-anropen maskades.
"""
import httpx
import pytest

from app import gateway


def test_lokal_modell_maskas_inte() -> None:
    assert gateway.guardrails_for("formai-coder") == []


@pytest.mark.parametrize("model", ["formai-image", "formai-cloud", "ny-bildmodell-2027", None])
def test_allt_annat_maskas(model: str | None) -> None:
    assert gateway.guardrails_for(model) == ["forma-pii-mask"]


def test_bildanrop_bifogar_guardrail(monkeypatch: pytest.MonkeyPatch) -> None:
    skickad: dict = {}

    class _Svar:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"data": [{"url": "https://exempel/bild.png"}]}

    class _Klient:
        async def __aenter__(self) -> "_Klient":
            return self

        async def __aexit__(self, *_exc: object) -> None:
            return None

        async def post(self, url: str, json: dict, headers: dict) -> _Svar:
            skickad.update(json)
            return _Svar()

    monkeypatch.setattr(httpx, "AsyncClient", lambda **_kw: _Klient())
    monkeypatch.setattr(gateway.settings, "image_model", "formai-image")

    import asyncio
    asyncio.run(gateway.generate_image("en bild på ett hus", user_email="a@exempelby.se"))

    assert skickad["guardrails"] == ["forma-pii-mask"]
    assert skickad["model"] == "formai-image"
    # e-postadressen får aldrig gå vidare i klartext
    assert "a@exempelby.se" not in str(skickad)
