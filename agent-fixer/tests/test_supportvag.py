"""Supportens ärendeväg (2026-11-20): flera bilagor, ärendetyp, "gäller användare" och
supportkön. Kör utan worker (TestClient utan with-block startar inte startup-händelsen)."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("FIXER_DATA", tempfile.mkdtemp(prefix="fixer-test-"))
os.environ.setdefault("FIXER_WORKTREES_DIR", tempfile.mkdtemp(prefix="fixer-wt-"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import bilaga, main, runner  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
TEKNIKER, ANVANDARE, ANNAN = "tekniker@exempelby.se", "anna@exempelby.se", "bo@exempelby.se"
client = TestClient(main.app)


def h(mail):
    return {"X-Auth-Request-Email": mail}


@pytest.fixture(autouse=True)
def admins(monkeypatch):
    main._admin_cache.clear()
    monkeypatch.setattr(main, "_ar_admin", lambda e: e == TEKNIKER)
    while not main._jobs.empty():
        main._jobs.get_nowait()


def _skicka(mail, **form):
    filer = form.pop("filer", [])
    return client.post("/report", headers=h(mail), data=form,
                       files=[("bilagor", (n, io.BytesIO(b), t)) for n, b, t in filer])


def test_flera_bilagor_typ_och_galler_anvandare_sparas():
    r = _skicka(TEKNIKER, description="Knappen Bygg gör inget", typ="fel", for_email="Anna@Exempelby.se",
                filer=[("a.png", PNG, "image/png"), ("b.png", PNG, "image/png"), ("logg.txt", b"TypeError: x", "text/plain")])
    assert r.status_code == 200 and r.json()["bilagor"] == 3
    rid = r.json()["id"]
    con = main._db()
    rad = con.execute("SELECT * FROM reports WHERE id=?", (rid,)).fetchone()
    con.close()
    sokvagar = json.loads(rad["bilagor"])
    assert len(sokvagar) == 3 and all(os.path.isfile(p) for p in sokvagar)
    assert rad["typ"] == "fel" and rad["for_email"] == "anna@exempelby.se" and rad["user_email"] == TEKNIKER


def test_for_manga_bilagor_och_felaktig_adress_avvisas():
    sex = [(f"{i}.png", PNG, "image/png") for i in range(6)]
    assert _skicka(TEKNIKER, description="x", filer=sex).status_code == 422
    assert _skicka(TEKNIKER, description="x", for_email="inte en adress").status_code == 422
    # Okänd typ ignoreras (ingen ledtråd), ärendet tas ändå emot.
    assert _skicka(TEKNIKER, description="x", typ="hittepa").status_code == 200


def test_gammal_enkelbild_fungerar_som_forut():
    r = client.post("/report", headers=h(ANNAN), data={"description": "fel"},
                    files={"image": ("s.png", io.BytesIO(PNG), "image/png")})
    assert r.status_code == 200 and r.json()["bilagor"] == 1


def test_anvandaren_ser_arendet_supporten_lagt_in_at_hen():
    rid = _skicka(TEKNIKER, description="Åt Anna", typ="fraga", for_email=ANVANDARE).json()["id"]
    egna = client.get("/reports", headers=h(ANVANDARE)).json()
    assert rid in [x["id"] for x in egna["reports"]] and egna["kan_se_alla"] is False
    assert rid not in [x["id"] for x in client.get("/reports", headers=h(ANNAN)).json()["reports"]]


def test_supportkon_bara_for_admins():
    rid = _skicka(ANNAN, description="Bos ärende").json()["id"]
    # En vanlig användare kan inte se kön, även om hen ber om den.
    vanlig = client.get("/reports?alla=1", headers=h(ANVANDARE)).json()
    assert vanlig["alla"] is False and rid not in [x["id"] for x in vanlig["reports"]]
    kon = client.get("/reports?alla=1", headers=h(TEKNIKER)).json()
    rad = next(x for x in kon["reports"] if x["id"] == rid)
    assert kon["alla"] is True and kon["kan_se_alla"] is True and rad["user_email"] == ANNAN
    assert "bilagor" not in rad and "antal_bilagor" in rad   # sökvägar på servern lämnas inte ut


def test_ar_admin_ar_fail_closed(monkeypatch):
    monkeypatch.undo()                                     # den riktiga funktionen
    main._admin_cache.clear()
    monkeypatch.setenv("POLICY_URL", "http://127.0.0.1:9")  # ingen lyssnar
    assert main._ar_admin(TEKNIKER) is False
    assert main._ar_admin("") is False


def test_flera_bilagor_blir_text_och_bilder_till_ai(tmp_path):
    a, b, t = tmp_path / "a.png", tmp_path / "b.png", tmp_path / "logg.txt"
    a.write_bytes(PNG); b.write_bytes(PNG); t.write_text("TypeError: x is undefined", encoding="utf-8")
    ut = bilaga.forbered_flera([str(a), str(b), str(t)])
    assert len(ut.bilder()) == 2 and "Bilaga: logg.txt" in ut.text and "TypeError" in ut.text
    innehall = runner._build_user_content("beskrivning", ut.bild, ut.mime, ut.fler)
    assert [blk["type"] for blk in innehall][0] == "text" and len(innehall) == 3
    # En enda sökväg (som förut) och ingen bilaga alls.
    assert bilaga.forbered_flera(str(a)).bild and bilaga.forbered_flera(None).bilder() == []


def test_sidan_har_supportvagen():
    for bit in ('name="typ"', 'id="foremail"', 'multiple', 'id="allakon"', "reports?alla=1"):
        assert bit in main.PAGE, bit
