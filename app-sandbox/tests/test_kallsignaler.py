"""Personfält i importerad källkod (LOGG #227, 2026-12-08).

Fallen nedan är tagna ur appar i drift (förkortade). Uppmätt mot alla 112 appar 2026-12-08:
de träffar som är kvar bland öppna appar är fält för personuppgifter, inte text om dem.
"""
import asyncio

from fastapi.testclient import TestClient

from app import kallsignaler as ks
from app import main as m
from app.routers import manage


def _f(path, content, encoding="utf8"):
    return {"path": path, "content": content, "encoding": encoding}


# --- Det som SKA hittas --------------------------------------------------------

def test_planner_forberedaren_epostfalt():
    """Fallet i LOGG #227: en e-postruta per handläggare, ingenting i namnet."""
    kod = ('<label key={n} className="namnrad"><span>{n}</span>\n'
           '  <input type="email" value={namn[n] || \'\'} placeholder="fornamn.efternamn@exempel.se" />\n'
           '</label>')
    assert ks.personfalt([_f("src/App.jsx", kod)]) == ["e-post"]


def test_formular_med_etiketter():
    kod = """
    <label>Förnamn</label><input name="a" />
    <label>Efternamn *</label><input name="b" />
    <label htmlFor="p">Personnummer:</label><input id="p" />
    <input placeholder="Telefonnummer" />
    """
    assert ks.personfalt([_f("src/Form.tsx", kod)]) == ["personnummer", "namn", "telefon"]


def test_datanycklar_i_typ_och_objekt():
    kod = """
    type Elev = {
      firstName: string;
      personnummer: string;
      phoneNumber?: string;
    }
    const rad = { "email": rad[3], "fodelsedatum": rad[4] };
    """
    assert ks.personfalt([_f("src/types.ts", kod)]) == [
        "personnummer", "namn", "e-post", "telefon", "födelsedatum"]


def test_autocomplete_och_tel():
    kod = '<input autoComplete="street-address"/><input type="tel"/><input autocomplete="given-name">'
    assert ks.personfalt([_f("index.html", kod)]) == ["namn", "telefon", "hemadress"]


def test_din_bostadsadress():
    """Valdistriktsappen: användaren skriver sin bostadsadress."""
    assert ks.personfalt([_f("src/App.jsx", "<label>Din bostadsadress</label>")]) == ["hemadress"]


# --- Det som INTE ska hittas -----------------------------------------------------

def test_text_om_personuppgifter_ar_inget_falt():
    """Rapporter och demoappar skriver OM personuppgifter. Att skriva om är inte att hantera."""
    kod = """
    const STYCKEN = [
      'Personnummer, telefonnummer och e-postadresser tas bort innan text går till molnet.',
      "En ansökan har sökandens namn och personnummer: paketet har en röd ring.",
    ];
    <p>Skriv inga namn, hälsouppgifter eller personnummer.</p>
    """
    assert ks.personfalt([_f("src/Rapport.jsx", kod)]) == []


def test_inloggades_egna_uppgifter_raknas_inte():
    """Varje app får veta vem som använder den via ./me. Det gör den inte till en personapp."""
    kod = """
    const r = await fetch('./me');
    const j = await r.json();
    return { name: (j && j.name) || null, email: (j && j.email) || null };
    """
    assert ks.personfalt([_f("src/lib/store.js", kod)]) == []
    assert ks.personfalt([_f("src/App.jsx", "review: text,\n  email: me?.email ?? null,\n")]) == []
    assert ks.personfalt([_f("src/App.jsx", "const [me, setMe] = useState({ name: null, email: null });")]) == []


def test_gemena_kodord_och_vanliga_nycklar():
    kod = """
    const KANAL = { b2b: 'Företag (B2B)', webshop: 'Webbshop', mail: 'Mejlbeställning' };
    const typ = 'email';
    const breakpoints = { mobile: '640px', tel: 1 };
    const app = { name: 'Utedagen', namn: 'Smörgåsar', address: 'https://exempel.se' };
    const fornamn = (jag?.name || '').split(' ')[0];
    """
    assert ks.personfalt([_f("src/main.jsx", kod)]) == []


def test_fastighetsadress_och_postnummer_ar_inget_personfalt():
    kod = "<th>Adress</th><th>Postnummer</th><th>Fastighetsbeteckning</th>"
    assert ks.personfalt([_f("src/oppnadata.js", kod)]) == []


def test_bygge_beroenden_bilder_och_minifierat_hoppas_over():
    falt = '<input type="email" />'
    assert ks.personfalt([
        _f("node_modules/x/index.js", falt),
        _f("dist/assets/index-abc.js", falt),
        _f("src/vendor/lib.js", falt),
        _f("public/logo.png", falt, encoding="base64"),
        _f("README.md", falt),
        _f("src/bundle.js", "x" * 3000 + "\n" + falt),
    ]) == []


def test_tom_och_trasig_inmatning():
    assert ks.personfalt([]) == []
    assert ks.personfalt(None) == []
    assert ks.personfalt([_f("src/App.jsx", None), {"path": "a.js"}]) == []


def test_publishfile_objekt_fungerar():
    f = manage.PublishFile(path="src/App.jsx", content='<input type="email"/>')
    assert ks.personfalt([f]) == ["e-post"]


def test_kategorierna_ar_policyns():
    """Samma lista som KALLKOD_FALT i policy/app/routers/classification.py."""
    assert ks.KATEGORIER == ("personnummer", "namn", "e-post", "telefon", "hemadress", "födelsedatum")


# --- Byggvägen ------------------------------------------------------------------

def _bygg(monkeypatch, body):
    """Kör POST /apps/{id}/build med policy, bygge och lagring utbytta. Returnerar vad
    klassningen och öppna lane-frågan fick."""
    fangat = {"lane_fragad": False}

    async def rod_linje(*a, **k):
        return None

    async def lane(desc, onskad):
        fangat["lane_fragad"] = True
        return bool(onskad)

    async def har_funktion(*a, **k):
        return False

    async def oversikt(*a, **k):
        return ""

    async def klassa(pid, titel, desc, ov, requested_class=None, kallkod_falt=None):
        fangat["klassning"] = {"desc": desc, "requested_class": requested_class,
                               "kallkod_falt": kallkod_falt}

    def start_build(pid, src, on_done, open_lane=False, serverfunktioner=False):
        fangat["open_lane"] = open_lane
        fangat["on_done"] = on_done
        return {"status": "queued"}

    async def provision(*a, **k):
        raise RuntimeError("inget formai-data i testet")

    monkeypatch.setattr(manage.policy_client, "rod_linje", rod_linje)
    monkeypatch.setattr(manage.policy_client, "resolve_open_lane", lane)
    monkeypatch.setattr(manage.policy_client, "har_funktion", har_funktion)
    monkeypatch.setattr(manage.policy_client, "gen_overview", oversikt)
    monkeypatch.setattr(manage.policy_client, "classify_app", klassa)
    monkeypatch.setattr(manage.builder, "start_build", start_build)
    monkeypatch.setattr(manage.hd, "provision", provision)
    monkeypatch.setattr(manage.utkast, "skriv_utkast", lambda *a, **k: "/tmp")
    monkeypatch.setattr(manage.versions, "snapshot", lambda *a, **k: {"skipped": "test"})

    r = TestClient(m.app).post(f"/apps/{body.pop('pid')}/build",
                               headers={"X-Admin-Key": "test-admin"}, json=body)
    assert r.status_code == 200, r.text
    asyncio.run(fangat["on_done"]("/tmp/ut"))
    return fangat


_PLANNER = [{"path": "src/App.jsx", "content": '<input type="email" placeholder="namn@exempel.se"/>',
             "encoding": "utf8"}]


def test_import_skickar_falten_och_far_ingen_oppen_lane(monkeypatch):
    f = _bygg(monkeypatch, {"pid": "imp-planner", "title": "Planner-förberedaren",
                            "description": "Planner-förberedaren", "importerad": True,
                            "open_lane": True, "files": _PLANNER})
    assert f["klassning"]["kallkod_falt"] == ["e-post"]
    # Beskrivningen är oförändrad: den är fortfarande användarens egna ord.
    assert f["klassning"]["desc"] == "Planner-förberedaren"
    assert f["open_lane"] is False
    assert f["lane_fragad"] is False


def test_vanligt_bygge_laser_inte_koden(monkeypatch):
    """Arbetsytans bygge har redan en klass från genereringen. Inget ändras där."""
    f = _bygg(monkeypatch, {"pid": "vanl-app", "title": "App", "description": "App",
                            "open_lane": True, "files": _PLANNER})
    assert f["klassning"]["kallkod_falt"] == []
    assert f["open_lane"] is True
    assert f["lane_fragad"] is True


def test_import_utan_personfalt_som_forut(monkeypatch):
    f = _bygg(monkeypatch, {"pid": "imp-klocka", "title": "Klocka", "description": "Klocka",
                            "importerad": True, "open_lane": True,
                            "files": [{"path": "src/App.jsx", "content": "<h1>12:00</h1>", "encoding": "utf8"}]})
    assert f["klassning"]["kallkod_falt"] == []
    assert f["open_lane"] is True
