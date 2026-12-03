"""Tester för hållbarhetsmätning (sustainability.py + endpoints + integration)."""
import asyncio

from fastapi.testclient import TestClient

from app import sustainability
from app.main import app

client = TestClient(app)


def test_estimate_wh_tokens_and_images():
    # formai-coder default-faktor 0.4 Wh/1k tokens
    assert sustainability.estimate_wh("formai-coder", tokens=1000) == 0.4
    # bild-faktor 2.5 Wh/bild
    assert sustainability.estimate_wh("formai-image", images=2) == 5.0


def test_record_and_summary():
    sustainability.record("s-app", "formai-coder", tokens=2000)
    sustainability.record("s-app", "formai-image", images=1)
    summ = client.get("/sustainability/summary", params={"project_id": "s-app"}).json()
    assert summ["calls"] == 2
    assert summ["tokens"] == 2000
    assert summ["images"] == 1
    assert summ["energy_wh"] > 0


def test_record_endpoint():
    r = client.post("/sustainability/record", json={
        "project_id": "s-ep", "model": "formai-coder", "tokens": 500}).json()
    assert r["ok"] is True and r["event"]["energy_wh"] == 0.2


def test_top_and_totals():
    sustainability.record("s-big", "formai-coder", tokens=100000)
    data = client.get("/sustainability/top").json()
    assert data["totals"]["energy_wh"] > 0
    assert any(row["project_id"] == "s-big" for row in data["top"])


def test_image_endpoint_records_usage(monkeypatch):
    import app.main as m

    async def fake_gen(prompt, size="1024x1024", n=1, user_email=None):
        return {"data": [{"b64_json": ""} for _ in range(n)]}

    monkeypatch.setattr(m.gateway, "generate_image", fake_gen)
    client.post("/images", json={"prompt": "en bild", "n": 1, "project_id": "s-img"})
    summ = sustainability.summary("s-img")
    assert summ["images"] == 1 and summ["energy_wh"] > 0


def test_image_call_sends_pseudonym_not_email(monkeypatch):
    """Kostnadsuppföljning: `user` ska bära en pseudonym — e-posten får ALDRIG gå vidare
    till bildleverantören (den är personuppgift och `user` vidarebefordras)."""
    import app.gateway as g

    seen: dict = {}

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"data": [{"b64_json": ""}]}

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None, headers=None):
            seen.update(json or {})
            return _Resp()

    monkeypatch.setattr(g.httpx, "AsyncClient", lambda *a, **kw: _Client())
    asyncio.run(g.generate_image("en bild", user_email="Anna.Andersson@exempelby.se"))
    assert seen["user"].startswith("formai-")
    assert "@" not in seen["user"]
