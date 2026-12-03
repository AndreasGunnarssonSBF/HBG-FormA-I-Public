"""Omvärldsbevakningen i chatten (Fas 2): verktyg, förslag och bekräftelseknappen.

Det viktigaste testet i filen är att INGENTING ändras förrän människan bekräftar — och
att bara hen kan bekräfta, bara en gång. Verktygen ska dessutom bara kopplas in i den
öppna delen. Inget test anropar en modell eller går ut på nätet.
"""
from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import bevakning, bevakning_tjanst as tj, bevakning_verktyg as bv, chatt, funktioner
from app.routers import pages

ANNA = "anna@exempelby.se"
BERTIL = "bertil@exempelby.se"


@pytest.fixture(autouse=True)
def miljo(tmp_path, monkeypatch):
    monkeypatch.setattr(bevakning.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "funktioner_path", "", raising=False)
    monkeypatch.setattr(tj, "is_admin", lambda e: False)
    tj._anrop.clear()
    bv._vantande.clear()


def ny_bevakning(agare=ANNA, namn="Välfärdsteknik") -> str:
    return tj.spara({"namn": namn, "fragor": ["Vad gör andra kommuner?"],
                     "kallval": [{"typ": "katalog", "id": "skr"},
                                 {"typ": "nyheter", "sok": "välfärdsteknik", "sprak": "sv"}]}, agare)["id"]


def verktygsanrop(namn: str, **args) -> dict:
    return {"content": "", "tool_calls": [{"id": "c1", "type": "function",
                                           "function": {"name": namn, "arguments": json.dumps(args)}}]}


# ---- Förslag genomförs bara med knappen -----------------------------------------------

def test_forslag_andrar_ingenting_forran_bekraftelse():
    pid = ny_bevakning()
    svar = iter([verktygsanrop("lagg_till_kalla", bevakning="välfärd", typ="katalog", katalog_id="voister"),
                 {"content": "Jag har lagt fram ett förslag — klicka Bekräfta."}])
    handelser = list(bv.samtal([{"role": "system", "content": "S"}, {"role": "user", "content": "lägg till Voister"}],
                               "formai-frontier", ANNA, chatta_fn=lambda m, msgs: next(svar)))
    assert [h["type"] for h in handelser] == ["verktyg", "bekrafta", "token"]
    forslag = handelser[1]
    assert "Voister" in forslag["text"] and "Välfärdsteknik" in forslag["text"]
    assert len(tj.hitta(pid)["kallval"]) == 2                       # INGET ändrat än

    with pytest.raises(tj.Nekad):
        bv.bekrafta(BERTIL, forslag["id"])                           # någon annans knapp
    ut = bv.bekrafta(ANNA, forslag["id"])
    assert ut["ok"] and {"typ": "katalog", "id": "voister"} in tj.hitta(pid)["kallval"]
    with pytest.raises(tj.Nekad):
        bv.bekrafta(ANNA, forslag["id"])                             # bara en gång


def test_avbrutet_forslag_forsvinner():
    ny_bevakning()
    res = bv.kor(ANNA, "andra_installning", {"bevakning": "Välfärdsteknik", "aktiv": False})
    bv.avbryt(ANNA, res["bekrafta"]["id"])
    with pytest.raises(tj.Nekad):
        bv.bekrafta(ANNA, res["bekrafta"]["id"])


def test_systemprompten_sager_att_andringar_kraver_knappen():
    sett = []
    list(bv.samtal([{"role": "system", "content": "S"}, {"role": "user", "content": "x"}], "m", ANNA,
                   chatta_fn=lambda m, msgs: sett.append(msgs[0]["content"]) or {"content": "ok"}))
    assert "genomför aldrig en ändring själv" in sett[0]


# ---- Verktygen ---------------------------------------------------------------------

def test_lista_visar_bara_mina():
    ny_bevakning(ANNA)
    ny_bevakning(BERTIL, "Bertils")
    namn = [b["namn"] for b in bv.kor(ANNA, "lista_bevakningar", {})["bevakningar"]]
    assert namn == ["Välfärdsteknik"]


def test_annans_bevakning_gar_inte_att_hitta():
    ny_bevakning(BERTIL, "Bertils")
    assert "Hittar ingen" in bv.kor(ANNA, "ta_bort_kalla", {"bevakning": "Bertils", "kalla": "SKR"})["fel"]


def test_systemprofil_andras_inte_fran_chatten(monkeypatch):
    monkeypatch.setattr(tj, "is_admin", lambda e: True)
    res = bv.kor(ANNA, "andra_installning", {"bevakning": "exempel_forskning", "aktiv": True})
    assert "systemprofil" in res["fel"]


def test_ta_bort_kalla_kraver_entydig_kalla():
    ny_bevakning()
    res = bv.kor(ANNA, "ta_bort_kalla", {"bevakning": "Välfärdsteknik", "kalla": "k"})    # passar båda
    assert "exakt en källa" in res["fel"] and "SKR" in res["fel"]
    ok = bv.kor(ANNA, "ta_bort_kalla", {"bevakning": "Välfärdsteknik", "kalla": "skr"})
    assert "SKR" in ok["bekrafta"]["text"]


def test_okand_katalogkalla_och_personuppgift_stoppas_direkt():
    ny_bevakning()
    assert "visa_kallkatalog" in bv.kor(ANNA, "lagg_till_kalla",
                                        {"bevakning": "Välfärdsteknik", "typ": "katalog", "katalog_id": "hittepa"})["fel"]
    res = bv.kor(ANNA, "andra_fragor", {"bevakning": "Välfärdsteknik", "fragor": ["Vad gör 19800101-1234?"]})
    assert "personuppgifter" in res["fel"]
    assert bv._vantande == {}                                        # inget förslag skapades


def test_troskel_klamras():
    ny_bevakning()
    res = bv.kor(ANNA, "andra_installning", {"bevakning": "Välfärdsteknik", "troskel": 5})
    assert "tröskel 40 %" in res["bekrafta"]["text"]


def test_skapa_bevakning_via_forslag():
    svar = json.dumps({"namn": "AI i skolan", "beskrivning": "rektor", "fragor": ["a?"],
                       "nyheter": [{"sok": "AI skola", "sprak": "sv"}], "katalog": [], "forskning": ""})
    res = bv.kor(ANNA, "skapa_bevakning", {"beskrivning": "Jag är rektor och vill följa AI i skolan"},
                 anropa=lambda *a: (svar, "stop"))
    assert "Skapa bevakningen 'AI i skolan'" in res["bekrafta"]["text"]
    assert tj.mina(ANNA) == []
    bv.bekrafta(ANNA, res["bekrafta"]["id"])
    assert [p["namn"] for p in tj.mina(ANNA)] == ["AI i skolan"]


def test_visa_traffar_bara_over_troskeln(miljo, tmp_path):
    pid = ny_bevakning()
    bevakning._skriv_json(str(tmp_path / "_bevakning" / pid / "logg" / f"{__import__('datetime').date.today()}.json"), {
        "troskel": 70, "poster": [], "bedomda": [{"titel": "Bra", "relevans": 90, "lank": "https://x/1"},
                                                 {"titel": "Svag", "relevans": 50, "lank": "https://x/2"}]})
    res = bv.kor(ANNA, "visa_traffar", {"bevakning": "välfärd"})
    assert [t["titel"] for t in res["traffar"]] == ["Bra"]


# ---- Chatten kopplar in verktygen bara i den öppna delen ---------------------------------

OPPEN = {"klass": "öppen", "tvingad_lokal": False}


def test_verktygen_bara_i_oppna_delen():
    fraga = "Visa träffarna i min bevakning"
    assert chatt.verktyg_galler(fraga, OPPEN, ANNA)
    assert not chatt.verktyg_galler(fraga, {"klass": "intern"}, ANNA)                      # internt läge
    assert not chatt.verktyg_galler(fraga, {"klass": "öppen", "tvingad_lokal": True}, ANNA)
    assert not chatt.verktyg_galler(fraga, OPPEN, None)                                    # ingen identitet
    assert not chatt.verktyg_galler("Skriv om den här texten", OPPEN, ANNA)                 # annan fråga
    funktioner.satt("bevakning", False)
    assert not chatt.verktyg_galler(fraga, OPPEN, ANNA)


def test_vanlig_fraga_stroms_som_forut(monkeypatch):
    monkeypatch.setattr(chatt.rag_answer, "_chat_stream", lambda m, model: iter(["Hej", "!"]))
    monkeypatch.setattr(bv, "samtal", lambda *a, **k: pytest.fail("verktygen ska inte användas"))
    ut = list(chatt.stream("Skriv en dikt", oppet_lage=True, epost=ANNA))
    assert [h["type"] for h in ut] == ["modell", "token", "token", "done"]


def test_bevakningsfraga_gar_via_verktygen(monkeypatch):
    monkeypatch.setattr(bv, "chatta", lambda m, msgs: {"content": "Du har inga bevakningar."})
    monkeypatch.setattr(chatt.rag_answer, "_chat_stream", lambda *a, **k: pytest.fail("ska inte strömma"))
    ut = list(chatt.stream("Vilka bevakningar har jag?", oppet_lage=True, epost=ANNA))
    assert [h["type"] for h in ut] == ["modell", "token", "done"]


def test_mcp_har_bara_lasverktyg():
    """En MCP-anropare bär ingen identitet — alltså inga verktyg som ändrar en bevakning."""
    import asyncio
    mcp_server = pytest.importorskip("app.mcp_server")
    namn = [n for n in dir(mcp_server) if n.startswith("omvarld_")]
    assert sorted(namn) == ["omvarld_kallkatalog", "omvarld_snabbrapport"]
    assert any(k["id"] == "skr" for k in asyncio.run(mcp_server.omvarld_kallkatalog()))
    svar = asyncio.run(mcp_server.omvarld_snabbrapport("vad skrivs om 19800101-1234", 30))
    assert svar["ok"] is False and "personuppgifter" in svar["reason"]


def test_bekrafta_endpoint(monkeypatch):
    app = FastAPI()
    app.include_router(pages.router)
    k = TestClient(app)
    ny_bevakning()
    res = bv.kor(ANNA, "andra_installning", {"bevakning": "Välfärdsteknik", "kadens": "veckovis"})
    tid = res["bekrafta"]["id"]
    assert k.post("/chatt/bekrafta", json={"id": tid}).status_code == 401
    assert k.post("/chatt/bekrafta", json={"id": tid}, headers={"X-Auth-Request-Email": BERTIL}).status_code == 403
    r = k.post("/chatt/bekrafta", json={"id": tid}, headers={"X-Auth-Request-Email": ANNA})
    assert r.status_code == 200 and r.json()["text"].startswith("Klart")
    assert tj.mina(ANNA)[0]["kadens"] == "veckovis"
