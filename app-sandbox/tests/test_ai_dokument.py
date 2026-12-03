"""./ai/dokument – text ur PDF/bild med OCR via policy, för byggda appar (2026-11-27).

Webbläsaren kan inte läsa inskannade sidor eller brödtext som lagts in som bilder
(Räddningstjänstens yttrande i Yttrandebehandling). Endpointen skickar filen vidare till
policy (lokal Tesseract) och kräver samma åtkomst som ./ai/chat."""
import pytest
from fastapi.testclient import TestClient

from app import main as m
from app.routers import runtime


class _Svar:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


@pytest.fixture()
def oppen_app(monkeypatch):
    anrop = []

    async def identitet(*a, **k):
        return "anna@exempelby.se"

    async def app_ok(pid, email=None):
        anrop.append(("åtkomst", pid, email))
        return {"project_id": pid}

    class Klient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, content=None, headers=None):
            anrop.append(("policy", url, len(content), headers.get("X-Filename")))
            return _Svar(200, {"text": "Brandvattenförsörjning ska anordnas.", "pages": 2, "ocr_pages": 2,
                               "skipped_pages": 0, "method": "pdf+ocr"})

    monkeypatch.setattr(runtime, "_identitet", identitet)
    monkeypatch.setattr(runtime, "_ai_app_or_404", app_ok)
    monkeypatch.setattr(runtime.httpx, "AsyncClient", Klient)
    return anrop


def test_dokument_skickas_till_policy_och_text_kommer_tillbaka(oppen_app):
    c = TestClient(m.app)
    r = c.post("/app/app-x/ai/dokument", files={"file": ("yttrande å.pdf", b"%PDF-1.4 ...", "application/pdf")})
    assert r.status_code == 200, r.text
    assert r.json()["ocr_pages"] == 2 and "Brandvatten" in r.json()["text"]
    assert ("åtkomst", "app-x", "anna@exempelby.se") in oppen_app
    policy = [a for a in oppen_app if a[0] == "policy"][0]
    assert policy[1].endswith("/intern/las-dokument") and policy[2] > 0
    assert policy[3].endswith(".pdf")        # ändelsen styr läsningen – får inte tvättas bort


def test_utkastet_nar_samma_vag(oppen_app):
    c = TestClient(m.app)
    r = c.post("/app/app-x/_utkast/ai/dokument", files={"file": ("a.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 200, r.text


def test_tom_fil_nekas(oppen_app):
    c = TestClient(m.app)
    r = c.post("/app/app-x/ai/dokument", files={"file": ("a.pdf", b"", "application/pdf")})
    assert r.status_code == 400
