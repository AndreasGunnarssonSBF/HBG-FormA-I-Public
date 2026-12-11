"""Språkkollen (sprakkoll.py): stavfel och engelska ord i appens gränssnittstext, helt lokalt.

Det som måste hålla:
  * Bara text användaren ser granskas: JSX-text, placeholder/title/aria-label/alt och UI-lika strängar –
    inte klassnamn, CSS-värden, HTTP-inställningar, jämförelser, objektnycklar eller importer.
  * Felen domarna hittade i den lokala modellens appar flaggas ("Tyddig", "utrusting", "infrastructure",
    "Din namn"), med förslag där ordlistan har ett.
  * Svenska sammansättningar, egennamn mitt i en mening, förkortningar och fackord ger inga falsklarm.
  * Saknas ordlistan släpps allt igenom (tom lista) – språkkollen får aldrig fälla ett bygge.

Ordlisteproven kräver spylls och sv_SE/en_US (Debian: hunspell-sv, hunspell-en-us; på en utvecklardator i
~/.local/share/hunspell eller $SPRAKKOLL_ORDLISTOR) och hoppas annars över.
"""
import pytest

from app import sprakkoll

behover_ordlista = pytest.mark.skipif(not sprakkoll.tillganglig(), reason="spylls/sv_SE saknas")


def _app(kod: str, path: str = "src/App.jsx") -> list[dict]:
    return [{"path": path, "content": kod}]


def _ord(fynd) -> set[str]:
    return {f[0] for f in fynd}


# --- Extrahering (kräver ingen ordlista) ----------------------------------------------------------
def test_extraherar_jsx_text_och_ui_attribut():
    kod = '''
    export default function App() {
      return (<div className="flex items-center gap-2 bg-blue-500">
        <h1>Boka lokaler och utrustning</h1>
        <input placeholder="Skriv ditt namn" type="text" name="namn" />
        <img alt="Organisationens logotyp" src="/logo.png" />
        <button aria-label="Stäng dialogen" onClick={() => setOpen(false)}>×</button>
      </div>);
    }'''
    bitar = sprakkoll.extrahera(kod, "src/App.jsx")
    assert "Boka lokaler och utrustning" in bitar
    assert "Skriv ditt namn" in bitar
    assert "Organisationens logotyp" in bitar
    assert "Stäng dialogen" in bitar
    text = " ".join(bitar)
    for kodord in ("items-center", "bg-blue-500", "logo.png", "setOpen", "text"):
        assert kodord not in text


def test_hoppar_over_kod_strangar():
    kod = '''
    import React from 'react';
    const stil = { fontFamily: 'Segoe UI, sans-serif', width: 'auto', border: '1px dashed #ccc' };
    async function spara() {
      // Detta är en kommentar med engelska words som inte syns
      const r = await fetch('/api/bokningar', { method: 'DELETE', headers: { 'Content-Type': 'application/json' } });
      if (e.key === 'Enter') skicka();
      console.log('Debug output here');
      switch (status) { case 'Pending': break; }
      return r.json();
    }
    const klass = aktiv ? 'chip active' : 'chip';
    const datum = format(d, 'YYYY-MM-DD');
    '''
    assert sprakkoll.extrahera(kod, "src/api.js") == []


def test_ui_strangar_och_mallar_tas_med():
    kod = '''
    const alternativ = ['Enkel inloggning', 'Tydlig översikt'];
    const fel = `Kunde inte spara: ${err.message}`;
    setStatus(ok ? 'Sparat!' : 'Något gick fel');
    '''
    bitar = sprakkoll.extrahera(kod, "src/App.jsx")
    assert "Enkel inloggning" in bitar and "Tydlig översikt" in bitar
    assert any(b.startswith("Kunde inte spara:") for b in bitar)
    assert "Sparat!" in bitar and "Något gick fel" in bitar


def test_utan_ordlista_slapps_allt_igenom(monkeypatch):
    monkeypatch.setattr(sprakkoll, "_ordlistor", lambda: (None, None))
    assert sprakkoll.granska(_app("<p>Tyddig infrastructure</p>")) == []


def test_bara_ui_filer_granskas():
    filer = [{"path": "package.json", "content": '{"description": "Tyddig infrastructure"}'},
             {"path": "vite.config.js", "content": "const x = 'Tyddig infrastructure';"},
             {"path": "src/index.css", "content": "/* Tyddig */"}]
    assert sprakkoll.granska(filer) == []


# --- Granskning med ordlista ----------------------------------------------------------------------
@behover_ordlista
def test_kanda_fel_fran_domarna_flaggas():
    kod = '''
    const alternativ = ['Enkel inloggning', 'Tyddig översikt', 'Snabb handläggning'];
    export default function App() {
      return (<main>
        <p className="header-sub">Boka lokaler, fordon och utrusting</p>
        <p>Vi ansvarar för organisationens infrastructure och service.</p>
        <label>Din namn *</label>
      </main>);
    }'''
    fynd = sprakkoll.granska(_app(kod))
    per_ord = {o: (forslag, fil) for o, forslag, fil in fynd}
    assert per_ord["Tyddig"][0] == "Tydlig"
    assert per_ord["utrusting"][0] == "utrustning"
    assert "infrastructure" in per_ord
    assert per_ord["Din namn"][0] == "Ditt namn"
    assert all(fil == "src/App.jsx" for _, fil in per_ord.values())
    assert len(fynd) == 4


@behover_ordlista
def test_engelska_ui_ord_far_svenska_forslag():
    fynd = sprakkoll.granska(_app("<div><button>Submit</button><button>Cancel</button><p>Loading...</p></div>"))
    per_ord = {o: f for o, f, _ in fynd}
    assert per_ord["Submit"] == "Skicka"
    assert per_ord["Cancel"] == "Avbryt"
    assert per_ord["Loading"] == "Laddar"


@behover_ordlista
def test_inga_falsklarm_pa_korrekt_svenska():
    kod = '''
    const rubriker = ['Mötesrumsbokning', 'Ärendehantering för förvaltningen', 'Nyckeltalsdashboard'];
    export default function App() {
      return (<section>
        <h2>Välkommen till resursbokningen</h2>
        <p>Ladda upp en PDF eller CSV-fil och skicka den via e-post till kommunen.</p>
        <p>Öppettider: Mån–Fre 8–17, Lör–Sön stängt. Öppna Zylofex via IT-avdelningen.</p>
        <input placeholder="Sök bland bokningar" />
        <p>Transkriberingen görs lokalt med KB-Whisper; inga embeddings lämnar servern.</p>
      </section>);
    }'''
    assert sprakkoll.granska(_app(kod)) == []


@behover_ordlista
def test_ett_fynd_per_ord_och_fil():
    filer = [{"path": "src/A.jsx", "content": "<p>Tyddig</p><p>Tyddig igen</p>"},
             {"path": "src/B.jsx", "content": "<p>Tyddig</p>"}]
    fynd = sprakkoll.granska(filer)
    assert sorted(fil for o, _, fil in fynd if o == "Tyddig") == ["src/A.jsx", "src/B.jsx"]


@behover_ordlista
def test_granskningstext_for_lokal_lyft():
    fynd = sprakkoll.granska_detaljer(_app("<p>Boka utrusting</p><button>Save</button>"))
    text = sprakkoll.som_granskningstext(fynd)
    assert '"utrusting" (felstavat?, förslag: utrustning)' in text
    assert '"Save" (engelskt ord, förslag: Spara)' in text
    assert sprakkoll.som_granskningstext([]) == ""


def test_langa_ord_tar_inte_minuter():
    import time
    from app import sprakkoll
    if not sprakkoll.tillganglig():
        return
    sprakkoll._ordlistor()          # inläsningen av ordlistan (1–2 s i CI) ska inte räknas
    t = time.time()
    sprakkoll._sammansatt("användarbehörighetsadministrationen")
    sprakkoll._sammansatt("xqzvbehörighetadministrationsplattformqq")
    assert time.time() - t < 10     # utan cache: 28 s respektive 160 s
