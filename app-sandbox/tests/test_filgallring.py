"""Gallring av uppladdade underlag (2026-09-23).

Uppföljningspiloten tar emot bemanningsscheman och personalförteckningar. Appen
analyserar dem en gång — filen blir kvar för alltid. Testerna låser det som gör
gallringen försvarbar inför en dataskyddssamordnare: den raderar bara det som
passerat en BESLUTAD frist, den behåller det den inte kan tidsbestämma, och den
raderar ingenting alls i torrkörning.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import filgallring


class FalskRegistry:
    def __init__(self, appar):
        self._appar = appar

    def list(self, status=None, owner=None):
        return self._appar

    def get(self, pid):
        return next((a for a in self._appar if a["project_id"] == pid), None)


def _fil(fid, dagar_gammal, namn="schema.docx"):
    tid = datetime.now(timezone.utc) - timedelta(days=dagar_gammal)
    return {"id": fid, "name": namn, "size": 1024, "created_at": tid.isoformat()}


@pytest.fixture()
def rigg(monkeypatch):
    """En app med tre filer: 100 dygn, 10 dygn, och en med trasig tidsstämpel."""
    filer = {
        "app-1": [_fil("f-gammal", 100), _fil("f-ny", 10),
                  {"id": "f-trasig", "name": "x.docx", "created_at": "i förrgår"}],
    }
    raderade = []
    monkeypatch.setattr(filgallring, "reg",
                        FalskRegistry([{"project_id": "app-1", "project_key": "pk"}]))

    async def fake_proxy(method, pid, path, key, params=None, json_body=None):
        if method == "GET" and path == "_files":
            return 200, {"files": filer.get(pid, [])}
        if method == "DELETE":
            fid = path.split("/", 1)[1]
            raderade.append(fid)
            filer[pid] = [f for f in filer[pid] if f["id"] != fid]
            return 200, {"deleted": True}
        return 404, {}

    monkeypatch.setattr(filgallring.hd, "proxy", fake_proxy)
    return raderade


@pytest.mark.anyio
async def test_bara_filer_over_fristen_raknas(rigg):
    rapport = await filgallring.inventera(30)
    assert [g["file_id"] for g in rapport["gamla"]] == ["f-gammal"]
    assert rapport["appar_genomsokta"] == 1


@pytest.mark.anyio
async def test_otolkbar_tidsstampel_behalls(rigg):
    """En trasig tidsstämpel får ALDRIG se ut som 'gammal nog att radera'."""
    rapport = await filgallring.inventera(30)
    assert rapport["behallna_otolkbar_tid"] == 1
    assert all(g["file_id"] != "f-trasig" for g in rapport["gamla"])


@pytest.mark.anyio
async def test_torrkorning_raderar_ingenting(rigg):
    rapport = await filgallring.gallra(30, torrkorning=True)
    assert rapport["raderade"] == 0
    assert rigg == []


@pytest.mark.anyio
async def test_skarp_korning_raderar_bara_det_gamla(rigg):
    rapport = await filgallring.gallra(30, torrkorning=False)
    assert rapport["raderade"] == 1
    assert rigg == ["f-gammal"]


@pytest.mark.anyio
async def test_taket_hindrar_att_allt_toms_pa_en_gang(rigg, monkeypatch):
    """En felaktig frist ska inte kunna tömma fillagret innan någon läst rapporten."""
    rapport = await filgallring.gallra(1, torrkorning=False, tak=1)
    assert rapport["raderade"] == 1
    assert rapport["tak_traffat"] is True
