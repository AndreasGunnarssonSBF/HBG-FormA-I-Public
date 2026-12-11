"""Promptbudgeten: vems text är det som är för lång? (2026-09-25)

Rapporterat i drift: en användare bad om en liten ändring i en app hon byggt och fick
*"Ditt underlag är för långt (382 086 tecken — taket är 120 000) … korta ner texten,
eller bifoga underlaget som fil."* Hon hade skrivit två meningar och bifogat ingenting.
Tecknen var appens EGEN KOD, upprepad i varje tidigare svar i samtalet.

Felet var inte taket utan bokföringen: historiken räknades som "ditt underlag", och
rådet gick inte att följa. Ju mer man byggt vidare på sin app, desto säkrare blev det
att man låstes ute från den.
"""
from __future__ import annotations

from app import generate
from test_prompt_budget import _DeadClient, _collect  # tests/ har ingen __init__.py: pytest lägger mappen själv på sys.path


def _tur(roll: str, tecken: int) -> dict:
    return {"role": roll, "content": "x" * tecken}


def test_lang_historik_klipps_i_stallet_for_att_fallas():
    """Marias fall: kort fråga, gigantisk historik. Samtalet ska gå igenom."""
    historik = [_tur("user", 200), _tur("assistant", 150_000),
                _tur("user", 200), _tur("assistant", 150_000),
                _tur("user", 120)]          # den nya frågan
    kvar, bortklippta = generate.besk_historik(historik, prompt="", tak=120_000)
    assert bortklippta > 0, "historiken klipptes inte"
    assert generate._rakna(kvar) <= 120_000
    assert kvar[-1] is historik[-1], "den nya frågan måste alltid vara kvar"


def test_nyaste_turerna_behalls_inte_de_aldsta():
    """Appens nuvarande filer ligger i de SENASTE turerna. Klipper vi fel ände skriver
    modellen om appen från en gammal version."""
    historik = [_tur("user", 10_000), _tur("assistant", 10_000),
                _tur("user", 10_000), _tur("assistant", 10_000)]
    kvar, bortklippta = generate.besk_historik(historik, prompt="", tak=25_000)
    assert bortklippta == 2
    assert kvar == historik[2:]


def test_kort_samtal_ror_vi_inte():
    historik = [_tur("user", 100), _tur("assistant", 500), _tur("user", 50)]
    kvar, bortklippta = generate.besk_historik(historik, prompt="", tak=120_000)
    assert bortklippta == 0
    assert kvar == historik


def test_prompten_raknas_av_fran_budgeten():
    """Ett förstabygge med bilagor: prompten tar plats, historiken får resten."""
    historik = [_tur("assistant", 900)]
    kvar, bortklippta = generate.besk_historik(historik, prompt="y" * 500, tak=1_000)
    assert bortklippta == 1 and kvar == []


def test_tom_historik_kraschar_inte():
    assert generate.besk_historik(None, prompt="hej", tak=1_000) == ([], 0)
    assert generate.besk_historik([], prompt="hej", tak=1_000) == ([], 0)


def test_en_enda_jattetur_klipps_bort_utan_att_hanga():
    """En assistent-tur som ensam är större än taket får inte tas med — och får inte
    heller få funktionen att loopa."""
    historik = [_tur("assistant", 500_000)]
    kvar, bortklippta = generate.besk_historik(historik, prompt="", tak=120_000)
    assert kvar == [] and bortklippta == 1


def test_appen_ryms_inte_avbryter_i_stallet_for_att_bygga_nytt():
    """Den farliga varianten (upptäckt vid verifieringen 2026-09-25).

    Ryms inte ens den senaste assistent-turen — den som bär appens filer — hade
    modellen fått frågan "lägg till ett kort" utan att se en enda rad av appen, och
    byggt en HELT NY app. Användaren hade sett ett lyckat bygge och en app som
    plötsligt saknade allt hon gjort. Bättre att avbryta och säga varför."""
    historik = [_tur("user", 200), _tur("assistant", 191_000),
                _tur("user", 50)]
    kvar, _ = generate.besk_historik(historik, prompt="", tak=120_000)
    assert not any(m["role"] == "assistant" for m in kvar), \
        "förutsättningen för spärren: koden rymdes inte"
    # generate_sse ska då svara med ett fel, inte skicka iväg bygget — se
    # 'appen-ryms-inte' i generate.py.


# ---- Nuläget i stället för historien (2026-09-25) ---------------------------
# Mätningen som vände på problemet: användarens historik var 382 086 tecken —
# hennes app var 18 578. Det var samtalet som var stort, inte appen. Servern har
# källkoden på disk efter varje bygge, så vid en för lång historik skickar vi appens
# NULÄGE i stället för dess historia.

def test_nulaget_byggs_av_appens_filer(tmp_path, monkeypatch):
    from app import nulage
    rot = tmp_path / "app-x" / "_build"
    (rot / "src").mkdir(parents=True)
    (rot / "src" / "App.jsx").write_text("export default function App(){}", encoding="utf-8")
    (rot / "index.html").write_text("<html></html>", encoding="utf-8")
    (rot / "package-lock.json").write_text("x" * 50_000, encoding="utf-8")
    (rot / "node_modules").mkdir()
    (rot / "node_modules" / "skrot.js").write_text("y" * 10_000, encoding="utf-8")
    from app import _common
    monkeypatch.setattr(_common.settings, "apps_dir", str(tmp_path), raising=False)

    kod, antal, utelamnade = nulage.artefakt("app-x", "Min app", 120_000)
    assert antal == 2, "bara appens egna filer ska med"
    assert "node_modules" not in kod and "package-lock" not in kod
    assert 'filePath="src/App.jsx"' in kod
    assert utelamnade == []


def test_nulaget_utelamnar_det_som_inte_ryms(tmp_path, monkeypatch):
    """Ryms inte allt ska användaren få veta VILKA filer som inte kan ändras —
    inte upptäcka det genom att ändringen tyst uteblir."""
    from app import nulage
    rot = tmp_path / "app-y" / "_build"
    rot.mkdir(parents=True)
    (rot / "liten.js").write_text("a" * 100, encoding="utf-8")
    (rot / "stor.js").write_text("b" * 5_000, encoding="utf-8")
    from app import _common
    monkeypatch.setattr(_common.settings, "apps_dir", str(tmp_path), raising=False)

    kod, antal, utelamnade = nulage.artefakt("app-y", "app", 1_000)
    assert antal == 1 and utelamnade == ["stor.js"]
    assert "liten.js" in kod


# ---- Vad som klassas vid en iteration (2026-09-25) --------------------------

def test_appens_egen_klass_ar_ett_golv(monkeypatch):
    """En app klassad personuppgift får aldrig iterera mot moln, hur oskyldig den nya
    frågan än ser ut. Klassen sattes när appen byggdes och står i project.md."""
    from app import generate as g

    async def fake_effective(descr, requested, requested_class, etiketter=None, project_id=None):
        return "formai-frontier", "öppen"          # klassningen av NYA frågan säger öppen
    monkeypatch.setattr(g, "_effective_model", fake_effective)
    monkeypatch.setattr(g, "_dataklass", lambda pid: "personuppgift")

    events = _collect(g.generate_sse("gör knappen blå", "formai-frontier",
                                     app_id="app-p", open_lane=True))
    start = [e for e in events if e["type"] == "start"]
    assert start and start[0]["model"] == g.LOKAL_MODELL, \
        "appens klass ska dra ned modellen till lokalt"


def test_oppen_app_far_behalla_frontier(monkeypatch):
    """Motsatsen måste också gälla, annars är golvet ett tak: en app klassad öppen ska
    INTE dras ned. Det var precis det som hände när hela historiken klassades — appens
    egen text om dataskydd läste som personuppgifter."""
    from app import generate as g

    async def fake_effective(descr, requested, requested_class, etiketter=None, project_id=None):
        return "formai-frontier", "öppen"
    monkeypatch.setattr(g, "_effective_model", fake_effective)
    monkeypatch.setattr(g, "_dataklass", lambda pid: "öppen")
    monkeypatch.setattr(g.httpx, "AsyncClient", _DeadClient)

    events = _collect(g.generate_sse("lägg till ett kort", "formai-frontier",
                                     app_id="app-o", open_lane=True))
    start = [e for e in events if e["type"] == "start"]
    assert start and start[0]["model"] == "formai-frontier"
