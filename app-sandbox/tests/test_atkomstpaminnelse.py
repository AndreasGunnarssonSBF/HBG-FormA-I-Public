"""Påminnelse om åtkomstperioden (2026-10-13): 14 dagar före + när den gått ut, en gång per period."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import atkomstpaminnelse as ap
from app import paminnelser_kor
from app._common import reg

AGARE = "agare@exempelby.se"
NU = datetime(2026, 10, 13, 8, 0, tzinfo=timezone.utc)


def _satt(pid, niva, till, agare=AGARE):
    reg.upsert(pid, f"App {pid}", "nyckel", owner_email=agare)
    con = reg._conn()
    with con:
        con.execute("UPDATE apps SET visibility=?, atkomst_till=?, atkomst_paminnd_for=NULL, "
                    "atkomst_utgang_for=NULL, owner_email=? WHERE project_id=?",
                    (niva, till.isoformat() if till else None, agare or None, pid))
    con.close()


@pytest.fixture(autouse=True)
def _rent():
    con = reg._conn()
    with con:
        con.execute("UPDATE apps SET visibility='intern', atkomst_till=NULL WHERE project_id LIKE 'tp-%'")
    con.close()


def _for(pid, nu=NU):
    return [r for r in ap.att_skicka(nu) if r["app_id"] == pid]


def test_inget_mejl_langt_fore_slutdatum():
    _satt("tp-langt", "organisationen", NU + timedelta(days=60))
    assert _for("tp-langt") == []


def test_ett_mejl_inom_fjorton_dagar_och_bara_en_gang():
    _satt("tp-snart", "organisationen", NU + timedelta(days=10))
    rader = _for("tp-snart")
    assert len(rader) == 1 and rader[0]["typ"] == "fore" and rader[0]["till"] == AGARE
    assert "blir privat om 10 dagar" in rader[0]["amne"] and "Åtkomst" in rader[0]["text"]
    ap.kvittera(rader[0])
    assert _for("tp-snart") == []                                   # inte igen
    assert _for("tp-snart", NU + timedelta(days=5)) == []           # inte heller dagen efter


def test_mejl_nar_perioden_gatt_ut_en_gang():
    _satt("tp-ute", "publik", NU - timedelta(days=1))
    rader = _for("tp-ute")
    assert len(rader) == 1 and rader[0]["typ"] == "utgang" and "är privat igen" in rader[0]["amne"]
    ap.kvittera(rader[0])
    assert _for("tp-ute") == []


def test_fornyad_period_ger_ny_paminnelse():
    _satt("tp-forny", "organisationen", NU + timedelta(days=5))
    ap.kvittera(_for("tp-forny")[0])
    nytt = NU + timedelta(days=200)
    con = reg._conn()
    with con:
        con.execute("UPDATE apps SET atkomst_till=? WHERE project_id='tp-forny'", (nytt.isoformat(),))
    con.close()
    assert _for("tp-forny") == []                                   # för långt bort
    assert len(_for("tp-forny", nytt - timedelta(days=7))) == 1     # men nära nya slutet: ja


@pytest.mark.parametrize("niva,till,agare", [
    ("publik", None, AGARE),            # de två gamla publika apparna: ingen tidsgräns
    ("intern", NU + timedelta(days=3), AGARE),
    ("organisationen", NU + timedelta(days=3), ""),
])
def test_inget_mejl_utan_tidsgrans_privat_eller_utan_agare(niva, till, agare):
    _satt("tp-inget", niva, till, agare)
    assert _for("tp-inget") == []


def test_mejlet_gar_via_plattformens_mejlvag_med_formai_som_avsandare(monkeypatch):
    _satt("tp-skicka", "organisationen", NU + timedelta(days=3))
    skickat = {}

    class Svar:
        status_code = 200
        headers = {"content-type": "application/json"}

        def json(self):
            return {"ok": True}

    def post(url, json, headers, timeout):
        skickat.update(json)
        return Svar()

    monkeypatch.setattr(paminnelser_kor.httpx, "post", post)
    rad = _for("tp-skicka")[0]
    ok, _ = paminnelser_kor._skicka(rad)
    assert ok and skickat["kalla"] == "atkomst:tp-skicka" and skickat["text"].endswith("— FormA(I)")
