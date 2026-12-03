"""Flödesbygget: prompt → n8n-flöde.

Tyngdpunkten ligger på VALIDERINGEN, inte på genereringen. Modellen kan skriva vad
som helst; det är validatorn och saneringen som avgör vad som når n8n. Ett flöde som
importeras aktivt, med en inbäddad nyckel eller med en egen SMTP-nod är skillnaden
mellan ett verktyg och ett hål — n8n når internet och kan skicka e-post.
"""
from __future__ import annotations

import pytest

from app import flodesbygge as fb


def _flode(**andringar) -> dict:
    bas = {
        "name": "Bevaka utlysningar",
        "nodes": [
            {"id": "n1", "name": "Schema", "type": "n8n-nodes-base.scheduleTrigger",
             "typeVersion": 1.2, "position": [0, 0], "parameters": {}},
            {"id": "n2", "name": "Hämta", "type": "n8n-nodes-base.httpRequest",
             "typeVersion": 4.2, "position": [200, 0],
             "parameters": {"url": "https://example.se/rss"}},
        ],
        "connections": {"Schema": {"main": [[{"node": "Hämta", "type": "main", "index": 0}]]}},
    }
    bas.update(andringar)
    return bas


# ---- Sanering: det som ska vara sant oavsett vad modellen skrev -------------

def test_aktivt_floede_stangs_av():
    """Hårda regeln. Ett genererat flöde får aldrig börja köra av sig självt."""
    ut = fb.sanera(_flode(active=True))
    assert ut["active"] is False


def test_namnet_far_plattformens_prefix():
    ut = fb.sanera(_flode())
    assert ut["name"].startswith(fb.NAMN_PREFIX)
    # Prefixet läggs inte på två gånger om modellen redan skrivit det.
    assert fb.sanera(ut)["name"] == ut["name"]


def test_id_och_statisk_data_tas_bort():
    """Modellen kan hitta på ett id som krockar med ett befintligt flöde, och
    staticData kan bära med sig innehåll från exemplet den härmat."""
    ut = fb.sanera(_flode(id="abc123", staticData={"sedda": ["x"]}, pinData={}))
    assert "id" not in ut and "staticData" not in ut and "pinData" not in ut


# ---- Validering: nodtyper ---------------------------------------------------

def test_tillatet_floede_slapps_igenom():
    assert fb.validera(fb.sanera(_flode())) == []


def test_okand_nodtyp_stoppas():
    f = _flode()
    f["nodes"].append({"id": "n3", "name": "Kör kommando",
                       "type": "n8n-nodes-base.executeCommand",
                       "typeVersion": 1, "position": [400, 0], "parameters": {}})
    fel = fb.validera(f)
    assert any("executeCommand" in f_ for f_ in fel)


@pytest.mark.parametrize("typ", [
    "n8n-nodes-base.emailSend",
    "n8n-nodes-base.gmail",
    "n8n-nodes-base.microsoftOutlook",
])
def test_egen_epostnod_stoppas(typ):
    """E-post ska gå via plattformens väg, som låser mottagardomänen och journalför.
    En egen e-postnod går förbi båda."""
    f = _flode()
    f["nodes"].append({"id": "n3", "name": "Mejla", "type": typ,
                       "typeVersion": 1, "position": [400, 0], "parameters": {}})
    fel = fb.validera(f)
    assert fel, f"{typ} borde ha stoppats"


# ---- Validering: hemligheter och mottagare ---------------------------------

def test_inbaddade_credentials_stoppas():
    f = _flode()
    f["nodes"][1]["credentials"] = {"httpBasicAuth": {"id": "1", "name": "x"}}
    assert any("autentiseringsuppgifter" in x for x in fb.validera(f))


def test_nyckel_i_klartext_stoppas():
    f = _flode()
    f["nodes"][1]["parameters"]["headers"] = {"Authorization": "Bearer sk-abcdefghijklmnopqrstuvwxyz"}
    assert any("API-nyckel" in x for x in fb.validera(f))


def test_miljovariabel_ar_ok():
    """Rätt sätt att hänvisa till en nyckel — den ska INTE stoppas."""
    f = _flode()
    f["nodes"][1]["parameters"]["headers"] = {
        "Authorization": "=Bearer {{ $env.FORMAI_GATEWAY_KEY }}"}
    assert fb.validera(f) == []


def test_mottagare_utanfor_staden_stoppas():
    f = _flode()
    f["nodes"].append({
        "id": "n3", "name": "Mejla", "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2, "position": [400, 0],
        "parameters": {"url": "http://policy:8000/notify/mejl",
                       "jsonBody": '={"till": "nagon@gmail.com", "amne": "x", "text": "y"}'},
    })
    assert any("gmail.com" in x for x in fb.validera(f))


def test_mottagare_i_staden_slapps_igenom():
    f = _flode()
    f["nodes"].append({
        "id": "n3", "name": "Mejla", "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2, "position": [400, 0],
        "parameters": {"url": "http://policy:8000/notify/mejl",
                       "jsonBody": '={"till": "alva@exempelby.se", "amne": "x", "text": "y"}'},
    })
    assert fb.validera(f) == []


# ---- Trasig indata ---------------------------------------------------------

@pytest.mark.parametrize("trasigt", [{}, {"nodes": []}, {"nodes": "inte en lista"}, []])
def test_trasigt_floede_ger_fel_inte_krasch(trasigt):
    fel = fb.validera(trasigt)
    assert fel and isinstance(fel, list)


# ---- JSON-utplock ur modellsvaret ------------------------------------------

def test_json_i_kodstaket_lases():
    svar = '```json\n{"name": "X", "nodes": [], "connections": {}}\n```'
    assert fb._plocka_json(svar)["name"] == "X"


def test_json_med_text_omkring_lases():
    svar = 'Här kommer flödet:\n{"name": "X", "nodes": [], "connections": {}}\nHoppas det duger!'
    assert fb._plocka_json(svar)["name"] == "X"


def test_svar_utan_json_ger_tydligt_fel():
    with pytest.raises(fb.Flodesfel):
        fb._plocka_json("Jag kan tyvärr inte hjälpa till med det.")


# ---- Import kräver nyckel --------------------------------------------------

def test_import_utan_nyckel_sager_var_man_fixar_den(monkeypatch, tmp_path):
    """Felet ska peka ut VAR man löser det — annars står man med ett byggt flöde och
    ett 'kunde inte importera' utan nästa steg."""
    from app import n8nnycklar
    monkeypatch.setattr(n8nnycklar.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.delenv("N8N_API_KEY", raising=False)
    with pytest.raises(fb.Flodesfel) as e:
        fb.importera(_flode())
    text = str(e.value)
    assert "Flödesbeställningar" in text, "ska peka på var man lägger in sin egen nyckel"
    assert "ladda ner" in text, "ska nämna reservvägen"
