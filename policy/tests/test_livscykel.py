"""Tester för livscykelvakten.

Det som måste hålla, i fallande ordning av hur illa det blir om det inte gör det:
  1. Ingen app avvecklas utan att ägaren varnats först.
  2. Ingenting raderas — vakten sätter status och avpublicerar, inget annat.
  3. En otolkbar tidsstämpel får aldrig se ut som "gammal nog".
  4. Torrkörning och avstängd vakt skickar noll mejl.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import livscykel

NU = datetime(2026, 9, 16, 3, 15, tzinfo=timezone.utc)
AGARE = "agare@exempelby.se"


@pytest.fixture(autouse=True)
def _pa(monkeypatch):
    monkeypatch.setenv("LIVSCYKEL_AKTIVERAD", "true")
    monkeypatch.setenv("LIVSCYKEL_PAMINN_DAGAR", "30")
    monkeypatch.setenv("LIVSCYKEL_AVVECKLA_DAGAR", "60")
    monkeypatch.setenv("LIVSCYKEL_RADERINGSFRAGA_DAGAR", "90")
    monkeypatch.setenv("LIVSCYKEL_MIN_GLAPP_DAGAR", "14")
    # Journalen ligger kvar mellan tester i samma projektkatalog. Den är själva
    # minnet av vad som redan skickats — utan en nollställning ärver varje test
    # föregående tests påminnelser och proven mäter fel sak.
    import os
    p = livscykel._journal_path()
    if os.path.exists(p):
        os.unlink(p)


def _app(pid: str, dagar: int | None, *, publik: bool = False, tid: str | None = None) -> dict:
    sett = tid if tid is not None else (
        (NU - timedelta(days=dagar)).isoformat() if dagar is not None else None)
    return {"project_id": pid, "title": f"App {pid}", "last_seen": sett,
            "visibility": "publik" if publik else "intern", "owner_email": AGARE}


def _post(agare: str | None = AGARE, status: str = "aktiv") -> dict:
    return {"agare": agare, "status": status, "titel": "App"}


class _Uppsamlare:
    """Fångar det vakten gör i stället för att låta den mejla och skriva på riktigt."""

    def __init__(self, mejl_ok: bool = True):
        self.mejl: list[tuple[str, str, str]] = []
        self.status: list[tuple[str, str]] = []
        self.avpublicerade: list[str] = []
        self._ok = mejl_ok

    def mejla(self, till, amne, text):
        self.mejl.append((till, amne, text))
        return (self._ok, "" if self._ok else "SMTP nere")

    def satt_status(self, pid, status):
        self.status.append((pid, status))

    def avpublicera(self, pid):
        self.avpublicerade.append(pid)


def _kor(appar, poster, *, torr=False, u=None, senare: int = 0):
    """`senare` = så många dygn efter NU körs vakten (appens last_seen står still)."""
    u = u or _Uppsamlare()
    k = livscykel.kor(appar, poster, torrkorning=torr, mejla=u.mejla,
                      satt_status=u.satt_status, avpublicera=u.avpublicera,
                      nu=NU + timedelta(days=senare))
    return k, u


# --- vad som ska hända --------------------------------------------------------

def test_app_som_anvands_lamnas_ifred():
    k, u = _kor([_app("p1", 5)], {"p1": _post()})
    assert k["plan"] == []
    assert u.mejl == []


def test_trettio_dagar_ger_en_paminnelse_till_agaren():
    k, u = _kor([_app("p1", 35)], {"p1": _post()})
    assert [r["atgard"] for r in k["plan"]] == ["paminn"]
    assert len(u.mejl) == 1
    till, amne, text = u.mejl[0]
    assert till == AGARE
    assert "35 dagar" in amne
    # Brevet ska säga hur man behåller appen, annars är det bara en tillsägelse.
    assert "/app/p1/" in text and "25 dagar" in text      # stängs vid 60 (30/60/90)


def test_paminnelsen_skickas_bara_en_gang():
    appar, poster = [_app("p1", 35)], {"p1": _post()}
    _kor(appar, poster)
    k2, u2 = _kor(appar, poster)
    assert k2["plan"] == []
    assert u2.mejl == []


def test_ingen_avveckling_utan_foregaende_varning():
    """Den viktigaste regeln: en app som aldrig fått ett brev avvecklas inte, hur
    gammal den än är. Den varnas först och avvecklas vid nästa körning."""
    k, u = _kor([_app("p1", 200)], {"p1": _post()})
    assert [r["atgard"] for r in k["plan"]] == ["paminn"]
    assert u.status == []


def test_avveckling_efter_varning_satter_status_och_mejlar():
    appar, poster = [_app("p1", 65, publik=True)], {"p1": _post()}
    _kor(appar, poster)                       # varningen
    k, u = _kor(appar, poster, senare=15)     # avvecklingen, efter glappet
    assert [r["atgard"] for r in k["plan"]] == ["avveckla"]
    assert u.status == [("p1", "avvecklad")]
    assert u.avpublicerade == ["p1"]          # publik app slutar vara publik
    assert "avvecklad" in u.mejl[0][1]
    assert "INGENTING ÄR RADERAT" in u.mejl[0][2]
    assert "aldrig bort utan ditt ja" in u.mejl[0][2]


def test_ingen_stangning_samma_natt_som_varningen():
    """En app som passerat flera frister medan vakten var avstängd ska inte gå från
    påminnelse till stängning över en natt: ägaren får minst glappet (14 dygn)."""
    appar, poster = [_app("p1", 200)], {"p1": _post()}
    _kor(appar, poster)                       # varning
    k, u = _kor(appar, poster, senare=1)      # nästa natt
    assert k["plan"] == [] and u.status == [] and u.mejl == []
    k, u = _kor(appar, poster, senare=14)     # glappet passerat
    assert [r["atgard"] for r in k["plan"]] == ["avveckla"]


def test_intern_app_avpubliceras_inte():
    appar, poster = [_app("p1", 65)], {"p1": _post()}
    _kor(appar, poster)
    _, u = _kor(appar, poster, senare=15)
    assert u.avpublicerade == []


# --- 30 / 60 / 90 -------------------------------------------------------------

def test_hela_kedjan_30_60_90_raderar_aldrig():
    """30 → mejl, 60 → stängd, 90 → en FRÅGA om radering. Ingenting raderas, och
    frågan ställs bara en gång."""
    appar, poster = [_app("p1", 31, publik=True)], {"p1": _post()}
    k, u = _kor(appar, poster)                            # dag 31
    assert [r["atgard"] for r in k["plan"]] == ["paminn"]
    k, u = _kor(appar, poster, senare=30)                 # dag 61
    assert [r["atgard"] for r in k["plan"]] == ["avveckla"]
    assert u.status == [("p1", "avvecklad")]
    k, u = _kor(appar, poster, senare=45)                 # dag 76: för tidigt för frågan
    assert k["plan"] == []
    k, u = _kor(appar, poster, senare=60)                 # dag 91
    assert [r["atgard"] for r in k["plan"]] == ["fraga_radering"]
    assert k["raderingsfragor"] == 1
    till, amne, text = u.mejl[0]
    assert till == AGARE and "tas bort" in amne
    assert "aldrig bort utan ditt ja" in text and "allmän handling" in text
    assert u.status == [] and u.avpublicerade == []      # frågan ändrar ingenting
    k, u = _kor(appar, poster, senare=90)                 # dag 121: inget tjat
    assert k["plan"] == [] and u.mejl == []


def test_raderingsfragan_bara_for_appar_som_vakten_stangde():
    """En admin som satt `avvecklad` för hand har redan bestämt sig — ingen fråga."""
    k, u = _kor([_app("p1", 300)], {"p1": _post(status="avvecklad")})
    assert k["plan"] == [] and u.mejl == []


def test_misslyckad_raderingsfraga_skickas_igen():
    appar, poster = [_app("p1", 61)], {"p1": _post()}
    _kor(appar, poster, senare=-31)                       # påminnelse dag 30
    _kor(appar, poster, senare=0)                         # stängd dag 61
    k, _ = _kor(appar, poster, senare=30, u=_Uppsamlare(mejl_ok=False))   # dag 91, posten nere
    assert k["raderingsfragor"] == 0 and k["fel"]
    k, u = _kor(appar, poster, senare=31)
    assert [r["atgard"] for r in k["plan"]] == ["fraga_radering"] and len(u.mejl) == 1


def test_standardfristerna_ar_30_60_90(monkeypatch):
    for n in ("LIVSCYKEL_PAMINN_DAGAR", "LIVSCYKEL_AVVECKLA_DAGAR",
              "LIVSCYKEL_RADERINGSFRAGA_DAGAR", "LIVSCYKEL_MIN_GLAPP_DAGAR"):
        monkeypatch.delenv(n, raising=False)
    i = livscykel.installningar()
    assert (i["paminn_dagar"], i["avveckla_dagar"], i["fraga_dagar"], i["min_glapp_dagar"]) == (30, 60, 90, 14)


def test_app_utan_agare_avvecklas_aldrig_automatiskt():
    """Ingen att varna → ingen tyst avveckling. Den hamnar i rapporten i stället."""
    k, u = _kor([_app("p1", 300)], {"p1": _post(agare=None)})
    assert [r["atgard"] for r in k["plan"]] == ["saknar_agare"]
    assert u.status == [] and u.mejl == []
    assert k["saknar_agare"] == 1


def test_redan_avvecklad_app_tjatas_det_inte_om():
    k, _ = _kor([_app("p1", 300)], {"p1": _post(status="avvecklad")})
    assert k["plan"] == []


# --- fail-safe ----------------------------------------------------------------

def test_otolkbar_tidsstampel_ror_ingenting():
    """Samma regel som i gallringen: en trasig tid får aldrig se ut som gammal."""
    for trasig in ("", "i förrgår", None):
        k, _ = _kor([_app("p1", None, tid=trasig)], {"p1": _post()})
        assert k["plan"] == []


def test_torrkorning_skickar_ingenting():
    k, u = _kor([_app("p1", 95)], {"p1": _post()}, torr=True)
    assert k["torrkorning"] is True
    assert k["plan"], "planen ska fortfarande räknas fram och synas i rapporten"
    assert u.mejl == [] and u.status == []


def test_avstangd_vakt_gor_ingenting_aven_med_verkstall(monkeypatch):
    monkeypatch.setenv("LIVSCYKEL_AKTIVERAD", "false")
    k, u = _kor([_app("p1", 95)], {"p1": _post()})
    assert k["torrkorning"] is True
    assert u.mejl == [] and u.status == []


def test_misslyckat_mejl_journalfors_inte_som_skickat():
    """Går posten inte fram ska nästa körning försöka igen — annars tystnar vakten
    för just den app som ingen fick veta om."""
    u = _Uppsamlare(mejl_ok=False)
    appar, poster = [_app("p1", 35)], {"p1": _post()}
    k, _ = _kor(appar, poster, u=u)
    assert k["paminnelser"] == 0 and k["fel"]
    k2, u2 = _kor(appar, poster)
    assert [r["atgard"] for r in k2["plan"]] == ["paminn"]
    assert len(u2.mejl) == 1


def test_avvecklingen_sker_aven_om_brevet_fastnar():
    """Statusen först, mejlet sedan: en app som avvecklats ska inte kunna ligga kvar
    som aktiv bara för att SMTP strulade."""
    appar, poster = [_app("p1", 65)], {"p1": _post()}
    _kor(appar, poster)
    u = _Uppsamlare(mejl_ok=False)
    k, _ = _kor(appar, poster, u=u, senare=15)
    assert u.status == [("p1", "avvecklad")]
    assert k["avvecklade"] == 1 and k["fel"]


def test_fristerna_gar_att_andra(monkeypatch):
    monkeypatch.setenv("LIVSCYKEL_PAMINN_DAGAR", "7")
    k, _ = _kor([_app("p1", 10)], {"p1": _post()})
    assert [r["atgard"] for r in k["plan"]] == ["paminn"]


# --- provomgång (--testmottagare) --------------------------------------------

TEST_ADRESS = "test.person@exempelby.se"


def _kor_test(appar, poster, u=None):
    u = u or _Uppsamlare()
    k = livscykel.kor(appar, poster, torrkorning=False, mejla=u.mejla,
                      satt_status=u.satt_status, avpublicera=u.avpublicera,
                      nu=NU, testmottagare=TEST_ADRESS)
    return k, u


def test_provomgang_skickar_bara_till_testadressen():
    k, u = _kor_test([_app("p1", 35)], {"p1": _post()})
    assert [m[0] for m in u.mejl] == [TEST_ADRESS]
    assert "[TEST]" in u.mejl[0][1]
    # Den som läser testbrevet ska se vem det HADE gått till.
    assert AGARE in u.mejl[0][2]
    assert k["testmottagare"] == TEST_ADRESS


def test_provomgang_ror_ingen_status_och_ingen_journal():
    appar, poster = [_app("p1", 95, publik=True)], {"p1": _post()}
    _kor_test(appar, poster)                  # påminnelsen
    k, u = _kor_test(appar, poster)           # samma sak igen — inget minns
    assert u.status == [] and u.avpublicerade == []
    assert [r["atgard"] for r in k["plan"]] == ["paminn"]
    assert [m[0] for m in u.mejl] == [TEST_ADRESS]


def test_provomgang_behover_inte_att_vakten_ar_pasla(monkeypatch):
    """Testläget kan inte röra någon annans app, så det ska gå att köra innan
    vakten slagits på — det är hela syftet: se breven först."""
    monkeypatch.setenv("LIVSCYKEL_AKTIVERAD", "false")
    _, u = _kor_test([_app("p1", 35)], {"p1": _post()})
    assert len(u.mejl) == 1 and u.mejl[0][0] == TEST_ADRESS


def test_provomgang_pastar_inte_att_appar_avvecklats_i_registret():
    """Rapporten räknar breven, men ingen app får vara avvecklad efteråt."""
    appar, poster = [_app("p1", 65)], {"p1": _post()}
    livscykel.kor(appar, poster, torrkorning=False, mejla=_Uppsamlare().mejla,
                  nu=NU - timedelta(days=15))                              # varning skarpt, 15 dygn sedan
    k, u = _kor_test(appar, poster)
    assert [r["atgard"] for r in k["plan"]] == ["avveckla"]
    assert u.status == []
