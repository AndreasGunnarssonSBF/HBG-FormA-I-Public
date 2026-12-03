"""Signalorden matchas som substrängar — det måste de, för svenska böjningar. Men de
får inte fastna inuti ord som betyder något annat.

Uppmätt före fixen: "handläggningstid" klassades KÄNSLIG (art. 9) eftersom "läggning"
finns i ordet. Testerna nedan låser båda riktningarna: de falska träffarna ska bort,
de äkta ska finnas kvar."""
from app.classification import auto_classify, detect_signals


def _traffar(text):
    s = detect_signals(text)
    return set(s["personal"]) | set(s["sensitive"]) | set(s["collection"])


def test_forvaltningsord_faller_inte_langre():
    for ord_ in ("handläggningstid", "handläggare", "planläggning", "anläggning",
                 "uppläggning", "avbrott", "genombrott", "relevant", "irrelevant",
                 "elevator", "personalisera"):
        assert _traffar(ord_) == set(), f"{ord_} gav en falsk signal"


def test_svensk_sammansattningsfog_ger_inte_kund():
    """"matematikundervisning" innehåller "kund" — fogen k+under träffar i hela
    skol- och vårdvokabulären. Upptäckt när Matematikverkstaden klassades som
    personuppgift trots att beskrivningen sa motsatsen."""
    for ord_ in ("matematikundervisning", "musikundervisning", "språkundervisning",
                 "fysikundervisning", "teknikundervisning", "sjukundersökning",
                 "bokunderlag"):
        assert "kund" not in _traffar(ord_), f"{ord_} gav en falsk kund-signal"


def test_akta_kundord_traffar_fortfarande():
    for ord_ in ("kunduppgifter", "kundregister", "kundtjänst", "kundundersökning"):
        assert "kund" in _traffar(ord_), f"{ord_} borde ha gett kund-signal"


def test_undervisningsmaterial_ar_oppet_inte_personuppgift():
    """Hela fallet, som det faktiskt såg ut i drift."""
    r = auto_classify(
        "Digitala aktiviteter för matematikundervisningen. Öppet undervisningsmaterial "
        "för lärare, utan insamling av persondata."
    )
    klass = r.klass.value if hasattr(r.klass, "value") else str(r.klass)
    assert klass != "personuppgift", f"undervisningsmaterial klassades {klass}"


def test_akta_signaler_finns_kvar():
    assert "läggning" in _traffar("frågor om sexuell läggning")
    assert "brott" in _traffar("register över brott och straff")
    assert "elev" in _traffar("en lista med elever")
    assert "elev" in _traffar("varje gymnasieelev får ett konto")   # sammansättning, ordet sist
    assert "namn" in _traffar("kolumn med efternamn")
    assert "personal" in _traffar("en personalliggare för byggarbetsplatsen")
    assert "vård" in _traffar("kontakt med vårdnadshavare")


def test_dashboard_om_arendestatistik_ar_inte_kanslig():
    """Fallet som avslöjade buggen: ärendestatistik är inte GDPR art. 9."""
    r = auto_classify(
        "En dashboard som visar antal ärenden per månad och handläggningstid som linjediagram."
    )
    klass = r.klass.value if hasattr(r.klass, "value") else str(r.klass)
    assert klass != "känslig", f"ärendestatistik klassades {klass}"


def test_en_glomd_sammansattning_gor_klassningen_strangare_inte_slappare():
    """Ett ord som inte står i undantagslistan matchar precis som förut."""
    assert "brott" in _traffar("misstänkt narkotikabrott")


# ---- Utökningen 2026-10-05 ("för tunt med ord") -----------------------------------------

import os  # noqa: E402

import pytest  # noqa: E402
import yaml  # noqa: E402

from app import classification as _c  # noqa: E402


def _klass(text):
    r = auto_classify(text)
    return r.klass.value if hasattr(r.klass, "value") else str(r.klass)


@pytest.mark.parametrize("text, ord_", [
    ("lista med samordningsnummer", "samordningsnum"),
    ("samordningsnumret sparas", "samordningsnum"),                     # bestämd form
    ("grannehörande i bygglovet", "granne"),
    ("hyresgästernas kontonummer", "kontonum"),
    ("körkortsnumret kontrolleras", "körkortsnum"),
    ("frånvaroanmälningar för elever", "frånvaroanmäl"),
    ("kontaktperson och anhöriga", "anhörig"),
])
def test_nya_personuppgiftsord(text, ord_):
    assert ord_ in _traffar(text) and _klass(text) in ("personuppgift", "känslig")


@pytest.mark.parametrize("text, ord_", [
    ("utdrag ur belastningsregistret", "belastningsregist"),          # bestämd form
    ("medlemmarnas religiösa övertygelse", "religiösa övertygelse"),
    ("orosanmälningar från skolan", "orosanmäl"),
    ("elever med allergier", "allergi"),
    ("klienter med skyddad identitet", "skyddad identitet"),
    ("våld i nära relationer", "våld"),
    ("ekonomiskt bistånd till hushåll", "ekonomiskt bistånd"),
    ("partitillhörighet bland ledamöterna", "partitillhörighet"),
    ("uppföljning av hemtjänstens brukare", "hemtjänst"),
])
def test_nya_kansliga_ord(text, ord_):
    assert ord_ in _traffar(text) and _klass(text) == "känslig"


@pytest.mark.parametrize("text", [
    "konferensdeltagare får en mobilanpassad vy",       # deltagare medvetet utelämnat
    "religiösa byggnader i kulturmiljöprogrammet",       # religiös ensamt för brett
    "frånvaro av störningar i driften",
    "körkortsfrågor för teoriprovet",
    "Läkemedelsverket publicerar nyheter",
    "ett våldsamt regn översvämmade gatan",
    "rehabilitering av ledningsnätet och ledningsrehabilitering",
    "psykologisk trygghet i teamet",
    "genetiska algoritmer för ruttoptimering",
    "handikappanpassad entré enligt BBR",
    "utställningens kurator presenterar",
    "data lagras lokalt i webbläsaren och fritextsök finns",
    "grannkommunernas statistik",
])
def test_vanliga_ord_ger_ingen_ny_signal(text):
    nya = {w for kat in ("personal", "sensitive") for w in _c._signals_cfg()[kat]}
    fore = set(_c._PERSONAL_SIGNALS[:22]) | set(_c._SENSITIVE_SIGNALS[:19])   # listorna före utökningen
    assert not (_traffar(text) & (nya - fore)), f"{text!r} gav {_traffar(text) & (nya - fore)}"


def test_yaml_och_kodens_reservlistor_ar_samma():
    """Koden faller tillbaka på sina egna listor om YAML-blocket saknas — de får inte glida isär."""
    p = os.path.join(os.path.dirname(__file__), "..", "..", "config", "klassning.yaml")
    if not os.path.exists(p):
        pytest.skip("config/ finns inte här")
    s = yaml.safe_load(open(p, encoding="utf-8"))["signaler"]
    assert tuple(s["personal"]) == _c._PERSONAL_SIGNALS
    assert tuple(s["sensitive"]) == _c._SENSITIVE_SIGNALS
    assert tuple(s["collection"]) == _c._COLLECTION_SIGNALS
