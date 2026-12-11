"""Supportassistenten (support.formai.example, 2026-11-20): bara admins, Claude med maskning
(beslut 2026-11-20), svar bara ur underlaget i repot."""
import json
import os

import pytest
from fastapi.testclient import TestClient

from app import supportassistent as sa
from app.main import app
from app.routers import support as support_router

UNDERLAG = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "Överlämning"))
ADMIN, VANLIG = "admin.support@exempelby.se", "vanlig@exempelby.se"
client = TestClient(app)


@pytest.fixture(autouse=True)
def miljo(monkeypatch):
    if not os.path.isfile(os.path.join(UNDERLAG, "SUPPORT_UNDERLAG.md")):  # pragma: no cover
        pytest.skip("Överlämning/ saknas bredvid policy")
    monkeypatch.setattr(sa, "SUPPORT_DIR", UNDERLAG)
    sa._cache.update(nyckel=None, index=[])
    monkeypatch.setattr(support_router, "is_admin", lambda e: e == ADMIN)


def h(mail):
    return {"X-Auth-Request-Email": mail}


def test_index_tacker_underlag_resan_ordlistan_och_funktionerna():
    rubriker = [a.rubrik for a in sa.index()]
    assert any(r.startswith("Underlaget:") for r in rubriker)
    assert any(r.startswith("Resan steg 1") for r in rubriker)
    assert any(r.startswith("Ordlistan:") for r in rubriker)
    assert any(r.startswith("Funktion:") for r in rubriker)
    assert all(len(a.text) <= sa.MAX_AVSNITT * 2 for a in sa.index())


@pytest.mark.parametrize("fraga,vantat", [
    ("Användaren kommer inte in, inloggningen loopar", "#resan/inloggning"),
    ("Bygget misslyckades med PermissionError _build", "#resan/bygge"),
    ("Vad betyder utkast?", "#ordlista"),
])
def test_sokningen_hittar_ratt_stalle(fraga, vantat):
    assert vantat in [a.lank for a in sa.sok(fraga)]


def test_strommen_anvander_claude_och_skickar_kallor_forst():
    anrop = []

    def falsk(msgs, model):
        anrop.append((msgs, model))
        yield "Kontrollera "
        yield "spärren. [1]"
    ev = list(sa.stream("kommer inte in efter utbildningen", [{"roll": "anvandare", "text": "hej"}],
                        _chat_stream=falsk))
    assert ev[0]["type"] == "kallor" and ev[0]["kallor"]
    assert [e["text"] for e in ev if e["type"] == "delta"] == ["Kontrollera ", "spärren. [1]"]
    assert ev[-1]["type"] == "klar"
    msgs, modell = anrop[0]
    assert modell == "formai-frontier"           # Claude; maskningen sker i _chat_stream (gateway.maska_for_strom)
    assert "UNDERLAG:" in msgs[0]["content"] and msgs[-1]["content"].startswith("kommer inte in")
    assert list(sa.stream("   ", _chat_stream=falsk))[0]["type"] == "fel"


def test_bara_admins_kommer_in():
    assert client.get("/support-api/gate", headers=h(ADMIN)).status_code == 204
    r = client.get("/support-api/gate", headers=h(VANLIG))
    assert r.status_code == 403 and "admin-rollen" in r.text
    assert client.get("/support-api/gate").status_code == 403
    assert client.get("/support-api/status", headers=h(VANLIG)).status_code == 403
    assert client.post("/support-api/fraga", headers=h(VANLIG), json={"fraga": "x"}).status_code == 403
    s = client.get("/support-api/status", headers=h(ADMIN)).json()
    assert s["ok"] and s["avsnitt"] > 50 and "Claude" in s["modell"]


def test_fraga_strommar_sse(monkeypatch):
    def falsk_stream(fraga, historik=None):
        yield {"type": "kallor", "kallor": []}
        yield {"type": "delta", "text": "svar"}
        yield {"type": "klar"}
    monkeypatch.setattr(support_router.supportassistent, "stream", falsk_stream)
    r = client.post("/support-api/fraga", headers=h(ADMIN), json={"fraga": "test"})
    rader = [json.loads(x[5:]) for x in r.text.split("\n\n") if x.startswith("data:")]
    assert r.headers["content-type"].startswith("text/event-stream")
    assert [x["type"] for x in rader] == ["kallor", "delta", "klar"]


# --- /support-api/klassning: portalens interaktiva säkerhetsmodell (2026-11-21) ----------

def test_klassning_bara_for_admins():
    assert client.post("/support-api/klassning", headers=h(VANLIG), json={"text": "x"}).status_code == 403
    assert client.post("/support-api/klassning", json={"text": "x"}).status_code == 403


@pytest.mark.parametrize("text,oppet,lage", [
    ("Ett register över medarbetares namn och personnummer", False, "bygg"),
    ("Ett register över medarbetares namn och personnummer", True, "bygg"),
    ("En publik sida som visar öppettider för organisationens bibliotek", True, "bygg"),
    ("Journalanteckningar om brukares hälsa inom hemtjänsten", False, "chatt"),
    ("En bild av en solig park", False, "bild"),
])
def test_klassning_ar_samma_som_forhandsvisningen(text, oppet, lage):
    """Portalen får aldrig visa en egen gissning — svaret ska vara den riktiga förhandsvisningen."""
    import asyncio
    from app.routers.classification import ForhandsReq, classification_forhandsvisning
    riktig = asyncio.run(classification_forhandsvisning(ForhandsReq(text=text, oppet_lage=oppet, lage=lage)))
    svar = client.post("/support-api/klassning", headers=h(ADMIN),
                       json={"text": text, "oppet_lage": oppet, "lage": lage}).json()
    for k, v in riktig.items():
        assert svar[k] == v, k
    assert svar["lage"] == lage and svar["kapad"] is False


def test_klassning_kapar_lang_text_och_okant_lage():
    svar = client.post("/support-api/klassning", headers=h(ADMIN),
                       json={"text": "planering " * 1000, "lage": "något-annat"}).json()
    assert svar["kapad"] is True and svar["lage"] == "bygg"
    assert client.post("/support-api/klassning", headers=h(ADMIN), json={"text": "  "}).json()["klass"] is None


# --- Laga direkt från chatten (2026-11-30) -----------------------------------

class _Svar:
    def __init__(self, kod, data):
        self.status_code, self._data = kod, data

    def json(self):
        return self._data


def test_laga_bara_for_admins_och_kraver_en_beskrivning(monkeypatch):
    anrop = []
    monkeypatch.setattr(support_router.httpx, "post", lambda *a, **k: anrop.append(k) or _Svar(200, {"id": "a" * 12}))
    assert client.post("/support-api/laga", headers=h(VANLIG), json={"beskrivning": "Knappen gör inget alls"}).status_code == 403
    assert client.post("/support-api/laga", headers=h(ADMIN), json={"beskrivning": "kort"}).status_code == 422
    assert client.post("/support-api/laga", headers=h(ADMIN),
                       json={"beskrivning": "Knappen gör inget alls", "for_email": "inte-en-adress"}).status_code == 422
    assert anrop == []


def test_laga_lamnar_arendet_till_felfixaren_pa_teknikerns_namn(monkeypatch):
    anrop = []

    def post(url, **k):
        anrop.append((url, k))
        return _Svar(200, {"id": "0123456789ab", "status": "pågår", "stage": "mottaget"})
    monkeypatch.setattr(support_router.httpx, "post", post)
    svar = client.post("/support-api/laga", headers=h(ADMIN),
                       json={"beskrivning": "Spara-knappen i app-123 gör inget", "typ": "konstig",
                             "for_email": "Anna.A@exempelby.se"})
    assert svar.status_code == 200 and svar.json()["id"] == "0123456789ab"
    url, k = anrop[0]
    assert url.endswith("/report")
    assert k["headers"] == {"X-Auth-Request-Email": ADMIN}
    assert k["data"]["typ"] == "fel" and k["data"]["for_email"] == "anna.a@exempelby.se"
    assert k["data"]["description"].startswith("[Från supportassistenten")


def test_laga_felfixaren_nere_ger_502(monkeypatch):
    def post(*a, **k):
        raise support_router.httpx.ConnectError("nere")
    monkeypatch.setattr(support_router.httpx, "post", post)
    assert client.post("/support-api/laga", headers=h(ADMIN),
                       json={"beskrivning": "Spara-knappen gör inget"}).status_code == 502


def test_laga_status_visar_bara_utvalda_falt(monkeypatch):
    rad = {"id": "0123456789ab", "status": "klart", "stage": "klart", "result": "fixat", "verdict": "BUGG_FIXAD",
           "summary": "Lagat", "pr_url": "https://example.invalid/pr/1", "user_email": "x@exempelby.se",
           "description": "hemligt", "log": "[t1] ett\n[t2] två\n", "stages": ["mottaget", "klart"]}
    anrop = []

    def get(url, **k):
        anrop.append((url, k))
        return _Svar(200, rad)
    monkeypatch.setattr(support_router.httpx, "get", get)
    assert client.get("/support-api/laga/0123456789ab", headers=h(VANLIG)).status_code == 403
    assert client.get("/support-api/laga/..%2Fhealth", headers=h(ADMIN)).status_code == 404
    svar = client.get("/support-api/laga/0123456789ab", headers=h(ADMIN)).json()
    assert svar["result"] == "fixat" and svar["logg"] == ["[t1] ett", "[t2] två"]
    assert "description" not in svar and "user_email" not in svar
    # Felfixaren visar bara ärendet för behöriga: teknikerns identitet måste följa med.
    assert anrop and anrop[-1][1]["headers"] == {"X-Auth-Request-Email": ADMIN}


def test_systemprompten_beskriver_lagningsforslaget():
    assert "```laga" in sa.SYSTEM and "typ: fel" in sa.SYSTEM
