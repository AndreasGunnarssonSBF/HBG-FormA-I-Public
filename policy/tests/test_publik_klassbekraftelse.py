"""En admin kan intyga öppen klass vid publicering, men aldrig över personuppgift/känslig."""
from __future__ import annotations

import asyncio

import pytest

from app import apps_overview, project_md


@pytest.fixture()
def _md(monkeypatch):
    """project.md i minnet, så att provet inte beror på var projektkatalogen ligger."""
    filer: dict[str, str] = {}
    monkeypatch.setattr(project_md, "read_project_md", lambda pid: filer.get(pid))
    monkeypatch.setattr(project_md, "write_project_md", lambda pid, text: filer.__setitem__(pid, text))
    return filer


def _sandbox(monkeypatch, svar: dict, status: int = 200) -> list:
    anrop: list = []

    async def _post(path, body, user):
        anrop.append((path, body))
        return status, svar
    monkeypatch.setattr(apps_overview, "_post", _post)
    return anrop


def _besluta(**kw):
    return asyncio.run(apps_overview.decide_publish("app-x", True, "admin@exempelby.se", **kw))


MD = "# App\n\n## Datahantering\nDataklass: {}\n\n## Ändringslogg\n- skapad\n"


def test_intygandet_skriver_klassen_och_namnet(monkeypatch, _md):
    _md["app-x"] = MD.format("intern")
    anrop = _sandbox(monkeypatch, {"klass_ska_bekraftas": True, "publik": False, "niva": "intern"})
    svar = _besluta(bekrafta_oppen=True)
    assert svar["ok"] is True and svar["publik"] is True and svar["niva"] == "publik"
    assert anrop[0][1]["bekrafta_oppen"] is True
    assert "Dataklass: öppen" in _md["app-x"]
    assert "bekräftad av admin@exempelby.se" in _md["app-x"]


def test_stoppas_beslutet_i_sandlådan_andras_inte_klassen(monkeypatch, _md):
    _md["app-x"] = MD.format("intern")
    _sandbox(monkeypatch, {"detail": "kodgranskningen stoppade"}, status=409)
    svar = _besluta(bekrafta_oppen=True)
    assert svar == {"ok": False, "error": "kodgranskningen stoppade"}
    assert "Dataklass: intern" in _md["app-x"]


def test_utan_begaran_fran_sandladan_rors_inte_klassen(monkeypatch, _md):
    _md["app-x"] = MD.format("intern")
    _sandbox(monkeypatch, {"klass_ska_bekraftas": False, "publik": False})
    assert _besluta()["ok"] is True
    assert "Dataklass: intern" in _md["app-x"]


@pytest.mark.parametrize("klass", ["personuppgift", "känslig"])
def test_personuppgift_och_kanslig_gar_aldrig_att_intyga_bort(monkeypatch, _md, klass):
    _md["app-x"] = MD.format(klass)
    _sandbox(monkeypatch, {"klass_ska_bekraftas": True, "publik": False})
    svar = _besluta(bekrafta_oppen=True)
    assert svar["ok"] is False
    assert f"Dataklass: {klass}" in _md["app-x"]
