"""Omvärldsbevakningens motor (Fas 1, PLAN_omvarldsbevakning.md).

Testerna låser de regler som är dyrt inlärda i n8n-flödet: tak per källa, fossilgränsen,
att ett tomt modellsvar larmar i stället för att tiga, att sedda poster inte glöms när
modellen svarar tomt — och att bevakningen bara får köras i den öppna delen.
Inget test går ut på nätet: hämtaren, modellen och mejlet byts ut.
"""
from __future__ import annotations

import json
import os
from datetime import date

import pytest

from app import bevakning, bevakning_kor

IDAG = date(2026, 9, 30)
PROMPT = "Bedöm. DAGENS DATUM: {idag}. Svara med JSON."


def profil(**over) -> dict:
    data = {
        "id": "test", "namn": "Testbevakning", "agare": "agare@exempelby.se",
        "format": "event", "mottagare": ["mottagare@exempelby.se"],
        "kallor": [{"namn": "A", "url": "https://a.example/feed", "tak": 3},
                   {"namn": "B", "url": "https://b.example/feed", "tak": 3}],
        "urval": {"prompt": PROMPT, "troskel": 70, "max_traffar": 8, "sats": 2},
    }
    data.update(over)
    return bevakning.validera(data, "test.yaml")


def rss(*poster: tuple[str, str, str]) -> str:
    items = "".join(
        f"<item><title>{t}</title><link>{l}</link><pubDate>{d}</pubDate>"
        f"<description><![CDATA[<p>En beskrivning som är lång nog att räknas.</p>]]></description></item>"
        for t, l, d in poster)
    return f"<?xml version='1.0'?><rss><channel>{items}</channel></rss>"


@pytest.fixture(autouse=True)
def tillstand(tmp_path, monkeypatch):
    monkeypatch.setattr(bevakning.settings, "projects_dir", str(tmp_path), raising=False)
    return tmp_path


# ---- Profilvalidering -------------------------------------------------------

def test_giltig_profil_far_standardvarden():
    p = profil()
    assert p["aktiv"] is True and p["kadens"] == "dagligen" and p["klass"] == "oppen"
    assert p["urval"]["modell"] == "formai-cloud"
    assert p["kallor"][0] == {"namn": "A", "typ": "rss", "adress": "https://a.example/feed", "tak": 3}


def test_bara_den_oppna_delen():
    """Beslut 2026-09-30: bevakningen hör till den öppna delen. Ingen intern klass."""
    with pytest.raises(ValueError, match="öppna delen"):
        profil(klass="intern")


def test_prompten_maste_ha_dagens_datum():
    with pytest.raises(ValueError, match="idag"):
        profil(urval={"prompt": "Bedöm posterna."})


def test_id_maste_matcha_filnamnet_och_alla_fel_visas_samtidigt():
    with pytest.raises(ValueError) as e:
        bevakning.validera({"id": "annat", "kallor": [], "urval": {"prompt": "x"}}, "test.yaml")
    msg = str(e.value)
    for del_ in ("filnamnet", "namn saknas", "agare", "kallor saknas", "{idag}", "mottagare"):
        assert del_ in msg


def test_oquotat_komma_i_yaml_fangas():
    """Första körningen 2026-09-30: `namn: ADDA (utbildning, offentlig sektor)` i en
    {…}-rad blev två nycklar. Källan gick ändå — men under fel namn, tyst."""
    import yaml
    rad = yaml.safe_load('- { namn: ADDA (utbildning, offentlig sektor), url: "https://a.example/rss" }')
    with pytest.raises(ValueError, match="citera namnet"):
        profil(kallor=rad)


def test_rss_kalla_maste_vara_https():
    with pytest.raises(ValueError, match="https"):
        profil(kallor=[{"namn": "X", "url": "http://osaker.example/feed"}])


def test_repots_profiler_ar_giltiga():
    """Profilfilerna i config/bevakning/ ska alltid gå att läsa — en trasig fil skulle
    tyst sluta bevaka."""
    profiler, fel = bevakning.las_profiler(os.path.join(bevakning.settings.config_dir, "bevakning"))
    assert fel == []
    ids = {p["id"] for p in profiler}
    assert "exempel_forskning" in ids          # exemplet följer alltid med, även i kommunpaketet
    if "event" not in ids:
        return                                 # organisationens eventprofil ingår inte i kommunpaketet
    event = next(p for p in profiler if p["id"] == "event")
    assert event["aktiv"] and len(event["kallor"]) == 19 and event["urval"]["troskel"] == 70
    assert sum(1 for k in event["kallor"] if k["typ"] == "sida") == 2          # DIGG + AI Sweden


def test_trasig_profilfil_stoppar_inte_de_andra(tmp_path):
    k = tmp_path / "profiler"
    k.mkdir()
    (k / "bra.yaml").write_text(json.dumps({
        "id": "bra", "namn": "Bra", "agare": "a@exempelby.se", "mottagare": ["a@exempelby.se"],
        "kallor": [{"url": "https://x.example/f"}], "urval": {"prompt": "{idag}"}}), encoding="utf-8")
    (k / "trasig.yaml").write_text("id: trasig\n", encoding="utf-8")
    profiler, fel = bevakning.las_profiler(str(k))
    assert [p["id"] for p in profiler] == ["bra"]
    assert len(fel) == 1 and "trasig.yaml" in fel[0]


def test_kadens():
    mandag, lordag = date(2026, 9, 28), date(2026, 10, 3)
    assert bevakning.ska_kora("dagligen", lordag)
    assert bevakning.ska_kora("vardagar", mandag) and not bevakning.ska_kora("vardagar", lordag)
    assert bevakning.ska_kora("veckovis", mandag) and not bevakning.ska_kora("veckovis", date(2026, 9, 29))


# ---- Källor -----------------------------------------------------------------

def test_rss_nyast_forst_och_tak_per_kalla():
    xml = rss(("Gammal", "https://x/1", "Mon, 01 Sep 2026 08:00:00 GMT"),
              ("Ny", "https://x/2", "Mon, 28 Sep 2026 08:00:00 GMT"),
              ("Mellan", "https://x/3", "Mon, 15 Sep 2026 08:00:00 GMT"))
    poster, fossiler = bevakning.parsa_rss(xml, 2, IDAG)
    assert [p["titel"] for p in poster] == ["Ny", "Mellan"]
    assert poster[0]["publicerad"] == "2026-09-28" and poster[0]["alder_dagar"] == 2
    assert fossiler == 0
    assert poster[0]["text"].startswith("En beskrivning")      # CDATA och taggar bort


def test_fossilgransen():
    """Ett webbinarium från februari 2025 mejlades ut som 82 %-träff. Aldrig mer."""
    xml = rss(("Fossil", "https://x/1", "Mon, 10 Feb 2025 08:00:00 GMT"),
              ("Färsk", "https://x/2", "Mon, 28 Sep 2026 08:00:00 GMT"))
    poster, fossiler = bevakning.parsa_rss(xml, 10, IDAG)
    assert [p["titel"] for p in poster] == ["Färsk"] and fossiler == 1


def test_atom_och_google_news_skrap():
    xml = ("<feed><entry><title>Atom &amp; co</title><link href='https://y/1'/>"
           "<updated>2026-09-29T10:00:00Z</updated>"
           "<summary>https://news.google.com/rss/articles/CBMi123</summary></entry></feed>")
    (p,), _ = bevakning.parsa_rss(xml, 5, IDAG)
    assert p == {"titel": "Atom & co", "lank": "https://y/1", "publicerad": "2026-09-29",
                 "alder_dagar": 1, "text": ""}


def test_openalex_aterskapar_sammanfattningen():
    data = {"results": [{"display_name": "AI i kommuner", "doi": "https://doi.org/10.1/x",
                         "publication_date": "2026-09-20",
                         "abstract_inverted_index": {"studerar": [1], "Vi": [0], "kommuner": [2]}}]}
    (p,) = bevakning.parsa_openalex(data, 5, IDAG)
    assert p["text"] == "Vi studerar kommuner" and p["lank"] == "https://doi.org/10.1/x"
    assert p["alder_dagar"] == 10


def test_samma_feed_hamtas_en_gang_per_korning():
    anrop = []

    def hamta(url):
        anrop.append(url)
        return 200, rss(("T", "https://x/1", "Mon, 28 Sep 2026 08:00:00 GMT"))

    cache: dict = {}
    k = {"namn": "A", "typ": "rss", "adress": "https://a.example/feed", "tak": 5}
    bevakning.hamta_kalla(k, IDAG, hamta, cache)
    bevakning.hamta_kalla(k, IDAG, hamta, cache)
    assert anrop == ["https://a.example/feed"]


def test_dod_kalla_rapporteras():
    k = {"namn": "A", "typ": "rss", "adress": "https://a.example/feed", "tak": 5}
    assert bevakning.hamta_kalla(k, IDAG, lambda u: (404, ""), {}) == {"fel": "HTTP 404"}
    assert bevakning.hamta_kalla(k, IDAG, lambda u: (200, "<html>hej</html>"), {}) == {"fel": "HTML, inte RSS"}

    def kraschar(u):
        raise TimeoutError("för långsam")
    assert "TimeoutError" in bevakning.hamta_kalla(k, IDAG, kraschar, {})["fel"]


# ---- Urval ------------------------------------------------------------------

def test_json_lista_tal_text_runt_omkring():
    assert bevakning.json_lista('Här kommer: [{"relevans": 80}] Hoppas det hjälper') == [{"relevans": 80}]
    assert bevakning.json_lista("") is None
    assert bevakning.json_lista("inga event") is None
    assert bevakning.json_lista("[]") == []


def test_satser_och_datum_i_prompten():
    sett = []

    def anropa(modell, system, anvandare, max_tokens, effort):
        sett.append((system, anvandare))
        return '[{"titel":"X","relevans":"85"}]', "stop"

    poster = [{"kalla": "A", "titel": f"T{i}", "lank": f"https://x/{i}", "publicerad": "2026-09-29"}
              for i in range(5)]
    res = bevakning.poangsatt(profil(), poster, IDAG, anropa)
    assert res["satser"] == 3 and res["tomma"] == 0            # sats=2 → 2+2+1
    assert "DAGENS DATUM: 2026-09-30" in sett[0][0]
    assert "[A · publicerad 2026-09-29] T0" in sett[0][1]
    assert all(o["relevans"] == 85 for o in res["bedomda"])     # "85" → 85


# ---- Hela körningen -----------------------------------------------------------

def _kor(anropa, **kw):
    mejl = []

    def mejla(till, amne, text, html=None):
        mejl.append({"till": till, "amne": amne, "text": text, "html": html})
        return True, f"skickat till {till}"

    def hamta(url):
        return 200, rss(("Konferens <script>", "https://x/1", "Mon, 28 Sep 2026 08:00:00 GMT"),
                        ("Nyhet", "https://x/2", "Mon, 28 Sep 2026 08:00:00 GMT"))

    p = kw.pop("p", None) or profil()
    rap = bevakning.kor_profil(p, IDAG, hamta=hamta, anropa=anropa, mejla=mejla, **kw)
    return rap, mejl


def svar(*objekt) -> callable:
    return lambda *a: (json.dumps(list(objekt)), "stop")


def test_traff_mejlas_och_minns(tillstand):
    rap, mejl = _kor(svar({"titel": "Konferens <script>", "relevans": 91, "lank": "javascript:alert(1)"},
                          {"titel": "Nyhet", "relevans": 40, "lank": "https://x/2"}))
    # Två källor pekar på samma två poster → dubbletterna försvinner före modellen.
    assert rap["poster"] == 4 and rap["unika"] == 2 and rap["nya"] == 2
    assert [o["relevans"] for o in rap["traffar"]] == [91]
    (brev,) = mejl
    assert brev["till"] == "mottagare@exempelby.se"
    assert "&lt;script&gt;" in brev["html"] and "<script>" not in brev["html"]
    assert "javascript:" not in brev["html"]                    # osäker länk blir inte klickbar
    sedda = json.loads((tillstand / "_bevakning" / "test" / "sedda.json").read_text(encoding="utf-8"))
    assert set(sedda) == {"https://x/1", "https://x/2"}

    # Nästa körning: inget nytt, ingen modell, inget mejl.
    rap2, mejl2 = _kor(lambda *a: pytest.fail("modellen ska inte anropas"))
    assert rap2["nya"] == 0 and mejl2 == []


def test_dolj_radera_inte(tillstand):
    """Även det som inte nådde tröskeln sparas med sin poäng."""
    _kor(svar({"titel": "Nyhet", "relevans": 40, "lank": "https://x/2"}))
    logg = json.loads((tillstand / "_bevakning" / "test" / "logg" / "2026-09-30.json").read_text(encoding="utf-8"))
    assert logg["bedomda"][0]["relevans"] == 40
    assert {p["lank"] for p in logg["poster"]} == {"https://x/1", "https://x/2"}


def test_tomt_svar_larmar_och_glommer_inte(tillstand):
    """Före 2026-09-11 gav tomt svar samma utfall som 'inga träffar'. Och n8n markerade
    posterna som sedda INNAN modellen svarade — då var dagens poster borta för gott."""
    rap, mejl = _kor(lambda *a: ("", "length"))
    assert rap["larm"] and rap["avhuggna"] == 1
    (brev,) = mejl
    assert brev["till"] == "agare@exempelby.se" and "kunde inte läsas ut" in brev["amne"]
    assert not (tillstand / "_bevakning" / "test" / "sedda.json").exists()


def test_en_trasig_sats_bland_lyckade_larmar_inte():
    anrop = iter([("inte json", "stop"), ('[{"titel":"X","relevans":80}]', "stop")])
    p = profil(urval={"prompt": PROMPT, "sats": 1})
    rap, mejl = _kor(lambda *a: next(anrop), p=p)
    assert not rap["larm"] and rap["tomma"] == 1 and len(mejl) == 1


def test_modellfel_kastar_inte():
    def kraschar(*a):
        raise RuntimeError("gateway nere")
    rap, _ = _kor(kraschar)
    assert rap["larm"]


def test_torr_skickar_och_sparar_inget(tillstand):
    rap, mejl = _kor(svar({"titel": "K", "relevans": 95}), torr=True)
    assert rap["traffar"] and mejl == []
    assert not (tillstand / "_bevakning").exists()


def test_fro_markerar_allt_utan_modell(tillstand):
    rap, mejl = _kor(lambda *a: pytest.fail("ingen modell vid frö"), fro=True)
    assert rap["fro"] == 2 and mejl == []
    rap2, _ = _kor(lambda *a: pytest.fail("allt är redan sett"))
    assert rap2["nya"] == 0


def test_testmottagare_far_allt_och_inget_sparas(tillstand):
    rap, mejl = _kor(svar({"titel": "K", "relevans": 95}), testmottagare="prov@exempelby.se")
    assert [m["till"] for m in mejl] == ["prov@exempelby.se"]
    assert not (tillstand / "_bevakning" / "test" / "sedda.json").exists()


def test_max_traffar_och_troskel():
    objekt = [{"titel": f"T{i}", "relevans": 100 - i} for i in range(12)]
    rap, _ = _kor(svar(*objekt), p=profil(urval={"prompt": PROMPT, "max_traffar": 3, "troskel": 95}))
    assert [o["relevans"] for o in rap["traffar"]] == [100, 99, 98]


def test_teams_skickas_nar_webhooken_finns(monkeypatch):
    monkeypatch.setenv("BEVAKNING_TEAMS_TEST", "https://example.webhook/abc")
    postat = []
    p = profil(teams_webhook_env="BEVAKNING_TEAMS_TEST")
    rap, _ = _kor(svar({"titel": "K", "relevans": 95, "lank": "https://x/1", "varfor": "Bra"}), p=p,
                  teams=lambda url, kort: (postat.append((url, kort)) or (True, "Teams HTTP 202")))
    (url, kort), = postat
    assert url == "https://example.webhook/abc"
    body = kort["attachments"][0]["content"]["body"]
    assert body[1]["text"].startswith("95% · K")
    assert {"type": "Action.OpenUrl", "title": "Läs mer", "url": "https://x/1"} in body[-1]["actions"]
    assert {"till": "Teams", "ok": True, "notis": "Teams HTTP 202"} in rap["leveranser"]


def test_saknad_teams_webhook_ar_en_anmarkning(monkeypatch):
    monkeypatch.delenv("BEVAKNING_TEAMS_SAKNAS", raising=False)
    rap, _ = _kor(svar({"titel": "K", "relevans": 95}), p=profil(teams_webhook_env="BEVAKNING_TEAMS_SAKNAS"))
    assert any("BEVAKNING_TEAMS_SAKNAS" in f for f in rap["fel"])


def test_misslyckad_leverans_blir_fel():
    rap = bevakning.kor_profil(
        profil(), IDAG,
        hamta=lambda u: (200, rss(("K", "https://x/1", "Mon, 28 Sep 2026 08:00:00 GMT"))),
        anropa=svar({"titel": "K", "relevans": 95}),
        mejla=lambda *a, **k: (False, "SMTP nere"))
    assert rap["fel"] == ["leverans till mottagare@exempelby.se misslyckades: SMTP nere"]


# ---- CLI --------------------------------------------------------------------

def test_cli_okand_profil_ger_exitkod_1(capsys):
    assert bevakning_kor.main(["--profil=finns-inte"]) == 1


# ---- Sidbevakning (källor utan RSS) ---------------------------------------------

SIDA = """<html><head><title>Nyheter</title></head><body>
<header><a href="/nyheter/2026-01-01-meny-lank-som-ser-ut-som-en-nyhet">Menylänk som ser ut som en nyhet</a></header>
<nav><a href="/om-oss">Om oss och vår verksamhet i stort</a></nav>
<main>
 <a href="/nyheter/2026-09-24-testinstruktioner">Nu finns testinstruktioner för anslutning 24 september 2026</a>
 <div class="card"><h3>Här är organisationerna som ska utbilda arbetstagare</h3><div>2026-09-23</div>
   <div>Nu står det klart vilka lokala organisationer som ska driva arbetet med utbildningen.</div>
   <a href="/nyheter/organisationerna-som-ska-utbilda">Läs mer</a></div>
 <a href="https://annan.example/nyheter/2026-09-20-extern">En extern länk med nyheter i adressen</a>
 <a href="/om-oss/kontakt-och-personuppgifter">Så behandlar vi dina personuppgifter</a>
 <a href="/nyheter/2024-01-10-gammal">En riktigt gammal nyhet från arkivet 10 januari 2024</a>
</main><footer><a href="/nyheter/2026-02-02-sidfot">Sidfotslänk till en nyhet långt ner</a></footer></body></html>"""


def sidprofil(**over):
    return profil(kallor=[{"namn": "DIGG", "typ": "sida", "url": "https://www.digg.se/om-oss/nyheter",
                           "monster": "/nyheter/", "tak": 5}], **over)


def test_sida_maste_ha_monster():
    with pytest.raises(ValueError, match="monster"):
        profil(kallor=[{"namn": "X", "typ": "sida", "url": "https://x.example/"}])


def test_parsa_sida_tar_bara_nyhetslankar_pa_samma_webbplats():
    poster, fossiler = bevakning.parsa_sida(SIDA, "https://www.digg.se/om-oss/nyheter", "/nyheter/", 10, IDAG)
    lankar = [p["lank"] for p in poster]
    assert lankar == ["https://www.digg.se/nyheter/2026-09-24-testinstruktioner",
                      "https://www.digg.se/nyheter/organisationerna-som-ska-utbilda"]
    assert fossiler == 1                                           # 2024 → äldre än fossilgränsen
    # Datum ur adressen, rubriken utan det avslutande datumet.
    assert poster[0]["publicerad"] == "2026-09-24"
    assert poster[0]["titel"] == "Nu finns testinstruktioner för anslutning"
    # "Läs mer" → rubriken före länken, datum och ingress ur kortet.
    assert poster[1]["titel"] == "Här är organisationerna som ska utbilda arbetstagare"
    assert poster[1]["publicerad"] == "2026-09-23"
    assert poster[1]["text"].startswith("Nu står det klart")


def test_berika_sidpost_hamtar_ingress_och_datum():
    artikel = ('<html><head><meta property="og:description" content="En ingress som förklarar vad nyheten handlar om.">'
               '</head><body><time datetime="2026-09-29T10:00:00+02:00">29 sep</time></body></html>')
    p = bevakning.berika_sidpost({"titel": "Rubrik som är lång nog att behålla", "lank": "https://x/1",
                                  "publicerad": "", "alder_dagar": None, "text": ""},
                                 lambda u: (200, artikel), IDAG)
    assert p["text"].startswith("En ingress") and p["publicerad"] == "2026-09-29" and p["alder_dagar"] == 1
    # En artikel som inte svarar lämnar posten orörd.
    orord = {"titel": "T", "lank": "https://x/2", "publicerad": "", "text": ""}
    assert bevakning.berika_sidpost(orord, lambda u: (404, ""), IDAG) == orord


def test_sida_forsta_korningen_blir_baslinje(tillstand):
    """Dag ett: hela sidan markeras som sedd, ingen modell, inget mejl. Dag två: bara det nya."""
    sida = {"html": SIDA}
    hamtade = []

    def hamta(url):
        hamtade.append(url)
        if url.endswith("/om-oss/nyheter"):
            return 200, sida["html"]
        return 200, '<meta name="description" content="Ingressen till den helt nya nyheten på sidan.">'

    mejl = []
    mejla = lambda till, amne, text, html=None: (mejl.append(till), (True, "ok"))[1]
    rap = bevakning.kor_profil(sidprofil(), IDAG, hamta=hamta, mejla=mejla,
                               anropa=lambda *a: pytest.fail("baslinjen ska inte bedömas"))
    assert rap["baslinje"] == 2 and rap["nya"] == 0 and mejl == []
    sedda = json.loads((tillstand / "_bevakning" / "test" / "sedda.json").read_text(encoding="utf-8"))
    assert len(sedda) == 2

    sida["html"] = SIDA.replace("<main>", '<main><a href="/nyheter/2026-09-29-helt-ny">En helt ny nyhet på sidan idag</a>')
    bedomda = []

    def anropa(modell, system, anv, *a):
        bedomda.append(anv)
        return json.dumps([{"titel": "En helt ny nyhet", "relevans": 90, "lank": "https://www.digg.se/nyheter/2026-09-29-helt-ny"}]), "stop"

    rap2 = bevakning.kor_profil(sidprofil(), IDAG, hamta=hamta, mejla=mejla, anropa=anropa)
    assert rap2["nya"] == 1 and "baslinje" not in rap2 and len(mejl) == 1
    assert "Ingressen till den helt nya nyheten" in bedomda[0]         # artikeln hämtades för ingressen
    assert hamtade.count("https://www.digg.se/nyheter/2026-09-29-helt-ny") == 1


def test_sida_i_torr_korning_visas_trots_baslinje(tillstand):
    """Provkörningen ska visa vad sidan ger — annars ser en ny sidkälla tom ut."""
    rap = bevakning.kor_profil(sidprofil(), IDAG, hamta=lambda u: (200, SIDA), torr=True,
                               anropa=svar({"titel": "x", "relevans": 50, "lank": "https://x"}))
    assert rap["baslinje"] == 2 and rap["nya"] == 2
    assert not (tillstand / "_bevakning" / "test" / "sedda.json").exists()


def test_sida_som_bytt_adresser_rapporteras():
    res = bevakning.hamta_kalla({"namn": "X", "typ": "sida", "adress": "https://x.example/n", "monster": "/finns-inte/",
                                 "tak": 5}, IDAG, lambda u: (200, SIDA), {})
    assert "bytt adresser" in res["fel"]


def test_rss_utan_link_tar_adressen_ur_guid():
    """ADDA: inget <link>, bara <guid isPermaLink="false">https://…</guid>."""
    xml = ("<rss><channel><item><guid isPermaLink=\"false\">https://www.adda.se/aktuellt/2026/dela/</guid>"
           "<title>DELA fyller ett år</title><pubDate>Mon, 28 Sep 2026 08:00:00 GMT</pubDate></item>"
           "<item><guid>abc-123</guid><title>Utan adress</title></item></channel></rss>")
    poster, _ = bevakning.parsa_rss(xml, 5, IDAG)
    assert {p["titel"]: p["lank"] for p in poster} == {"DELA fyller ett år": "https://www.adda.se/aktuellt/2026/dela/",
                                                      "Utan adress": ""}
