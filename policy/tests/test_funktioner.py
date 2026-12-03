"""Av/på-växlarna för bannerns funktioner (funktioner.py).

Testerna siktar på det som faktiskt kan gå sönder i drift, inte på getters:

* **Default på.** En ny installation utan flaggfil ska bete sig exakt som innan
  växlarna fanns. En bugg här släcker halva plattformen vid nästa driftsättning.
* **Grinden, inte bara menyn.** Att dölja en länk är ingen åtkomstkontroll —
  adressen är gissningsbar. En avstängd funktion måste svara nej på sin EGEN adress
  och i de endpoints sidan anropar.
* **Skrivskyddet.** Vem som helst inloggad får LÄSA vilka funktioner som är på
  (båda menyerna behöver det), men bara admins får skriva.
* **Trasig/okänd data fäller inte sidan.** Filen skrivs av admins och kan komma
  från en nyare version; en oväntad nyckel får aldrig ta ned menyn.
* **De två menyerna går inte isär.** Bannern (Header.tsx) och de server-renderade
  sidornas meny (welcome.py) måste tala om SAMMA funktions-id:n.
"""
from __future__ import annotations

import asyncio
import io
import json
import os

import pytest
from fastapi import HTTPException, UploadFile

from app import funktioner
from app.config import settings
from app.routers import admin as admin_rutt
from app.routers import pages as sidor

ADMIN = "admin@exempelby.se"
VANLIG = "medarbetare@exempelby.se"


@pytest.fixture(autouse=True)
def _flaggfil(tmp_path, monkeypatch):
    """Egen flaggfil per test — annars läcker ett avstängt läge in i nästa test."""
    monkeypatch.setattr(settings, "funktioner_path", str(tmp_path / "_funktioner.json"))
    return tmp_path / "_funktioner.json"


@pytest.fixture()
def _admins(monkeypatch):
    """Bara ADMIN är admin. `_require_admin` läser via _common.is_admin."""
    from app import _common
    monkeypatch.setattr(_common, "is_admin", lambda e: (e or "").lower() == ADMIN)


def _skriv(path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


# --- Default = på -------------------------------------------------------------

# Undantag sedan 2026-10-08: funktioner med `default_pa: False` (byggda men inte
# släppta, t.ex. behovsprocessen) är AV utan fil. Allt ANNAT ska fortfarande vara på.
def _alla_utom_default_av():
    return [f for f in funktioner.alla() if f["id"] not in funktioner._DEFAULT_AV]


def test_utan_fil_ar_allt_pa(_flaggfil):
    assert not os.path.exists(_flaggfil)
    assert all(f["pa"] for f in _alla_utom_default_av())
    assert not any(f["pa"] for f in funktioner.alla() if f["id"] in funktioner._DEFAULT_AV)
    assert funktioner.ar_pa("bild") is True


def test_tom_fil_ar_allt_pa(_flaggfil):
    _skriv(_flaggfil, {})
    assert funktioner.ar_pa("bild") is True


def test_trasig_fil_ar_allt_pa(_flaggfil):
    """En halvskriven eller manuellt petad fil får inte släcka plattformen."""
    _flaggfil.write_text("{ inte json alls", encoding="utf-8")
    assert funktioner.ar_pa("bild") is True
    assert all(f["pa"] for f in _alla_utom_default_av())


def test_okand_flagga_och_skrapvarde_faller_inte_sidan(_flaggfil):
    """Filen kan vara skriven av en nyare version (okänd nyckel) eller för hand
    (fel typ). Inget av det är ett beslut om att stänga något."""
    _skriv(_flaggfil, {"finns-inte-langre": False, "bild": "nej", "chatt": None})
    assert funktioner.ar_pa("bild") is True      # sträng är inte False
    assert funktioner.ar_pa("chatt") is True     # null är inte False
    assert funktioner.ar_pa("finns-inte-langre") is True
    # Sidan renderas fortfarande, med hela menyn:
    from app.welcome import with_nav
    assert 'href="/bild"' in with_nav("<body></body>")


def test_okand_nyckel_overlever_en_skrivning(_flaggfil):
    """Vi kastar inte tyst bort data vi inte förstår — nästa version kan behöva den."""
    _skriv(_flaggfil, {"nyare-funktion": False})
    funktioner.satt("bild", False)
    kvar = json.loads(_flaggfil.read_text(encoding="utf-8"))
    assert kvar["nyare-funktion"] is False and kvar["bild"] is False


# --- Skriva flaggor -----------------------------------------------------------

def test_stang_av_och_pa_igen(_flaggfil):
    assert funktioner.satt("bild", False)["ok"] is True
    assert funktioner.ar_pa("bild") is False
    assert funktioner.satt("bild", True)["ok"] is True
    assert funktioner.ar_pa("bild") is True


@pytest.mark.parametrize("fid", ["bygg", "hjalp"])
def test_alltid_pa_gar_inte_att_stanga(fid, _flaggfil):
    """Bygg är startsidan och Hjälp är samtyckesgrindens landningsplats — stängs de
    kan en administratör låsa ut hela organisationen."""
    svar = funktioner.satt(fid, False)
    assert svar["ok"] is False
    assert funktioner.ar_pa(fid) is True


def test_okant_id_avvisas(_flaggfil):
    """En felstavning ska säga ifrån, inte tyst skriva en flagga ingen läser."""
    assert funktioner.satt("bidl", False)["ok"] is False


# --- Grinden: en avstängd funktion nås inte på sin egen adress ----------------

def test_avstangd_sida_svarar_404_med_forklaring(_flaggfil):
    funktioner.satt("bild", False)
    svar = asyncio.run(sidor.bild_page(cf_access_authenticated_user_email=None,
                                       x_auth_request_email=None))
    assert svar.status_code == 404
    assert "avstängd" in svar.body.decode("utf-8")


def test_paslagen_sida_svarar_som_vanligt(_flaggfil):
    svar = asyncio.run(sidor.bild_page(cf_access_authenticated_user_email=None,
                                       x_auth_request_email=None))
    assert svar.status_code == 200
    assert "Skapa bild" in svar.body.decode("utf-8")


def test_avstangd_endpoint_bakom_sidan_svarar_ocksa_404(_flaggfil):
    """Bildskaparen i promptrutan anropar POST /images direkt, utan att gå via /bild.
    Grindas bara sidan är funktionen inte avstängd — bara gömd."""
    funktioner.satt("bild", False)
    with pytest.raises(HTTPException) as e:
        funktioner.krav_pa("bild")
    assert e.value.status_code == 404


def test_avstangd_chatt_stanger_strommen(_flaggfil):
    funktioner.satt("chatt", False)
    with pytest.raises(HTTPException) as e:
        asyncio.run(sidor.chatt_stream(sidor.ChattFraga(fraga="hej")))
    assert e.value.status_code == 404


def test_avstangd_sharepoint_stanger_fragan(_flaggfil):
    funktioner.satt("sharepoint", False)
    with pytest.raises(HTTPException) as e:
        asyncio.run(sidor.sharepoint_fraga(sidor.SharepointFraga(fraga="vad gäller?"),
                                           x_auth_request_access_token=None,
                                           cf_access_authenticated_user_email=None,
                                           x_auth_request_email=VANLIG))
    assert e.value.status_code == 404


def test_welcome_gar_alltid_att_na(_flaggfil):
    """Även om någon petar in hjalp:false för hand — samtyckesgrinden pekar hit."""
    _skriv(_flaggfil, {"hjalp": False})
    html = asyncio.run(sidor.welcome_page(cf_access_authenticated_user_email=None,
                                          x_auth_request_email=None))
    assert "Välkommen" in html


I_GRUPPEN = "medlem@exempelby.se"


@pytest.fixture()
def _i_motesgruppen(monkeypatch):
    from app import lyssnagrupp
    monkeypatch.setattr(lyssnagrupp, "_seed", lambda: {I_GRUPPEN})


def test_transcribe_stangs_forst_nar_BADA_transkriberingslagena_ar_av(_flaggfil, _i_motesgruppen):
    """/transcribe delas av /transkribering och /transkript. Stängs den när bara den
    ena är av tar en avstängd inspelningssida ned uppladdningen på den andra sidan."""
    fil = UploadFile(filename="anteckning.txt", file=io.BytesIO(b"hej"))
    funktioner.satt("transkript", False)
    # Bara den ena av: uppladdningen ska fortfarande fungera (ingen 404 från grinden).
    svar = asyncio.run(sidor.transcribe(file=fil, cf_access_authenticated_user_email=None,
                                 x_auth_request_email=I_GRUPPEN))
    assert svar["ok"] is True

    funktioner.satt("transkribering", False)
    with pytest.raises(HTTPException) as e:
        asyncio.run(sidor.transcribe(file=UploadFile(filename="a.txt", file=io.BytesIO(b"hej")),
                                     cf_access_authenticated_user_email=None,
                                     x_auth_request_email=I_GRUPPEN))
    assert e.value.status_code == 404


# --- Menyerna -----------------------------------------------------------------

def test_menyn_pa_de_serverrenderade_sidorna_filtreras(_flaggfil):
    from app.welcome import with_nav
    assert 'href="/bild"' in with_nav("<body></body>")
    funktioner.satt("bild", False)
    html = with_nav("<body></body>")
    assert 'href="/bild"' not in html
    assert 'href="/intranet"' in html   # resten står kvar


def test_bannern_och_serversidorna_talar_samma_id(_flaggfil):
    """De TVÅ menyerna får inte gå isär: forma-ui:s banner (Header.tsx) filtrerar på
    samma funktions-id som katalogen här. Ett id som bara finns på ena stället ger en
    länk som syns i bannern men inte på sidorna — svårt att felsöka, lätt att fånga."""
    import re
    header = os.path.join(
        os.path.dirname(__file__), "..", "..", "forma-ui", "src", "components", "Header.tsx"
    )
    if not os.path.exists(header):   # policy körs även utan forma-ui bredvid
        pytest.skip("forma-ui finns inte i den här utcheckningen")
    idn = set(re.findall(r"fid: '([a-z-]+)'", open(header, encoding="utf-8").read()))
    assert idn, "hittade inga fid: i Header.tsx — har filtreringen tagits bort?"
    okanda = idn - {f["id"] for f in funktioner.FUNKTIONER}
    assert not okanda, f"Header.tsx filtrerar på id som saknas i katalogen: {okanda}"


# --- Behörighet ---------------------------------------------------------------

def test_lista_ar_oppen_for_inloggade(_flaggfil):
    """Både SPA:n och de server-renderade sidorna måste kunna filtrera sin meny."""
    # Admin ser allt (superset i mötesgruppen) → hela katalogen.
    svar = asyncio.run(admin_rutt.funktioner_list(
        cf_access_authenticated_user_email=None, x_auth_request_email=None))
    assert {f["id"] for f in svar["funktioner"]} == {f["id"] for f in funktioner.FUNKTIONER}


def test_icke_admin_kan_inte_skriva_flaggorna(_flaggfil, _admins):
    with pytest.raises(HTTPException) as e:
        asyncio.run(admin_rutt.funktioner_satt(
            admin_rutt.FunktionBody(id="bild", pa=False),
            cf_access_authenticated_user_email=None, x_auth_request_email=VANLIG))
    assert e.value.status_code == 403
    assert funktioner.ar_pa("bild") is True   # och inget skrevs


def test_admin_kan_skriva_flaggorna(_flaggfil, _admins):
    svar = asyncio.run(admin_rutt.funktioner_satt(
        admin_rutt.FunktionBody(id="bild", pa=False),
        cf_access_authenticated_user_email=None, x_auth_request_email=ADMIN))
    assert svar["ok"] is True
    assert funktioner.ar_pa("bild") is False
