"""Påminnelser lagda av en app (2026-09-23).

Beställarens invändning mot förra svaret var hela poängen: *"FormA(I) är en
vibecoding-plattform och våra användare ska inte kunna n8n eller att en app ska
delas i 3 delar."* Testerna nedan låser att appen kan be om en påminnelse — och att
plattformen inte blir en okontrollerad mejlkanal på köpet.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import paminnelser


@pytest.fixture(autouse=True)
def tom_lagring(tmp_path, monkeypatch):
    monkeypatch.setattr(paminnelser.settings, "apps_dir", str(tmp_path), raising=False)


def _om(dagar: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=dagar)).date().isoformat()


def test_paminnelse_laggs_och_listas():
    paminnelser.lagg("app-1", "anna@exempelby.se", "Dags för uppföljning",
                     "Område 7 ska följas upp.", _om(3), "kvartalsvis")
    rader = paminnelser.lista("app-1")
    assert len(rader) == 1
    assert rader[0]["upprepning"] == "kvartalsvis"
    assert rader[0]["aktiv"] is True


def test_datum_utan_klockslag_blir_morgon():
    """En påminnelse som kommer 02:00 läses inte av någon."""
    rad = paminnelser.lagg("app-1", "a@exempelby.se", "X", "", "2026-10-01")
    assert rad["forfaller"].startswith("2026-10-01T08:00")


def test_personnummer_stoppas():
    """Påminnelsen mejlas — den ska säga ATT något ska göras, inte återge innehållet."""
    with pytest.raises(ValueError, match="personnummer"):
        paminnelser.lagg("app-1", "a@exempelby.se", "Uppföljning",
                         "Gäller 19850101-1234 på avdelning 2.", _om(1))


def test_okand_upprepning_avvisas():
    with pytest.raises(ValueError, match="Okänd upprepning"):
        paminnelser.lagg("app-1", "a@exempelby.se", "X", "", _om(1), "varje skottår")


def test_bara_forfallna_kommer_med():
    paminnelser.lagg("app-1", "a@exempelby.se", "Snart", "", _om(5))
    paminnelser.lagg("app-1", "a@exempelby.se", "Nu", "", _om(-1))
    forfallna = paminnelser.forfallna()
    assert [r["amne"] for r in forfallna] == ["Nu"]


def test_engangs_stangs_av_efter_utskick():
    paminnelser.lagg("app-1", "a@exempelby.se", "En gång", "", _om(-1), "en gång")
    rad = paminnelser.forfallna()[0]
    paminnelser.kvittera(rad["id"], True)
    assert paminnelser.lista("app-1") == []
    assert paminnelser.forfallna() == []


def test_upprepning_flyttas_fram_utan_att_glida():
    """Nästa tid räknas från den FÖRFALLNA tiden, inte från nu — annars glider en
    månadsvis påminnelse några timmar för varje sen körning."""
    paminnelser.lagg("app-1", "a@exempelby.se", "Vecka", "", _om(-1), "veckovis")
    rad = paminnelser.forfallna()[0]
    forfoll = datetime.fromisoformat(rad["forfaller"])
    paminnelser.kvittera(rad["id"], True)
    ny = datetime.fromisoformat(paminnelser.lista("app-1")[0]["forfaller"])
    assert ny == forfoll + timedelta(days=7)


def test_misslyckat_utskick_behaller_tiden():
    """En påminnelse som tappas för att mejlservern hickade är värre än en sen."""
    paminnelser.lagg("app-1", "a@exempelby.se", "X", "", _om(-1), "veckovis")
    rad = paminnelser.forfallna()[0]
    paminnelser.kvittera(rad["id"], False)
    kvar = paminnelser.forfallna()
    assert len(kvar) == 1 and kvar[0]["id"] == rad["id"]


def test_appar_ser_bara_sina_egna():
    paminnelser.lagg("app-1", "a@exempelby.se", "Min", "", _om(1))
    paminnelser.lagg("app-2", "b@exempelby.se", "Annans", "", _om(1))
    assert [r["amne"] for r in paminnelser.lista("app-1")] == ["Min"]


def test_tak_per_app(monkeypatch):
    monkeypatch.setattr(paminnelser, "MAX_PER_APP", 2)
    for i in range(2):
        paminnelser.lagg("app-1", "a@exempelby.se", f"nr {i}", "", _om(1))
    with pytest.raises(ValueError, match="aktiva påminnelser"):
        paminnelser.lagg("app-1", "a@exempelby.se", "för mycket", "", _om(1))
