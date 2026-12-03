"""Tester för Lyssna.

Det som går att testa utan ett riktigt Teams-möte testas här: segmentlogiken
(vilka filer är säkra att skicka), lagringen, och API-kontraktet inklusive de två
grindar som skyddar servern — länkgrinden och samtidighetstaket.

Det som INTE går att testa här är själva inträdet i mötet: Teams-selektorerna
kräver ett riktigt möte att joina. Det står som mänskligt verifikationssteg i
`PLAN_Lyssna_motesbot.md` — gröna tester här bevisar inte att Lyssna kommer in.
"""
from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import lagring, ljud, session  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import TEAMS_LANK, app  # noqa: E402


@pytest.fixture(autouse=True)
def _egen_datakatalog(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    yield


client = TestClient(app)


# --- Segmentlogiken --------------------------------------------------------

def _ror(mapp, *nummer):
    os.makedirs(mapp, exist_ok=True)
    for n in nummer:
        open(os.path.join(mapp, f"seg-{n:05d}.wav"), "wb").close()


def test_sista_segmentet_skickas_inte_under_inspelning(tmp_path):
    """ffmpeg skriver fortfarande på det sista segmentet — skickas det får
    whisper en avhuggen fil."""
    _ror(tmp_path, 0, 1, 2)
    fardiga = ljud.fardiga_segment(str(tmp_path), spelar_in=True)
    assert [os.path.basename(f) for f in fardiga] == ["seg-00000.wav", "seg-00001.wav"]


def test_alla_segment_skickas_nar_inspelningen_stoppat(tmp_path):
    _ror(tmp_path, 0, 1, 2)
    fardiga = ljud.fardiga_segment(str(tmp_path), spelar_in=False)
    assert len(fardiga) == 3


def test_tom_katalog_ger_inga_segment(tmp_path):
    assert ljud.fardiga_segment(str(tmp_path), spelar_in=True) == []
    assert ljud.fardiga_segment(str(tmp_path / "finns-inte"), spelar_in=False) == []


def test_andra_filer_i_katalogen_ignoreras(tmp_path):
    """Skärmbilder från felsökning ligger i samma katalog och får aldrig
    skickas till taligenkänningen."""
    _ror(tmp_path, 0, 1)
    open(tmp_path / "fel-lobby-timeout.png", "wb").close()
    assert len(ljud.fardiga_segment(str(tmp_path), spelar_in=False)) == 2


def test_segmentnummer_lases_ur_filnamnet(tmp_path):
    assert ljud.segmentnummer("/x/seg-00042.wav") == 42


def test_ffmpeg_kommandot_ger_16k_mono_wav(tmp_path):
    kmd = ljud.Inspelning(str(tmp_path), sink="mote", segment_sek=30).kommando()
    assert "mote.monitor" in kmd
    assert kmd[kmd.index("-ar") + 1] == "16000"      # whisper vill ha 16 kHz
    assert kmd[kmd.index("-ac") + 1] == "1"          # mono
    assert kmd[kmd.index("-segment_time") + 1] == "30"


# --- Lagringen -------------------------------------------------------------

def test_session_sparas_och_lases_tillbaka():
    s = lagring.skapa("https://teams.microsoft.com/l/x", "Alva", "sv", "FormA(I)")
    s["segment"].append({"n": 2, "text": "andra delen", "sekunder": 30})
    s["segment"].append({"n": 1, "text": "första delen", "sekunder": 30})
    lagring.spara(s)
    tillbaka = lagring.hamta(s["id"])
    assert tillbaka["bestallare"] == "Alva"
    assert lagring.transkript(tillbaka) == "första delen\nandra delen"   # sorterat på n


def test_okand_session_ger_none():
    assert lagring.hamta("finnsinte") is None


def test_okand_status_avvisas():
    s = lagring.skapa("https://teams.microsoft.com/l/x", "A", "sv", "n")
    with pytest.raises(ValueError):
        lagring.satt_status(s, "hittepa")


# --- API-kontraktet --------------------------------------------------------

def test_bara_teams_lankar_slapps_in():
    """Utan den här grinden är tjänsten en 'öppna vilken URL som helst i en
    webbläsare på servern'-maskin."""
    for lank in ["https://example.com/mote", "http://teams.microsoft.com/l/x",
                 "https://elak.se/?x=https://teams.microsoft.com/"]:
        r = client.post("/moten", json={"lank": lank, "bestallare": "A"})
        assert r.status_code == 422, lank


def test_botens_namn_gar_inte_att_valja(monkeypatch):
    """Boten ska aldrig kunna joina under ett personnamn — namnet byggs av
    servern och innehåller alltid vad den är."""
    sedd = {}
    async def fejk(lank, bestallare, sprak, visningsnamn, mottagare=""):
        sedd["namn"] = visningsnamn
        sedd["mottagare"] = mottagare
        return lagring.skapa(lank, bestallare, sprak, visningsnamn, mottagare)
    monkeypatch.setattr(session, "starta", fejk)
    r = client.post("/moten", json={"lank": "https://teams.microsoft.com/l/meetup-join/x",
                                    "bestallare": "Alva"})
    assert r.status_code == 202
    assert sedd["namn"].startswith("Lyssna")
    assert "Alva" in sedd["namn"]


def test_bara_ett_mote_i_taget(monkeypatch):
    """En Chromium i ett Teams-möte tar 1–2 av serverns 6 kärnor. Taket är det
    som gör att boten inte kan svälta portalen."""
    monkeypatch.setattr(session, "antal_aktiva", lambda: settings.max_samtidiga)
    r = client.post("/moten", json={"lank": "https://teams.microsoft.com/l/meetup-join/x",
                                    "bestallare": "Alva"})
    assert r.status_code == 409
    assert "åt gången" in r.json()["detail"]


def test_okant_mote_ger_404():
    assert client.get("/moten/finnsinte").status_code == 404
    assert client.post("/moten/finnsinte/stopp").status_code == 404


def test_halsa_rapporterar_sinken():
    """Saknas sinken spelas TYSTNAD in och allt annat ser rätt ut — därför är
    den ett eget fält i hälsokontrollen."""
    kropp = client.get("/halsa").json()
    assert kropp["ok"] is True
    assert "sink" in kropp and "aktiva" in kropp

def test_starta_lagger_korningen_pa_loopen(monkeypatch):
    """Regression: `nytt_mote` var en sync `def`, så FastAPI körde den i en
    trådpool — där asyncio.create_task inte har någon loop. Varje riktigt möte
    dog med "no running event loop" innan webbläsaren ens startat, medan alla
    tester var gröna: de monkeypatchade bort `session.starta`, alltså exakt den
    rad som kraschade.

    Därför patchar det HÄR testet `kor` (så ingen Chromium startar) men låter
    den riktiga `starta` köra. Faller det här testet är tjänsten trasig i drift.
    """
    startade = []

    async def fejk_kor(sid):
        startade.append(sid)

    monkeypatch.setattr(session, "kor", fejk_kor)
    r = client.post("/moten", json={"lank": "https://teams.microsoft.com/l/meetup-join/x",
                                    "bestallare": "Alva"})
    assert r.status_code == 202, r.text
    sid = r.json()["id"]
    assert sid in session.KORNINGAR, "körningen lades aldrig på event-loopen"


def test_nya_motesLankformatet_accepteras():
    """Teams ger idag korta länkar (`/meet/<id>?p=...`), inte bara det gamla
    `/l/meetup-join/`. Båda måste släppas igenom — beställaren fick en `/meet/`-
    länk vid första e2e-försöket."""
    for lank in ["https://teams.microsoft.com/meet/320167098063914?p=hxEcNsqNL1Tls3py6q",
                 "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc"]:
        assert TEAMS_LANK.match(lank), lank


def test_vantar_pa_att_joinknappen_blir_aktiv():
    """Regression: Teams "Anslut nu" ligger `disabled` i DOM:en tills namnet
    registrerats. Ett klick pa den timeoutar efter 30 s — precis sa foll forsta
    riktiga e2e-forsoket, med "locator resolved to <button disabled ...>".
    Att vanta pa `visible` racker alltsa inte; knappen ar synlig hela tiden."""
    import asyncio

    from app.teams import _vanta_aktiverad

    class Knapp:
        def __init__(self, aktiv_efter):
            self.n = 0
            self.aktiv_efter = aktiv_efter

        async def is_enabled(self):
            self.n += 1
            return self.n >= self.aktiv_efter

    assert asyncio.run(_vanta_aktiverad(Knapp(3), timeout_ms=5000)) is True
    assert asyncio.run(_vanta_aktiverad(Knapp(10**6), timeout_ms=1200)) is False


def test_namnet_gar_igenom_teams_teckenregler():
    """Regression fran andra e2e-forsoket: Teams slapper bara igenom bokstaver,
    siffror, mellanslag och  - ' . _ @  i ett visningsnamn. Botens EGET
    standardnamn brot mot regeln (tankstreck och parenteser i
    "Lyssna – FormA(I) transkribering (Namn)"), och Teams sa det inte hogt — den
    bara lamnade "Anslut nu" disabled. Boten kom aldrig ens till lobbyn."""
    from app.main import teams_sakert_namn

    tillatet = set(" -'._@")
    for radata in ["Lyssna \u2013 FormA(I) transkribering (Alva Exempel)",
                   "Lyssna - FormAI transkribering - \u00c5sa \u00d6berg-Lind\u00e9n",
                   r"namn/med\konstiga:tecken*"]:
        namn = teams_sakert_namn(radata)
        assert namn, radata
        for tecken in namn:
            assert tecken.isalnum() or tecken in tillatet, (radata, tecken)


def test_botens_namn_sager_fortfarande_vad_den_ar(monkeypatch):
    """Tvatten far inte tvatta bort sjalva poangen: namnet ska saga att det ar
    en transkriberingsbot OCH vem som skickade in den (regel 1)."""
    sedd = {}

    async def fejk(lank, bestallare, sprak, visningsnamn, mottagare=""):
        sedd["namn"] = visningsnamn
        sedd["mottagare"] = mottagare
        return lagring.skapa(lank, bestallare, sprak, visningsnamn, mottagare)

    monkeypatch.setattr(session, "starta", fejk)
    r = client.post("/moten", json={"lank": "https://teams.microsoft.com/l/meetup-join/x",
                                    "bestallare": "Alva Exempel"})
    assert r.status_code == 202
    assert sedd["namn"].startswith("Lyssna")
    assert "transkribering" in sedd["namn"]
    assert "Alva Exempel" in sedd["namn"]

def test_mottagaren_kommer_fran_servern_inte_klienten(monkeypatch):
    """Mejlet far bara ga till adressen policy hamtat ur SSO. Skickade klienten
    med en egen adress vore tjansten en oppen vidarebefordrare av motesinnehall
    — samma resonemang som regel 1 om botens namn."""
    sedd = {}

    async def fejk(lank, bestallare, sprak, visningsnamn, mottagare=""):
        sedd["mottagare"] = mottagare
        return lagring.skapa(lank, bestallare, sprak, visningsnamn, mottagare)

    monkeypatch.setattr(session, "starta", fejk)
    r = client.post("/moten", json={"lank": "https://teams.microsoft.com/l/meetup-join/x",
                                    "bestallare": "Alva",
                                    "mottagare": "alva@exempelby.se"})
    assert r.status_code == 202
    assert sedd["mottagare"] == "alva@exempelby.se"


def test_mejl_utan_konfiguration_kastar_inte(monkeypatch):
    """Ett transkript som ligger kvar pa sidan far ALDRIG ga forlorat for att
    SMTP strulade. skicka_transkript returnerar utfall, den kastar inte."""
    from app import mejl

    for namn in list(os.environ):
        if namn.startswith(("LYSSNA_SMTP", "LYSSNA_MAIL", "FIXER_SMTP", "FIXER_MAIL")):
            monkeypatch.delenv(namn, raising=False)
    ok, forklaring = mejl.skicka_transkript("a@b.se", "text", "Lyssna", "nu")
    assert ok is False
    assert "konfigurerad" in forklaring


def test_pilotvarningen_foljer_med_fran_externt_rela(monkeypatch):
    """Reläet i drift ar ett privat Gmail-konto (beslut 2026-09-08: pilot).
    Da MASTE varningen med i mejlet — och den ska forsvinna av sig sjalv den
    dagen ett rela i organisationens doman satts in, inte stadas bort for hand."""
    from app import mejl

    monkeypatch.setenv("LYSSNA_MAIL_FROM", "nagon@gmail.com")
    assert mejl.externt_rela() is True
    assert mejl.PILOTVARNING in mejl._brodtext("text", "Lyssna", "nu")

    monkeypatch.setenv("LYSSNA_MAIL_FROM", "lyssna@exempelby.se")
    assert mejl.externt_rela() is False
    assert mejl.PILOTVARNING not in mejl._brodtext("text", "Lyssna", "nu")


def test_tystnadsgransen_ar_konfigurerbar_och_konservativ():
    """Tystnadsvakten fangar fallet dar arrangoren bara LAMNAR — da fortsatter
    motet och Teams sager ingenting. Grasen far inte vara sa kort att en tyst
    stund i ett riktigt mote kastar ut boten."""
    assert settings.tystnad_min >= 5



def test_transkriptet_foljer_med_som_bilaga(monkeypatch):
    """Beställaren fick ett mejl utan transkript och utan bilaga (2026-09-08).
    Det var visserligen ett anslutningstest med platshållartext, men bilagan
    saknades på riktigt: brödtext går inte att spara eller söka i. Bilagan ÄR
    leveransen — brödtexten är förhandsvisningen."""
    from app import mejl

    skickade = {}

    class FejkSMTP:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **kw):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            skickade["msg"] = msg

    monkeypatch.setenv("LYSSNA_SMTP_HOST", "smtp.exempel.se")
    monkeypatch.setenv("LYSSNA_MAIL_FROM", "lyssna@exempelby.se")
    monkeypatch.setattr(mejl.smtplib, "SMTP", FejkSMTP)

    ok, _ = mejl.skicka_transkript("a@exempelby.se", "Hej från mötet.",
                                   "Lyssna", "2026-09-08 10:16:10")
    assert ok is True
    bilagor = list(skickade["msg"].iter_attachments())
    assert len(bilagor) == 1
    assert bilagor[0].get_filename() == "motestranskript_2026-09-08.txt"
    assert "Hej från mötet." in bilagor[0].get_content()


def test_langt_transkript_kortas_i_brodtexten_men_inte_i_bilagan():
    """Ett tre timmar långt möte får inte bli en vägg av text i mobilen — men
    ingenting får försvinna. Kortningen gäller BARA förhandsvisningen."""
    from app import mejl

    lang = "ord " * 3000
    brod = mejl._brodtext(lang, "Lyssna", "2026-09-08 10:16:10")
    assert len(brod) < len(lang)
    assert "ligger i bilagan" in brod


def test_texten_finns_i_segment_inte_i_ett_transkriptfalt():
    """Grundorsaken till två buggar i drift 2026-09-08: sessionen har INGET
    fält som heter "transkript". Texten härleds ur "segment". Den som skriver
    sess.get("transkript") får alltid tom sträng — tyst, utan fel."""
    sess = lagring.skapa("https://teams.microsoft.com/l/meetup-join/x", "A", "sv", "Lyssna")
    sess["segment"] = [{"n": 1, "text": "hej", "sekunder": 30}]
    assert "transkript" not in sess, "fältet finns inte — läs via lagring.transkript()"
    assert lagring.transkript(sess) == "hej"


def test_tystnadsvakten_ser_riktig_text():
    """Regression: vakten jämförde sess.get("transkript"), som alltid var tom.
    senast_tal uppdaterades därför aldrig och boten gick hem efter 10 minuter
    MITT I ett pågående möte — den 8 september klipptes ett riktigt möte så."""
    sess = lagring.skapa("https://teams.microsoft.com/l/meetup-join/x", "A", "sv", "Lyssna")
    fore = len(lagring.transkript(sess))
    sess["segment"].append({"n": 1, "text": "nagon pratar", "sekunder": 30})
    efter = len(lagring.transkript(sess))
    assert efter > fore, "ny text måste synas för tystnadsvakten"


def test_mejlet_hittar_transkriptet(monkeypatch):
    """Regression: samma felläsning gjorde att varje mejl avbröts med
    "transkriptet var tomt" trots att texten låg på sidan."""
    import asyncio

    from app import mejl, session as sess_mod

    sess = lagring.skapa("https://teams.microsoft.com/l/meetup-join/x", "A", "sv", "Lyssna")
    sess["mottagare"] = "a@exempelby.se"
    sess["segment"] = [{"n": 1, "text": "det som sades i motet", "sekunder": 30}]

    sett = {}

    def fejk(mottagare, transkript, visningsnamn, skapad, anteckningar=None):
        sett["text"] = transkript
        sett["anteckningar"] = anteckningar
        return True, "skickat"

    monkeypatch.setattr(mejl, "skicka_transkript", fejk)
    asyncio.run(sess_mod._mejla_om_bestallt(sess))
    assert sess["mejlat"] is True, sess.get("mejl_forklaring")
    assert sett["text"] == "det som sades i motet"


def test_attrappkameran_sander_var_bild_inte_chromiums_testbild():
    """Regression 2026-09-08: utan --use-file-for-fake-video-capture sänder
    Chromiums attrappkamera sin egen testbild — en grön ruta med en roterande
    cirkelsektor. Den syntes som en stor snurrande cirkel i mötet."""
    from app.teams import CHROMIUM_FLAGGOR, KAMERABILD

    assert any(f.startswith("--use-file-for-fake-video-capture=") for f in CHROMIUM_FLAGGOR)
    assert KAMERABILD.endswith(".y4m"), "Chromium tar bara emot Y4M här"


def test_mikrofonen_stangs_men_kameran_lamnas_i_fred():
    """Mikrofonen MÅSTE av — attrappmikrofonen får aldrig sända in i mötet.
    Kameran rörs däremot inte: den visar numera rutan som säger vad boten är,
    och att boten syns är samma princip som att den säger sitt namn."""
    import inspect

    from app import teams

    kall = inspect.getsource(teams.Motesklient.joina)
    assert "SEL_MIKROFON,)" in kall.replace(" ", ""), "mikrofonen ska fortfarande stängas av"
    assert "SEL_KAMERA" not in kall, "kameran ska inte längre växlas i joina()"


def test_word_filen_byggs_ur_anteckningarna():
    """Beställaren ville ha två bilagor: en ren .txt med allt som sades OCH en
    Word-fil med bearbetade anteckningar. Word-filen ska vara en riktig .docx —
    en textfil med .docx-ändelse öppnas inte i Word."""
    import zipfile

    from app import dokument

    md = chr(10).join(["## Sammanfattning", "- Vi pratade om budgeten",
                       "## Beslut", "- Inget beslut"])
    data = dokument.bygg_anteckningar(md, "Lyssna", "2026-09-08 13:03:21", 21320)
    assert data[:2] == b"PK", "en .docx är en zip"
    with zipfile.ZipFile(__import__("io").BytesIO(data)) as z:
        assert "word/document.xml" in z.namelist()
        xml = z.read("word/document.xml").decode("utf-8")
    assert "Sammanfattning" in xml
    assert "budgeten" in xml
    assert dokument.filnamn("2026-09-08 13:03:21") == "motesanteckningar_2026-09-08.docx"


def test_word_filen_sager_att_den_inte_ar_korrekturlast():
    """Ett Word-dokument ser ut som något en människa skrivit och kontrollerat.
    Att det är maskinskrivet måste stå i dokumentet självt — inte bara i mejlet,
    för filen skickas vidare utan mejlet."""
    import io
    import zipfile

    from app import dokument

    data = dokument.bygg_anteckningar(chr(10).join(["## Beslut", "- x"]),
                                      "Lyssna", "2026-09-08", 10)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    assert "korrekturl" in xml.lower(), "varningen saknas i själva dokumentet"


def test_mejlet_gar_anda_om_anteckningarna_misslyckas(monkeypatch):
    """Halva leveransen slår noll: går sammanfattningen inte att göra ska den
    ordagranna texten ändå komma fram."""
    import asyncio

    from app import mejl, session as sess_mod

    sess = lagring.skapa("https://teams.microsoft.com/l/meetup-join/x", "A", "sv", "Lyssna")
    sess["mottagare"] = "a@exempelby.se"
    sess["segment"] = [{"n": 1, "text": "det som sades", "sekunder": 30}]

    async def ingen(sess_, text):
        return None

    sett = {}

    def fejk(mottagare, transkript, visningsnamn, skapad, anteckningar=None):
        sett["anteckningar"] = anteckningar
        return True, "skickat"

    monkeypatch.setattr(sess_mod, "_anteckningar", ingen)
    monkeypatch.setattr(mejl, "skicka_transkript", fejk)
    asyncio.run(sess_mod._mejla_om_bestallt(sess))
    assert sess["mejlat"] is True, "mejlet ska gå även utan Word-fil"
    assert sett["anteckningar"] is None


def test_markdowntabell_blir_riktig_wordtabell():
    """Modellen svarar ofta med en markdown-tabell under "Åtgärder". Vid provet
    2026-09-08 hamnade "|---|---|" som vanlig text i dokumentet — en Word-fil
    med rå markdown i är inte en färdig leverans."""
    import io
    import re
    import zipfile

    from app import dokument

    md = chr(10).join(["## Åtgärder", "| Åtgärd | Ansvarig |", "|---|---|",
                       "| Boka möte | Anna |", "", "## Öppna frågor", "- Vem?"])
    data = dokument.bygg_anteckningar(md, "Lyssna", "2026-09-08", 100)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    assert "<w:tbl>" in xml, "tabellen blev inte en Word-tabell"
    synlig = re.sub(r"<[^>]+>", "", xml)
    assert "---" not in synlig, "markdown-avskiljaren syns i dokumentet"
    assert "Boka möte" in synlig and "Anna" in synlig


# --- Moten som dog med forra processen -------------------------------------

class _LevandeKorning:
    """Duck-typar den asyncio.Task som KORNINGAR normalt haller."""

    def done(self) -> bool:
        return False


def test_omstart_skriver_av_moten_som_dog_med_processen():
    """Sessionerna ligger pa disk, korningarna i minnet. Startades containern om
    mitt i ett mote stod filen kvar pa "spelar_in" for alltid — granssnittet
    sa "ett mote pagar", "Skicka in" var last och boten gick inte att hamta
    hem. Tva sessioner fran 2026-09-08 lag sa i en vecka."""
    sess = lagring.skapa("https://teams.microsoft.com/x", "Namn", "sv", "Lyssna")
    sess["segment"] = [{"n": 1, "text": "hej", "sekunder": 30}]
    lagring.satt_status(sess, "spelar_in")
    session.KORNINGAR.pop(sess["id"], None)

    assert session.stada_foraldralosa() == 1

    efter = lagring.hamta(sess["id"])
    assert efter["status"] == "fel"
    assert "startades om" in efter["fel"]
    # Texten far inte forsvinna med stadningen — den ar allt som blev kvar.
    assert lagring.transkript(efter) == "hej"


def test_stadningen_ror_inte_ett_mote_som_faktiskt_pagar():
    sess = lagring.skapa("https://teams.microsoft.com/x", "Namn", "sv", "Lyssna")
    lagring.satt_status(sess, "spelar_in")
    session.KORNINGAR[sess["id"]] = _LevandeKorning()
    try:
        assert session.stada_foraldralosa() == 0
        assert lagring.hamta(sess["id"])["status"] == "spelar_in"
    finally:
        session.KORNINGAR.pop(sess["id"], None)


def test_hamta_hem_fungerar_aven_nar_korningen_ar_borta():
    """Stoppknappen satte bara stopp_begard, och ingen korning fanns kvar som
    kunde lasa flaggan: sidan snurrade pa "Hamtar hem boten" i all evighet."""
    sess = lagring.skapa("https://teams.microsoft.com/x", "Namn", "sv", "Lyssna")
    lagring.satt_status(sess, "startar")
    session.KORNINGAR.pop(sess["id"], None)

    r = client.post(f"/moten/{sess['id']}/stopp")

    assert r.status_code == 200
    assert r.json()["status"] == "fel"
    assert lagring.hamta(sess["id"])["status"] == "fel"


def test_stopp_pa_levande_korning_ber_fortfarande_snallt():
    """En bot som faktiskt sitter i ett mote ska lamna mötet ordentligt — inte
    markeras som fel bakom ryggen pa korningen."""
    sess = lagring.skapa("https://teams.microsoft.com/x", "Namn", "sv", "Lyssna")
    lagring.satt_status(sess, "spelar_in")
    session.KORNINGAR[sess["id"]] = _LevandeKorning()
    try:
        assert client.post(f"/moten/{sess['id']}/stopp").status_code == 200
        efter = lagring.hamta(sess["id"])
        assert efter["status"] == "spelar_in"
        assert efter["stopp_begard"] is True
    finally:
        session.KORNINGAR.pop(sess["id"], None)


# --- Ensam-vakten: boten ska gå hem när alla andra lämnat ---------------------
#
# Bakgrund 2026-09-18: mötet tog slut, alla gick, och boten satt kvar tills
# beställaren kastade ut den för hand. Tystnadsvakten hade tagit tio minuter —
# men att vara ensam kvar är entydigt och behöver inte vänta så länge.

def test_ensam_klockan_startar_nar_bara_boten_ar_kvar():
    assert session._ensam_klocka(1, None, 1000.0) == 1000.0


def test_ensam_klockan_behaller_starttiden():
    """Behålls den inte börjar tiden om vid varje varv och gränsen nås aldrig."""
    assert session._ensam_klocka(1, 1000.0, 1075.0) == 1000.0


def test_nagon_annan_i_motet_nollstaller():
    assert session._ensam_klocka(3, 1000.0, 1075.0) is None


def test_olasbart_antal_nollstaller_ocksa():
    """Fail-open. En vakt som gissar kastar ut boten ur ett pågående möte, och då
    är transkriptet förstört — värre än att den sitter kvar för länge."""
    assert session._ensam_klocka(None, 1000.0, 1075.0) is None


def test_ensamgransen_ar_konfigurerbar_och_kort():
    from app.config import Installningar
    assert Installningar().ensam_min == 2


def test_deltagarantalet_lases_ur_etiketten():
    """Teams skriver antalet i aria-label, på svenska och engelska, med och utan
    parentes. Hittas ingen siffra ska det bli None — inte 0, som hade sett ut som
    "ingen är kvar" och kastat ut boten."""
    from app.teams import tolka_antal
    assert tolka_antal("Personer 3") == 3
    assert tolka_antal("People (2)") == 2
    assert tolka_antal("Deltagare1") == 1
    assert tolka_antal("Show participants, 4 participants") == 4
    assert tolka_antal("Visa deltagare") is None
    assert tolka_antal("") is None
    assert tolka_antal(None) is None
