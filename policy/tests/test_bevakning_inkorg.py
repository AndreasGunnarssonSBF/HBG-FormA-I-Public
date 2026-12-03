"""E-postinkorgen för nyhetsbrev (bevakning_inkorg.py, 2026-11-18).

Det som ska hålla: mottagningen är stängd utan nyckel (503) och kräver rätt nyckel; okänd
adress ger 404 (Workern studsar brevet); ett nyhetsbrev blir en post per artikel utan
avregistrering och sociala länkar; e-post och telefon maskas; ett bekräftelsebrev visar sina
länkar för ägaren men ger inga poster; motorn läser breven som en källa; gallring efter 60 dagar.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from email.message import EmailMessage

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import bevakning, bevakning_inkorg as bi, bevakning_tjanst as tj, funktioner
from app.routers import bevakning as router_mod

ANNA = "anna@exempelby.se"
NYCKEL = "x" * 48


@pytest.fixture(autouse=True)
def miljo(tmp_path, monkeypatch):
    for mod in (bevakning, funktioner):
        monkeypatch.setattr(mod.settings, "projects_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(funktioner.settings, "funktioner_path", "", raising=False)
    for mod in (tj, router_mod):
        monkeypatch.setattr(mod, "is_admin", lambda e: False)
    monkeypatch.setenv("INKORG_NYCKEL", NYCKEL)
    tj._anrop.clear()
    return tmp_path


def brev(html: str | None = None, amne: str = "Veckobrev från SKR", text: str | None = None) -> bytes:
    m = EmailMessage()
    m["From"] = "SKR Nyheter <nyheter@skr.se>"
    m["To"] = "x@inkorg.formai.example"
    m["Subject"] = amne
    m["Date"] = "Wed, 18 Nov 2026 07:00:00 +0100"
    m.set_content(text or "Textversion")
    if html is not None:
        m.add_alternative(html, subtype="html")
    return m.as_bytes()


NYHETSBREV = """<html><body>
<p><a href="https://skr.se/webbversion/123">Visa i webbläsaren</a></p>
<h2><a href="https://skr.se/nyheter/ai-i-hemtjansten">Ny vägledning om AI i hemtjänsten</a></h2>
<p>SKR har tagit fram stöd för kommuner. Kontakta anna.berg@skr.se eller 08-452 70 00.</p>
<h2>Digitala möten i äldreomsorgen ökar</h2><p>Allt fler använder video.</p>
<p><a href="https://skr.se/nyheter/digitala-moten">Läs mer</a></p>
<p><a href="https://www.linkedin.com/company/skr">Följ oss på LinkedIn i flödet</a></p>
<p><a href="https://skr.se/avregistrera?id=abc">Avregistrera dig från utskicket här</a></p>
</body></html>"""


def profil_med_inkorg():
    sp = tj.spara({"namn": "Nyhetsbrev", "fragor": ["Vad händer med AI i omsorgen?"],
                   "kallval": [{"typ": "katalog", "id": "skr"}]}, ANNA)
    r = tj.satt_inkorg(sp["id"], ANNA, True)
    return tj.hitta(sp["id"]), r["adress"]


def test_nyhetsbrev_blir_artiklar_utan_brus_och_utan_kontaktuppgifter():
    b = bi.tolka(brev(NYHETSBREV))
    titlar = [a["titel"] for a in b["artiklar"]]
    assert titlar == ["Ny vägledning om AI i hemtjänsten", "Digitala möten i äldreomsorgen ökar"]
    assert b["artiklar"][1]["lank"] == "https://skr.se/nyheter/digitala-moten"
    text = json.dumps(b, ensure_ascii=False)
    assert "anna.berg@skr.se" not in text and "452 70 00" not in text and "[e-post]" in text
    assert b["webbversion"] == "https://skr.se/webbversion/123" and not b["bekraftelse"]
    assert b["fran"] == "SKR Nyheter <nyheter@skr.se>"


def test_bara_textbrev_far_lankar():
    b = bi.tolka(brev(None, text="Nytt i veckan: Stor rapport om välfärdsteknik i kommunerna https://exempel.se/rapport-om-valfardsteknik"))
    assert b["artiklar"] and b["artiklar"][0]["lank"] == "https://exempel.se/rapport-om-valfardsteknik"


def test_bekraftelsebrev_visar_lankar_men_ger_inga_poster():
    b = bi.tolka(brev("<p>Klicka för att bekräfta: <a href='https://nyhetsbrev.se/confirm?t=1'>Bekräfta prenumerationen</a></p>",
                      amne="Bekräfta din prenumeration"))
    assert b["bekraftelse"] and b["artiklar"] == []
    assert b["lankar"][0]["url"] == "https://nyhetsbrev.se/confirm?t=1"


def test_adressen_skapas_en_gang_och_blir_en_kalla():
    p, adress = profil_med_inkorg()
    assert adress.endswith("@" + bi.INKORG_VARD) and adress.startswith("b-")
    assert tj.satt_inkorg(p["id"], ANNA, True)["adress"] == adress          # samma adress igen, ingen ny
    assert any(k["typ"] == "inkorg" for k in p["kallor"])
    # Ändras bevakningen i formuläret ligger adressen kvar.
    tj.spara({"namn": "Nyhetsbrev 2", "fragor": ["Vad?"], "kallval": [{"typ": "katalog", "id": "skr"}]}, ANNA, p["id"])
    assert tj.hitta(p["id"])["inkorg"] == adress.split("@")[0]
    assert tj.satt_inkorg(p["id"], ANNA, False)["adress"] == ""
    with pytest.raises(tj.Nekad):
        tj.satt_inkorg(p["id"], "bertil@exempelby.se", True)


def test_motorn_laser_breven_som_poster(miljo):
    p, adress = profil_med_inkorg()
    nu = datetime(2026, 11, 18, 6, 0, tzinfo=timezone.utc)
    bi.ta_emot(brev(NYHETSBREV), adress, nu=nu)
    bi.ta_emot(brev("<p>Bara text utan länkar till artiklar här.</p>", amne="Veckobrev"), adress, nu=nu)
    k = next(k for k in p["kallor"] if k["typ"] == "inkorg")
    res = bevakning.hamta_kalla(k, date(2026, 11, 18), lambda u: pytest.fail("inget nät"), {})
    titlar = [x["titel"] for x in res["poster"]]
    assert "Ny vägledning om AI i hemtjänsten" in titlar and "Veckobrev (2026-11-18)" in titlar
    assert all(x["kalla_namn"] == "SKR Nyheter" for x in res["poster"])
    rap = bevakning.kor_profil(p, date(2026, 11, 18), hamta=lambda u: (200, "<rss></rss>"),
                               anropa=lambda *a: ("[]", "stop"), torr=True)
    assert rap["nya"] >= 3


def test_gallring_efter_60_dagar(miljo):
    p, adress = profil_med_inkorg()
    bi.ta_emot(brev(NYHETSBREV), adress, nu=datetime(2026, 8, 1, tzinfo=timezone.utc))
    bi.ta_emot(brev(NYHETSBREV), adress, nu=datetime(2026, 11, 18, tzinfo=timezone.utc))
    assert [b["mottaget"][:10] for b in bi.lista(p["id"])] == ["2026-11-18"]


# ---- Mottagningen (Workern) ---------------------------------------------------------------

@pytest.fixture()
def klient():
    app = FastAPI()
    app.include_router(router_mod.router)
    return TestClient(app)


def post(k, raw, till, nyckel=NYCKEL):
    return k.post("/inkorg/bevakning", content=raw, headers={"Content-Type": "message/rfc822", "X-Till": till,
                                                             **({"X-Inkorg-Nyckel": nyckel} if nyckel else {})})


def test_mottagning_kraver_nyckel_och_kand_adress(klient, monkeypatch):
    p, adress = profil_med_inkorg()
    assert post(klient, brev(NYHETSBREV), adress, nyckel=None).status_code == 401
    assert post(klient, brev(NYHETSBREV), adress, nyckel="fel").status_code == 401
    assert post(klient, brev(NYHETSBREV), "b-0000000000000000@" + bi.INKORG_VARD).status_code == 404
    assert post(klient, brev(NYHETSBREV), adress.replace(bi.INKORG_VARD, "annan.se")).status_code == 404
    r = post(klient, brev(NYHETSBREV), adress.upper())
    assert r.status_code == 200 and r.json()["artiklar"] == 2
    monkeypatch.setenv("INKORG_NYCKEL", "")
    assert post(klient, brev(NYHETSBREV), adress).status_code == 503          # tom nyckel = avstängt


def test_sidans_api_for_inkorgen(klient):
    sp = tj.spara({"namn": "Brev", "fragor": ["Vad?"], "kallval": [{"typ": "katalog", "id": "skr"}]}, ANNA)
    h = {"X-Auth-Request-Email": ANNA}
    assert klient.get(f"/bevakning/api/profiler/{sp['id']}/inkorg", headers=h).json() == {"adress": "", "brev": []}
    adress = klient.post(f"/bevakning/api/profiler/{sp['id']}/inkorg", headers=h).json()["adress"]
    post(klient, brev("<p><a href='https://x.se/c'>Bekräfta prenumerationen</a></p>", amne="Please confirm"), adress)
    d = klient.get(f"/bevakning/api/profiler/{sp['id']}/inkorg", headers=h).json()
    assert d["adress"] == adress and d["brev"][0]["bekraftelse"] and d["brev"][0]["lankar"]
    assert klient.get(f"/bevakning/api/profiler/{sp['id']}/inkorg", headers={"X-Auth-Request-Email": "x@exempelby.se"}).status_code == 403
