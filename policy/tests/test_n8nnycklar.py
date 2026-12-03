"""n8n-nyckel per användare.

Det här är riktiga autentiseringsuppgifter, inte en profilinställning. Testerna låser
de tre egenskaper som gör lagret försvarbart: nyckeln lämnar aldrig servern igen, ingen
kommer åt någon annans, och den som saknar egen nyckel faller tillbaka på plattformens
utan att märka något.
"""
from __future__ import annotations

import pytest

from app import flodesbygge as fb
from app import n8nnycklar

NYCKEL_A = "n8n_api_" + "a" * 40
NYCKEL_B = "n8n_api_" + "b" * 40
ANNA = "anna.berg@exempelby.se"
BOSSE = "bosse.ek@exempelby.se"


@pytest.fixture(autouse=True)
def egen_katalog(tmp_path, monkeypatch):
    """Eget lager per test — annars läcker nycklar mellan dem."""
    monkeypatch.setattr(n8nnycklar.settings, "projects_dir", str(tmp_path), raising=False)


# ---- Nyckeln lämnar aldrig servern igen -----------------------------------

def test_status_avslojar_aldrig_nyckeln():
    n8nnycklar.satt(ANNA, NYCKEL_A)
    s = n8nnycklar.status(ANNA)
    assert s["finns"] is True
    assert NYCKEL_A not in str(s), "hela nyckeln får aldrig ut ur lagret"
    assert s["svans"] == "…" + NYCKEL_A[-4:]


def test_satt_returnerar_inte_nyckeln():
    svar = n8nnycklar.satt(ANNA, NYCKEL_A)
    assert NYCKEL_A not in str(svar)


def test_hamta_ar_enda_vagen_till_vardet():
    """`hamta` finns för att kunna ANROPA n8n — den ska inte gå via någon endpoint."""
    n8nnycklar.satt(ANNA, NYCKEL_A)
    assert n8nnycklar.hamta(ANNA) == NYCKEL_A


# ---- Ingen kommer åt någon annans ----------------------------------------

def test_nycklar_ar_atskilda_per_person():
    n8nnycklar.satt(ANNA, NYCKEL_A)
    n8nnycklar.satt(BOSSE, NYCKEL_B)
    assert n8nnycklar.hamta(ANNA) == NYCKEL_A
    assert n8nnycklar.hamta(BOSSE) == NYCKEL_B


def test_okand_person_har_ingen_nyckel():
    n8nnycklar.satt(ANNA, NYCKEL_A)
    assert n8nnycklar.hamta("nagon.annan@exempelby.se") is None
    assert n8nnycklar.status("nagon.annan@exempelby.se") == {"finns": False}


def test_identiteten_normaliseras():
    """SSO kan ge adressen med versaler; nyckeln ska hittas ändå."""
    n8nnycklar.satt("Anna.Berg@Exempelby.se", NYCKEL_A)
    assert n8nnycklar.hamta(ANNA) == NYCKEL_A


# ---- Indata ---------------------------------------------------------------

def test_for_kort_nyckel_avvisas():
    """En kort sträng är nästan alltid ett klippfel — och ger annars ett obegripligt
    401 långt senare, när flödet ska importeras."""
    with pytest.raises(ValueError):
        n8nnycklar.satt(ANNA, "abc123")


def test_nyckel_utan_identitet_avvisas():
    with pytest.raises(ValueError):
        n8nnycklar.satt("", NYCKEL_A)


def test_ta_bort():
    n8nnycklar.satt(ANNA, NYCKEL_A)
    assert n8nnycklar.ta_bort(ANNA) is True
    assert n8nnycklar.hamta(ANNA) is None
    assert n8nnycklar.ta_bort(ANNA) is False       # idempotent


def test_agarlistan_innehaller_adresser_inte_nycklar():
    n8nnycklar.satt(ANNA, NYCKEL_A)
    n8nnycklar.satt(BOSSE, NYCKEL_B)
    lista = n8nnycklar.agare()
    assert lista == [ANNA, BOSSE]
    assert NYCKEL_A not in str(lista) and NYCKEL_B not in str(lista)


# ---- Fallback: den utan egen nyckel märker ingen skillnad -----------------

def test_egen_nyckel_vinner_over_plattformens(monkeypatch):
    monkeypatch.setenv("N8N_API_KEY", "plattformens-nyckel-som-ar-lang-nog")
    n8nnycklar.satt(ANNA, NYCKEL_A)
    assert fb.api_nyckel(ANNA) == NYCKEL_A


def test_utan_egen_nyckel_anvands_plattformens(monkeypatch):
    monkeypatch.setenv("N8N_API_KEY", "plattformens-nyckel-som-ar-lang-nog")
    assert fb.api_nyckel(BOSSE) == "plattformens-nyckel-som-ar-lang-nog"


def test_utan_nagon_nyckel_alls(monkeypatch):
    monkeypatch.delenv("N8N_API_KEY", raising=False)
    assert fb.api_nyckel(BOSSE) is None


def test_trasigt_lager_kraschar_inte(tmp_path, monkeypatch):
    """En trasig fil ska ge 'ingen nyckel', inte ett fel mitt i ett bygge."""
    monkeypatch.setattr(n8nnycklar.settings, "projects_dir", str(tmp_path), raising=False)
    (tmp_path / "_n8n_nycklar.json").write_text("{inte json", encoding="utf-8")
    assert n8nnycklar.hamta(ANNA) is None
    assert n8nnycklar.status(ANNA) == {"finns": False}
