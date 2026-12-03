"""Säkerhetsgranskning 2026-08-28 — regressionstester för fynd #2 (admin-authz) och
#3 (IDOR mot appdata). Bekräftar att master-nyckel-per-väg inte längre räcker för en
inloggad icke-admin, och att ägd appdata inte kan nås av fel användare."""
from fastapi.testclient import TestClient

from app import main as m
from app import policy_client

ADMIN = {"X-Admin-Key": "test-admin"}                     # master-nyckel, ingen identitet
ANNA = {"X-Auth-Request-Email": "anna@exempelby.se"}    # ägare
BJORN = {"X-Auth-Request-Email": "bjorn@exempelby.se"}  # annan inloggad användare

client = TestClient(m.app)


async def _fake_provision(project_id):
    return {"project_id": project_id, "project_key": f"pk_{project_id}"}


async def _fake_proxy(method, pid, path, key, params=None, json_body=None, extra_headers=None):
    return 200, {"ok": True, "app": pid}


def _deploy(pid, owner_headers, monkeypatch):
    monkeypatch.setattr(m.hd, "provision", _fake_provision)
    r = client.post(f"/apps/{pid}", json={"title": pid}, headers={**ADMIN, **(owner_headers or {})})
    assert r.status_code == 200, r.text
    return r.json()


def _set_admins(monkeypatch, *emails):
    admins = {e.lower() for e in emails}

    async def fake_is_admin(email):
        return (email or "").strip().lower() in admins
    monkeypatch.setattr(policy_client, "is_admin", fake_is_admin)


# ---- Fynd #2: admin-endpoints kräver admin-ROLL för inloggade, ej bara nyckel ----

def test_archive_denied_for_nonadmin_user(monkeypatch):
    _deploy("app-a", ANNA, monkeypatch)
    _set_admins(monkeypatch)  # ingen är admin
    # Björn har master-nyckeln injicerad av nginx (simuleras) + sin identitet → ska NEKAS.
    r = client.post("/apps/app-a/archive", headers={**ADMIN, **BJORN})
    assert r.status_code == 403


def test_archive_allowed_for_admin_user(monkeypatch):
    _deploy("app-b", ANNA, monkeypatch)
    _set_admins(monkeypatch, "boss@exempelby.se")
    r = client.post("/apps/app-b/archive",
                    headers={**ADMIN, "X-Auth-Request-Email": "boss@exempelby.se"})
    assert r.status_code == 200


def test_archive_allowed_for_keyonly_internal(monkeypatch):
    _deploy("app-c", ANNA, monkeypatch)
    _set_admins(monkeypatch)
    # Internt service-anrop: master-nyckel men INGEN identitet → släpps (app-sandbox ej extern).
    r = client.post("/apps/app-c/archive", headers=ADMIN)
    assert r.status_code == 200


def test_share_approve_denied_for_nonadmin_user(monkeypatch):
    _deploy("app-d", ANNA, monkeypatch)
    _set_admins(monkeypatch)
    client.post("/app/app-d/share", json={"email": "bjorn@exempelby.se"}, headers=ANNA)
    pend = client.get("/shares", headers=ADMIN).json()["shares"]  # key-only internal → ok
    sid = next(s["id"] for s in pend if s["project_id"] == "app-d")
    # Björn försöker godkänna sin egen delning via injicerad nyckel → NEKAS (ej admin).
    r = client.post(f"/shares/{sid}/approve", headers={**ADMIN, **BJORN})
    assert r.status_code == 403


def test_list_shares_denied_for_nonadmin_user(monkeypatch):
    _set_admins(monkeypatch)
    r = client.get("/shares", headers={**ADMIN, **BJORN})
    assert r.status_code == 403


def test_list_all_apps_denied_for_nonadmin(monkeypatch):
    _deploy("app-e", ANNA, monkeypatch)
    _deploy("app-f", BJORN, monkeypatch)
    _set_admins(monkeypatch)
    # Björn (ej admin) begär hela listan (utan ?mine) → får BARA sina egna, inte Annas.
    apps = client.get("/apps", headers={**ADMIN, **BJORN}).json()["apps"]
    ids = {a["project_id"] for a in apps}
    assert "app-e" not in ids and "app-f" in ids


def test_codereview_report_owner_or_admin(monkeypatch):
    _deploy("rep-app", ANNA, monkeypatch)
    _set_admins(monkeypatch, "boss@exempelby.se")
    # Ägaren ser sin egen apps rapport (även om ej admin):
    assert client.get("/apps/rep-app/codereview", headers={**ADMIN, **ANNA}).status_code == 200
    # Admin ser alla:
    assert client.get("/apps/rep-app/codereview",
                      headers={**ADMIN, "X-Auth-Request-Email": "boss@exempelby.se"}).status_code == 200
    # Främling (ej ägare, ej admin) nekas:
    assert client.get("/apps/rep-app/codereview", headers={**ADMIN, **BJORN}).status_code == 403


# ---- Fynd #3: IDOR mot appdata ----

def test_data_idor_owned_app_blocks_other_user(monkeypatch):
    _deploy("owned", ANNA, monkeypatch)
    monkeypatch.setattr(m.hd, "proxy", _fake_proxy)
    # Fel användare → 403; ägaren → 200.
    assert client.get("/app/owned/data/items", headers=BJORN).status_code == 403
    assert client.get("/app/owned/data/items", headers=ANNA).status_code == 200


def test_data_ownerless_app_open_to_all(monkeypatch):
    # Ägarlös app (F-40-pilot): öppen för alla inloggade — bakåtkompatibelt.
    monkeypatch.setattr(m.hd, "provision", _fake_provision)
    client.post("/apps/free", json={"title": "free"}, headers=ADMIN)  # ingen ägar-header
    monkeypatch.setattr(m.hd, "proxy", _fake_proxy)
    assert client.get("/app/free/data/items", headers=BJORN).status_code == 200


# ---- Delade appar syns i Mina appar (2026-09-21) ----------------------------
# Rapporterat i drift: Anna delade en app med Björn, delningen godkändes, och varje
# grind släppte igenom honom — men appen fanns ingenstans i hans gränssnitt. Listan
# frågade bara efter owner_email. En delning som inte går att hitta är ingen delning.

def test_delad_app_syns_i_mina_appar(monkeypatch):
    _deploy("delad-app", ANNA, monkeypatch)
    _set_admins(monkeypatch, "root@exempelby.se")
    client.post("/app/delad-app/share", json={"email": "bjorn@exempelby.se"},
                headers={**ADMIN, **ANNA})
    # Välj delningen på app + mottagare, ALDRIG på plats i listan. Förut stod här
    # `["shares"][-1]` — men listan är sorterad nyast FÖRST (requested_at DESC), så [-1]
    # är den ÄLDSTA väntande delningen. test_share_approve_denied lämnar en väntande
    # delning av app-d till Björn i samma databas, och den godkändes i stället. Testet
    # gick bara igenom när båda råkade få samma sekund (då är ordningen odefinierad) —
    # därav "instabilt" (utrett 2026-09-30, reproducerat 3/3 med en sekunds paus).
    pending = client.get("/shares?status=pending", headers=ADMIN).json()["shares"]
    delning = next(s for s in pending
                   if s["project_id"] == "delad-app" and s["email"] == "bjorn@exempelby.se")
    r = client.post(f"/shares/{delning['id']}/approve", headers=ADMIN)
    assert r.status_code == 200, r.text

    r = client.get("/apps?mine=1", headers={**ADMIN, **BJORN})
    assert r.status_code == 200, r.text
    appar = {a["project_id"]: a for a in r.json()["apps"]}
    assert "delad-app" in appar, "delad app saknas i mottagarens lista"
    assert appar["delad-app"]["delad_med_mig"] is True


def test_egen_app_ar_inte_markt_som_delad(monkeypatch):
    _deploy("egen-app", ANNA, monkeypatch)
    r = client.get("/apps?mine=1", headers={**ADMIN, **ANNA})
    appar = {a["project_id"]: a for a in r.json()["apps"]}
    assert appar["egen-app"]["delad_med_mig"] is False


def test_nyss_delad_app_hamnar_overst(monkeypatch):
    """Rapporterat 2026-11-12: delade appar lades sist, under alla egna — en nyss delad
    app hamnade på plats 12 av 15 och mottagaren trodde att delningen inte fungerat.
    En gammal app som just delats ska sorteras på när delningen godkändes."""
    from app.routers import manage
    _deploy("bjorns-gamla", BJORN, monkeypatch)
    _deploy("annas-rapport", ANNA, monkeypatch)
    con = manage.reg._conn()
    with con:
        con.execute("UPDATE apps SET last_seen='2026-01-01T00:00:00+00:00' "
                    "WHERE project_id IN ('annas-rapport')")
        con.execute("UPDATE apps SET last_seen='2026-06-01T00:00:00+00:00' "
                    "WHERE project_id IN ('bjorns-gamla')")
    con.close()
    client.post("/app/annas-rapport/share", json={"email": "bjorn@exempelby.se"},
                headers={**ADMIN, **ANNA})
    pending = client.get("/shares?status=pending", headers=ADMIN).json()["shares"]
    sid = next(s["id"] for s in pending
               if s["project_id"] == "annas-rapport" and s["email"] == "bjorn@exempelby.se")
    assert client.post(f"/shares/{sid}/approve", headers=ADMIN).status_code == 200

    ids = [a["project_id"] for a in
           client.get("/apps?mine=1", headers={**ADMIN, **BJORN}).json()["apps"]]
    assert ids.index("annas-rapport") < ids.index("bjorns-gamla")


def test_odelad_app_syns_inte_for_annan(monkeypatch):
    """Grunden får inte gå förlorad: utan delning ska appen inte dyka upp."""
    _deploy("hemlig-app", ANNA, monkeypatch)
    r = client.get("/apps?mine=1", headers={**ADMIN, **BJORN})
    assert "hemlig-app" not in {a["project_id"] for a in r.json()["apps"]}


# ---- Överlåtelse (2026-09-23) ----------------------------------------------
# Rapporterat: en app fick ny systemägare i AI-registret, men mottagaren kunde
# fortfarande bara öppna den. owner_email — som bär rätten att redigera, dela,
# publicera och radera — gick inte att flytta alls.

def test_overlatelse_flyttar_agarskapet(monkeypatch):
    _deploy("overlat-app", ANNA, monkeypatch)
    r = client.post("/app/overlat-app/overlat", json={"email": "bjorn@exempelby.se"},
                    headers={**ADMIN, **ANNA})
    assert r.status_code == 200, r.text
    assert r.json()["app"]["owner_email"] == "bjorn@exempelby.se"
    # Björn ser den som SIN app, inte som delad.
    appar = {a["project_id"]: a for a in
             client.get("/apps?mine=1", headers={**ADMIN, **BJORN}).json()["apps"]}
    assert appar["overlat-app"]["delad_med_mig"] is False


def test_tidigare_agare_behaller_atkomst(monkeypatch):
    """En överlåtelse flyttar ansvaret — den ska inte låsa ute den som byggde appen."""
    _deploy("overlat-kvar", ANNA, monkeypatch)
    client.post("/app/overlat-kvar/overlat", json={"email": "bjorn@exempelby.se"},
                headers={**ADMIN, **ANNA})
    appar = {a["project_id"]: a for a in
             client.get("/apps?mine=1", headers={**ADMIN, **ANNA}).json()["apps"]}
    assert "overlat-kvar" in appar, "tidigare ägaren tappade appen helt"
    assert appar["overlat-kvar"]["delad_med_mig"] is True


def test_bara_agaren_far_overlata(monkeypatch):
    _deploy("overlat-skydd", ANNA, monkeypatch)
    _set_admins(monkeypatch, "root@exempelby.se")
    r = client.post("/app/overlat-skydd/overlat", json={"email": "bjorn@exempelby.se"},
                    headers=BJORN)   # ingen master-nyckel, inte ägare
    assert r.status_code == 403
