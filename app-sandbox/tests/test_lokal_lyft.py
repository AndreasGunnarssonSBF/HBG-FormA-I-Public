"""Hjälpen till den lokala byggmodellen (lokal_lyft.py): plan före koden, granskning efter, sampling.

Det som måste hålla:
  * Allt är av som standard – bygget ser ut exakt som förut.
  * Planen och granskningen går ALDRIG till en molnmodell: de görs bara när bygget redan går till den
    lokala modellen, och med samma modell. Klassningen och var data får ta vägen ändras inte.
  * Bara nya appar får plan och granskning; en ändring i en befintlig app går som förut.
  * Ett fel i planen eller granskningen fäller aldrig bygget.
"""
import asyncio
import json

from app import generate, lokal_lyft
from app.config import settings

APP = '<boltArtifact id="a" title="A"><boltAction type="file" filePath="src/App.jsx">export default 1</boltAction></boltArtifact>'
LAGAD = 'Rättar texten. <boltAction type="file" filePath="src/App.jsx">export default 2</boltAction>'


class _Resp:
    status_code = 200

    def __init__(self, text):
        self._t = text

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": self._t}, "finish_reason": "stop"}]}


class _Stream:
    status_code = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def aiter_lines(self):
        yield "data: " + json.dumps({"choices": [{"delta": {"content": APP}}]})
        yield "data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]})
        yield "data: [DONE]"


def _koppla(monkeypatch, modell="formai-coder", plan="KRAV\n1. Visa en sak som beställningen vill ha.\n" * 3,
            granskning=LAGAD, granskning_fel=False):
    logg = {"post": [], "stream": []}

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None, headers=None):
            if not str(url).endswith("/chat/completions"):
                # PII-maskningen före ett molnanrop (pii.py) – inte ett modellanrop.
                return _Resp("")
            logg["post"].append(json)
            if any(k in str(json["messages"][-1]["content"]) for k in ("Granska nu appen", "Rätta det som de lokala")):
                if granskning_fel:
                    raise RuntimeError("gatewayen svarar inte")
                return _Resp(granskning)
            return _Resp(plan)

        def stream(self, method, url, json=None, headers=None):
            logg["stream"].append(json)
            return _Stream()

    async def fake_effective(description, requested, requested_class=None, etiketter=None, project_id=None):
        return modell, ("öppen" if modell != "formai-coder" else "intern")

    monkeypatch.setattr(generate, "_effective_model", fake_effective)
    monkeypatch.setattr(generate.httpx, "AsyncClient", lambda *a, **kw: _Client())
    monkeypatch.setattr(lokal_lyft.httpx, "AsyncClient", lambda *a, **kw: _Client())
    monkeypatch.setattr(generate.obslog, "log_event", lambda *a, **kw: "eid")
    return logg


def _kor(**kw) -> list[dict]:
    async def _run():
        ut = []
        async for c in generate.generate_sse(prompt="Bygg en bokningsapp", model=kw.pop("model", "formai-coder"),
                                             app_id="p1", user="a@exempelby.se", **kw):
            if c.startswith("data: "):
                ut.append(json.loads(c[6:]))
        return ut
    return asyncio.run(_run())


def _filer(ev):
    return {e["path"]: e["content"] for e in ev if e.get("type") == "file"}


def _satt(monkeypatch, plan="", gransk=False, sampling="", tillagg=False):
    monkeypatch.setattr(settings, "lokal_recept", False)
    monkeypatch.setattr(settings, "lokal_sprakkoll", False)
    monkeypatch.setattr(settings, "lokal_kodkoll", False)
    monkeypatch.setattr(settings, "lokal_bygg_resonemang", "")
    monkeypatch.setattr(settings, "lokal_planering", plan)
    monkeypatch.setattr(settings, "lokal_granskning", gransk)
    monkeypatch.setattr(settings, "lokal_bygg_sampling", sampling)
    monkeypatch.setattr(settings, "lokal_tillagg", tillagg)


def test_av_som_standard_bygget_som_forut(monkeypatch):
    _satt(monkeypatch)
    logg = _koppla(monkeypatch)
    ev = _kor()
    assert logg["post"] == []
    assert logg["stream"][0]["temperature"] == 0.2
    assert "BYGGPLAN" not in logg["stream"][0]["messages"][-1]["content"]
    assert "EXTRA REGLER" not in logg["stream"][0]["messages"][0]["content"]
    assert _filer(ev) == {"src/App.jsx": "export default 1"}


def test_planen_gors_lokalt_och_foljer_med_bygget(monkeypatch):
    _satt(monkeypatch, plan="low")
    logg = _koppla(monkeypatch)
    _kor()
    assert len(logg["post"]) == 1
    p = logg["post"][0]
    assert p["model"] == "formai-coder" and p["reasoning_effort"] == "low"
    assert "Skriv INGEN kod nu" in p["messages"][-1]["content"]
    assert "BYGGPLAN" in logg["stream"][0]["messages"][-1]["content"]


def test_stegen_syns_for_anvandaren_och_start_kommer_forst(monkeypatch):
    """Under planen och granskningen strömmas inga tokens. 'steg' berättar vad som pågår,
    och 'start' (med klassen) kommer före planen så att köbeskedet kan ersättas."""
    _satt(monkeypatch, plan="low", gransk=True)
    _koppla(monkeypatch)
    ev = _kor()
    typer = [e["type"] for e in ev]
    assert typer.index("start") < typer.index("steg")
    steg = [e for e in ev if e["type"] == "steg"]
    assert [s["steg"] for s in steg] == ["planerar", "granskar"]
    assert all(s["text"] == lokal_lyft.STEG_TEXT[s["steg"]] for s in steg)
    forsta_token = typer.index("token")
    assert typer.index("steg") < forsta_token
    granskar = typer.index("steg", forsta_token)
    assert granskar < typer.index("file")
    start = ev[typer.index("start")]
    assert start["klass"] == "intern" and start["model"] == "formai-coder"
    # Texten är för användaren: inga modell- eller leverantörsnamn.
    for s in steg:
        assert not any(n in s["text"].lower() for n in ("claude", "qwen", "formai-coder", "modell"))


def test_inga_steg_utan_lokal_hjalp(monkeypatch):
    _satt(monkeypatch, plan="low", gransk=True)
    _koppla(monkeypatch, modell="formai-frontier")
    assert not any(e["type"] == "steg" for e in _kor(model="formai-frontier"))


def test_molnmodell_far_varken_plan_eller_granskning(monkeypatch):
    """Golvet: hjälpen gäller bara byggen som redan går till den lokala modellen."""
    _satt(monkeypatch, plan="low", gransk=True, sampling="qwen", tillagg=True)
    logg = _koppla(monkeypatch, modell="formai-frontier")
    _kor(model="formai-frontier")
    assert logg["post"] == []
    s = logg["stream"][0]
    assert s["model"] == "formai-frontier" and s["temperature"] == 0.2 and "extra_body" not in s
    assert "EXTRA REGLER" not in s["messages"][0]["content"]


def test_granskningen_skriver_om_filerna_fore_leverans(monkeypatch):
    _satt(monkeypatch, gransk=True)
    logg = _koppla(monkeypatch)
    ev = _kor()
    assert _filer(ev) == {"src/App.jsx": "export default 2"}
    g = logg["post"][-1]
    assert g["model"] == "formai-coder"
    assert g["messages"][-2] == {"role": "assistant", "content": APP}


def test_granskning_ok_behaller_filerna(monkeypatch):
    _satt(monkeypatch, gransk=True)
    _koppla(monkeypatch, granskning="OK")
    assert _filer(_kor()) == {"src/App.jsx": "export default 1"}


def test_fel_i_granskningen_faller_inte_bygget(monkeypatch):
    _satt(monkeypatch, plan="none", gransk=True)
    _koppla(monkeypatch, granskning_fel=True)
    ev = _kor()
    assert _filer(ev) == {"src/App.jsx": "export default 1"}
    assert not any(e.get("type") == "error" for e in ev)


def test_andring_i_befintlig_app_far_ingen_plan(monkeypatch):
    _satt(monkeypatch, plan="low", gransk=True)
    logg = _koppla(monkeypatch)
    _kor(messages=[{"role": "user", "content": "Bygg en bokningsapp"},
                   {"role": "assistant", "content": APP},
                   {"role": "user", "content": "Gör knappen blå"}])
    assert logg["post"] == []


def test_sampling_och_regler_for_lokala_byggen(monkeypatch):
    _satt(monkeypatch, sampling="qwen", tillagg=True)
    logg = _koppla(monkeypatch)
    _kor()
    s = logg["stream"][0]
    assert s["temperature"] == 0.7 and s["top_p"] == 0.8 and s["extra_body"]["top_k"] == 20
    assert "EXTRA REGLER" in s["messages"][0]["content"]


def test_sampling_forval_och_json():
    assert lokal_lyft.sampling("") == {}
    assert lokal_lyft.sampling("okänt") == {}
    assert lokal_lyft.sampling('{"temperature": 0.5}') == {"temperature": 0.5}
    a = lokal_lyft.sampling("qwen")
    a["extra_body"]["top_k"] = 99
    assert lokal_lyft.sampling("qwen")["extra_body"]["top_k"] == 20   # förvalet ändras inte


def test_sampling_slapper_bara_samplingnycklar():
    """Ett felskrivet JSON-värde får aldrig byta modell eller ta bort maskningen."""
    d = lokal_lyft.sampling('{"model": "formai-cloud", "guardrails": [], "messages": [], "temperature": 0.5, '
                            '"extra_body": {"top_k": 5, "api_base": "x"}}')
    assert d == {"temperature": 0.5, "extra_body": {"top_k": 5}}


def test_granskade_filer_hamnar_i_historiken(monkeypatch):
    """Webbläsaren sparar token-texten som historik: de rättade filerna måste stå sist där."""
    _satt(monkeypatch, gransk=True)
    _koppla(monkeypatch)
    ev = _kor()
    text = "".join(e["text"] for e in ev if e.get("type") == "token")
    assert text.rindex("export default 2") > text.rindex("export default 1")


def test_sla_ihop_ersatter_och_lagger_till():
    ut = lokal_lyft.sla_ihop([{"path": "a", "content": "1"}, {"path": "b", "content": "1"}],
                             [{"path": "b", "content": "2"}, {"path": "c", "content": "3"}])
    assert [(f["path"], f["content"]) for f in ut] == [("a", "1"), ("b", "2"), ("c", "3")]


def test_recepten_valjs_pa_hela_ord_och_foljer_med_lokala_byggen(monkeypatch):
    assert lokal_lyft.valj_recept("Bygg en app för resursbokning med veckovy") == ["bokning"]
    assert lokal_lyft.valj_recept("Bokashi-kompost för nybörjare") == []     # delsträng är inte ord
    _satt(monkeypatch)
    monkeypatch.setattr(settings, "lokal_recept", True)
    logg = _koppla(monkeypatch)
    _kor()
    assert "BYGGRECEPT" in logg["stream"][0]["messages"][0]["content"]


def test_recept_aldrig_till_molnmodell(monkeypatch):
    _satt(monkeypatch)
    monkeypatch.setattr(settings, "lokal_recept", True)
    logg = _koppla(monkeypatch, modell="formai-frontier")
    _kor(model="formai-frontier")
    assert "BYGGRECEPT" not in logg["stream"][0]["messages"][0]["content"]


def test_sprakfynd_ger_egen_sprakrunda_nar_granskningen_ar_av(monkeypatch):
    from app import sprakkoll
    _satt(monkeypatch)
    monkeypatch.setattr(settings, "lokal_sprakkoll", True)
    monkeypatch.setattr(sprakkoll, "granska_detaljer",
                        lambda filer, **kw: [{"ord": "Tyddig", "forslag": "Tydlig", "typ": "stavning", "fil": "src/App.jsx"}])
    logg = _koppla(monkeypatch, granskning=LAGAD)
    ev = _kor()
    assert len(logg["post"]) == 1
    instr = logg["post"][0]["messages"][-1]["content"]
    assert "Rätta det som de lokala" in instr and "Tyddig" in instr and "Granska nu appen" not in instr
    assert _filer(ev) == {"src/App.jsx": "export default 2"}


def test_inga_sprakfynd_ingen_extra_runda(monkeypatch):
    from app import sprakkoll
    _satt(monkeypatch)
    monkeypatch.setattr(settings, "lokal_sprakkoll", True)
    monkeypatch.setattr(sprakkoll, "granska_detaljer", lambda filer, **kw: [])
    logg = _koppla(monkeypatch)
    _kor()
    assert logg["post"] == []


def test_tankande_i_bygget_bara_lokalt_och_med_hogre_tak(monkeypatch):
    _satt(monkeypatch)
    monkeypatch.setattr(settings, "lokal_bygg_resonemang", "low")
    logg = _koppla(monkeypatch)
    _kor()
    s = logg["stream"][0]
    assert s["reasoning_effort"] == "low"
    assert s["max_tokens"] == generate.build_max_tokens("formai-coder") + lokal_lyft.RESONEMANG_EXTRA_TOKENS
    logg = _koppla(monkeypatch, modell="formai-frontier")
    _kor(model="formai-frontier")
    assert "reasoning_effort" not in logg["stream"][0]


def test_kodfynd_och_sprakfynd_i_samma_runda(monkeypatch):
    from app import kodkoll, sprakkoll
    _satt(monkeypatch)
    monkeypatch.setattr(settings, "lokal_sprakkoll", True)
    monkeypatch.setattr(settings, "lokal_kodkoll", True)
    monkeypatch.setattr(sprakkoll, "granska_detaljer",
                        lambda filer, **kw: [{"ord": "Tyddig", "forslag": "Tydlig", "typ": "stavning", "fil": "src/App.jsx"}])
    monkeypatch.setattr(kodkoll, "granska", lambda filer, **kw: [
        {"regel": "datum-iso", "fil": "src/App.jsx", "rad": 3, "utdrag": "toISOString().slice(0,10)", "rad_text": ""}])
    logg = _koppla(monkeypatch, granskning=LAGAD)
    _kor()
    assert len(logg["post"]) == 1
    instr = logg["post"][0]["messages"][-1]["content"]
    assert "Tyddig" in instr and "datum-iso" in instr


def test_kodkollen_ar_lokal_och_fangar_datumfelet():
    from app import kodkoll
    f = kodkoll.granska([{"path": "src/App.jsx", "content":
                          "export default function App(){ const d = new Date().toISOString().slice(0,10); return <p>{d}</p> }"}])
    assert any(x["regel"] == "datum-iso" for x in f)


def test_andring_i_befintlig_app_far_varken_regler_recept_sampling_eller_tankande(monkeypatch):
    _satt(monkeypatch, sampling="qwen", tillagg=True)
    monkeypatch.setattr(settings, "lokal_recept", True)
    monkeypatch.setattr(settings, "lokal_bygg_resonemang", "low")
    logg = _koppla(monkeypatch)
    _kor(messages=[{"role": "user", "content": "Bygg en bokningsapp"},
                   {"role": "assistant", "content": APP},
                   {"role": "user", "content": "Gör knappen blå"}])
    s = logg["stream"][0]
    sys_text = s["messages"][0]["content"]
    assert "EXTRA REGLER" not in sys_text and "BYGGRECEPT" not in sys_text   # (ändringsreceptet är kort och avsiktligt)
    assert "presence_penalty" not in s and "reasoning_effort" not in s and s["temperature"] == 0.2


def test_okant_tankevarde_skickas_inte(monkeypatch):
    _satt(monkeypatch)
    monkeypatch.setattr(settings, "lokal_bygg_resonemang", "true")
    logg = _koppla(monkeypatch)
    _kor()
    assert "reasoning_effort" not in logg["stream"][0]


def test_andring_far_bara_andringsreceptet(monkeypatch):
    _satt(monkeypatch)
    monkeypatch.setattr(settings, "lokal_recept", True)
    logg = _koppla(monkeypatch)
    _kor(messages=[{"role": "user", "content": "Bygg en bokningsapp"},
                   {"role": "assistant", "content": APP},
                   {"role": "user", "content": "Gör knappen blå"}])
    sys_text = logg["stream"][0]["messages"][0]["content"]
    assert "ÄNDRINGSRECEPT" in sys_text and "BYGGRECEPT" not in sys_text
    logg = _koppla(monkeypatch, modell="formai-frontier")
    _kor(model="formai-frontier", messages=[{"role": "user", "content": "Bygg en bokningsapp"},
                                          {"role": "assistant", "content": APP},
                                          {"role": "user", "content": "Gör knappen blå"}])
    assert "ÄNDRINGSRECEPT" not in logg["stream"][0]["messages"][0]["content"]
