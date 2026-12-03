"""Purview-etiketter i bygg-vägen (PLAN_Purview_etiketter.md, fas 1).

Etiketten läses i webbläsaren och följer med /generate hit. app-sandbox ska:
  - skicka den vidare till policy i klassningsanropet (golvet räknas där, när det slås på),
  - logga den (`etikett-observerad`) och be policy skriva den i project.md,
  - aldrig låta en trasig lista eller ett policy-fel stoppa bygget.

Offline: policy och gatewayen ersätts — inget nätverk anropas.
"""
import asyncio
import json

from app import generate as gen_mod
from app import obslog, policy_client
from app.generate import generate_sse, rensa_etiketter

ETIKETT = {"fil": "budget.xlsx", "id": "11111111-1111-1111-1111-111111111111",
           "namn": "Intern", "siteId": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"}


class _DeadClient:
    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, *a, **kw):
        raise OSError("nätverk avstängt i test")

    def stream(self, *a, **kw):
        raise OSError("nätverk avstängt i test")


def _kor(gen) -> list[dict]:
    """Kör generatorn till slut och låt bakgrundsuppgifter (create_task) hinna köra."""
    async def _run() -> list[dict]:
        out: list[dict] = []
        async for chunk in gen:
            for line in chunk.splitlines():
                if line.startswith("data: "):
                    out.append(json.loads(line[len("data: "):]))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return out
    return asyncio.run(_run())


def _fanga(monkeypatch, klass: str = "öppen", modell: str = "formai-frontier") -> dict:
    fangat: dict = {"registrerat": [], "logg": []}

    async def fake_effective(description, requested, requested_class=None, etiketter=None, project_id=None):
        fangat["klassning"] = etiketter
        fangat["project_id"] = project_id
        return modell, klass

    async def fake_registrera(project_id, etiketter):
        fangat["registrerat"].append((project_id, etiketter))

    orig_log = obslog.log_event

    def fake_log(*a, **kw):
        fangat["logg"].append(kw)
        return orig_log(*a, **kw)

    monkeypatch.setattr(gen_mod, "_effective_model", fake_effective)
    monkeypatch.setattr(policy_client, "registrera_etiketter", fake_registrera)
    monkeypatch.setattr(gen_mod.obslog, "log_event", fake_log)
    monkeypatch.setattr(gen_mod.httpx, "AsyncClient", _DeadClient)
    return fangat


def test_etiketten_foljer_med_till_klassningen(monkeypatch):
    f = _fanga(monkeypatch)
    _kor(generate_sse("en publik sida", "formai-frontier", app_id="etikett-app-1",
                      open_lane=True, etiketter=[ETIKETT]))
    assert f["klassning"] == [ETIKETT]


def test_etiketten_registreras_och_loggas(monkeypatch):
    f = _fanga(monkeypatch)
    _kor(generate_sse("en publik sida", "formai-frontier", app_id="etikett-app-2",
                      open_lane=True, etiketter=[ETIKETT]))
    assert f["registrerat"] == [("etikett-app-2", [ETIKETT])]
    steg = [kw.get("stage") for kw in f["logg"]]
    assert "etikett-observerad" in steg
    rad = next(kw for kw in f["logg"] if kw.get("stage") == "etikett-observerad")
    assert "Intern (budget.xlsx)" in rad["message"]


def test_fas_1_oppen_lane_forblir_oppen(monkeypatch):
    """Policy säger öppen (etiketterna är avstängda) → bygget går till frontier som vanligt."""
    _fanga(monkeypatch, klass="öppen", modell="formai-frontier")
    events = _kor(generate_sse("en publik sida", "formai-frontier", app_id="etikett-app-3",
                               open_lane=True, etiketter=[ETIKETT]))
    start = [e for e in events if e["type"] == "start"]
    assert start and start[0]["model"] == "formai-frontier"


def test_utan_etiketter_ingen_registrering(monkeypatch):
    f = _fanga(monkeypatch)
    _kor(generate_sse("en publik sida", "formai-frontier", app_id="etikett-app-4", open_lane=True))
    assert f["klassning"] == []
    assert f["registrerat"] == []
    assert "etikett-observerad" not in [kw.get("stage") for kw in f["logg"]]


def test_iteration_skickar_etiketterna_till_policy(monkeypatch):
    fangat: dict = {}

    async def fake_iteration(app_klass, text, requested_model, etiketter=None, project_id=None):
        fangat["etiketter"] = etiketter
        fangat["project_id"] = project_id
        return "formai-frontier", "öppen"

    _fanga(monkeypatch)
    monkeypatch.setattr(policy_client, "iterationsmodell", fake_iteration)
    monkeypatch.setattr(gen_mod, "_dataklass", lambda pid: "öppen")
    msgs = [{"role": "user", "content": "bygg en sida"},
            {"role": "assistant", "content": "klar"},
            {"role": "user", "content": "lägg in siffrorna från filen"}]
    _kor(generate_sse("", "formai-frontier", messages=msgs, app_id="etikett-app-5",
                      open_lane=True, etiketter=[ETIKETT]))
    assert fangat["etiketter"] == [ETIKETT]
    # K-2 (2026-11-21): appens id följer med, så att policy kan höja appens klass.
    assert fangat["project_id"] == "etikett-app-5"


def test_forsta_bygget_skickar_appens_id_till_klassningen(monkeypatch):
    """K-2: utan id kan policy inte höja klassen, och nästa ändring gick då till molnet."""
    f = _fanga(monkeypatch)
    _kor(generate_sse("en publik sida", "formai-frontier", app_id="etikett-app-6", open_lane=True))
    assert f["project_id"] == "etikett-app-6"


def test_rensa_etiketter_tal_skrap():
    assert rensa_etiketter(None) == []
    assert rensa_etiketter("inte en lista") == []
    assert rensa_etiketter([None, "x", {"namn": "utan id"}]) == []
    ut = rensa_etiketter([{**ETIKETT, "okant_falt": "bort", "namn": "x" * 500}])
    assert set(ut[0]) == {"fil", "id", "namn", "siteId"}
    assert len(ut[0]["namn"]) == 200
    assert len(rensa_etiketter([ETIKETT] * 50)) == 20
