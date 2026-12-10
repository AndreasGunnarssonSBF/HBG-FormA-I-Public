"""Byt namn på en app (2026-12-07).

En användare bad AI:n i Bygg flera gånger att byta namn på sin app. Koden fick det nya
namnet, men kortet i Mina appar visade det gamla: namnet ligger i registret och sattes
bara när appen registrerades eller byggdes. Admin fick byta det åt henne.

Nu: PUT /apps/{id}/title, för ägaren eller en admin. Den ändrar BARA namnet. Ett nytt
bygge skriver inte tillbaka det gamla namnet från en Bygg-flik som öppnades före bytet.
"""
from fastapi.testclient import TestClient

from app import main as m
from app import policy_client
from app._common import reg
from app.routers import manage

ADMIN = {"X-Admin-Key": "test-admin"}                    # nyckeln nginx lägger på
ANNA = {"X-Auth-Request-Email": "anna@exempelby.se"}     # ägare
BJORN = {"X-Auth-Request-Email": "bjorn@exempelby.se"}   # annan inloggad användare
CHEF = {"X-Auth-Request-Email": "chef@exempelby.se"}     # admin

client = TestClient(m.app)


async def _fake_provision(project_id):
    return {"project_id": project_id, "project_key": f"pk_{project_id}"}


def _deploy(pid, monkeypatch, title=None):
    monkeypatch.setattr(m.hd, "provision", _fake_provision)
    r = client.post(f"/apps/{pid}", json={"title": title or pid}, headers={**ADMIN, **ANNA})
    assert r.status_code == 200, r.text


def _admins(monkeypatch, *emails):
    admins = {e.lower() for e in emails}

    async def fake_is_admin(email):
        return (email or "").strip().lower() in admins
    monkeypatch.setattr(policy_client, "is_admin", fake_is_admin)


def _byt(pid, titel, headers):
    return client.put(f"/apps/{pid}/title", json={"title": titel}, headers=headers)


def _mina(headers):
    return {a["project_id"]: a for a in client.get("/apps?mine=1", headers=headers).json()["apps"]}


def test_agaren_byter_namn_och_det_syns_i_mina_appar(monkeypatch):
    _deploy("namn-a", monkeypatch, "Gammalt namn")
    _admins(monkeypatch)
    r = _byt("namn-a", "  Nytt   namn\n", {**ADMIN, **ANNA})
    assert r.status_code == 200, r.text
    assert r.json()["app"]["title"] == "Nytt namn"          # blanksteg städade
    assert _mina({**ADMIN, **ANNA})["namn-a"]["title"] == "Nytt namn"


def test_annan_anvandare_far_403(monkeypatch):
    _deploy("namn-b", monkeypatch, "Annas app")
    _admins(monkeypatch)                                    # ingen är admin
    r = _byt("namn-b", "Björns namn", {**ADMIN, **BJORN})   # nyckeln räcker inte
    assert r.status_code == 403
    assert reg.get("namn-b")["title"] == "Annas app"


def test_admin_far_byta_namn(monkeypatch):
    _deploy("namn-c", monkeypatch, "Annas app")
    _admins(monkeypatch, "chef@exempelby.se")
    r = _byt("namn-c", "Supportens namn", {**ADMIN, **CHEF})
    assert r.status_code == 200, r.text
    assert reg.get("namn-c")["title"] == "Supportens namn"


def test_tomt_och_for_langt_namn_nekas(monkeypatch):
    _deploy("namn-d", monkeypatch, "Behålls")
    _admins(monkeypatch)
    assert _byt("namn-d", "   ", {**ADMIN, **ANNA}).status_code == 422
    assert _byt("namn-d", "x" * (manage.TITEL_MAX + 1), {**ADMIN, **ANNA}).status_code == 422
    assert _byt("namn-d", "x" * manage.TITEL_MAX, {**ADMIN, **ANNA}).status_code == 200


def test_okand_app_ger_404(monkeypatch):
    _admins(monkeypatch)
    assert _byt("finns-inte-alls", "Namn", {**ADMIN, **ANNA}).status_code == 404


def test_namnbytet_ror_inget_annat(monkeypatch):
    """Inte datalagret, ägaren, statusen eller last_seen – bara namnet."""
    _deploy("namn-e", monkeypatch, "Före")
    _admins(monkeypatch)
    reg.set_status("namn-e", "archived")
    fore = reg.get("namn-e")

    async def ingen_provisionering(project_id):
        raise AssertionError("namnbytet får inte provisionera datalagret")
    monkeypatch.setattr(m.hd, "provision", ingen_provisionering)

    assert _byt("namn-e", "Efter", {**ADMIN, **ANNA}).status_code == 200
    efter = reg.get("namn-e")
    assert efter["title"] == "Efter"
    for falt in ("owner_email", "status", "project_key", "created_at", "last_seen"):
        assert efter[falt] == fore[falt], falt


def test_bygge_skriver_inte_over_ett_bytt_namn(monkeypatch):
    """En Bygg-flik som öppnades före bytet skickar det gamla namnet med nästa bygge."""
    _deploy("namn-f", monkeypatch, "Gammalt")
    _admins(monkeypatch)
    _byt("namn-f", "Nytt", {**ADMIN, **ANNA})
    assert manage._titel_vid_bygge("namn-f", "Gammalt") == "Nytt"


def test_bygge_satter_namn_pa_ny_app_och_app_utan_namn(monkeypatch):
    assert manage._titel_vid_bygge("helt-ny-app", "Från bygget") == "Från bygget"
    assert manage._titel_vid_bygge("helt-ny-app", "") == "helt-ny-app"
    _deploy("namn-g", monkeypatch, "")                     # registrerad utan namn → id som namn
    assert manage._titel_vid_bygge("namn-g", "Riktigt namn") == "Riktigt namn"


def test_admins_registrering_byter_fortfarande_namn(monkeypatch):
    """POST /apps/{id} med title (supportens väg 2026-12-07) fungerar som förut."""
    _deploy("namn-h", monkeypatch, "Ett")
    _deploy("namn-h", monkeypatch, "Två")
    assert reg.get("namn-h")["title"] == "Två"


def test_byggprompten_later_inte_ai_pasta_att_namnet_ar_bytt():
    from app import generate
    for lane in (False, True):
        p = generate._system_prompt(lane)
        assert "NYTT NAMN PÅ APPEN" in p
        assert "Byt namn på appens kort" in p


def test_id_som_safe_name_andrar_raknas_inte_som_namn(monkeypatch):
    """Reservnamnet sparas rått ("min.app") men id:t lagras som safe_name ("min_app").
    Båda formerna betyder "inget riktigt namn" – bygget ska då få sätta namnet."""
    _deploy("min.app", monkeypatch, "")
    assert reg.get("min.app")["title"] == "min.app"
    assert manage._titel_vid_bygge("min.app", "Riktigt namn") == "Riktigt namn"


def test_namnet_loggas_inte(monkeypatch):
    """Namnet är fritext och kan innehålla personnamn – loggen får bara veta att det byttes."""
    _deploy("namn-logg", monkeypatch, "Före")
    _admins(monkeypatch)
    rader = []
    monkeypatch.setattr(manage.obslog, "log_event", lambda *a, **k: rader.append((a, k)))
    assert _byt("namn-logg", "Anna Svenssons ärenden", {**ADMIN, **ANNA}).status_code == 200
    assert rader, "namnbytet loggades inte alls"
    assert "Anna Svensson" not in repr(rader)
    assert "22 tecken" in repr(rader)
