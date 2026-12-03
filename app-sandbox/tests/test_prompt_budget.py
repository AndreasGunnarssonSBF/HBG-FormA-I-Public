"""Enhetstester för promptbudgeten i generate_sse (gen-fail-fixen).

Bakgrund: ett inklistrat intervjuunderlag gav en 24k-tokens prompt i gatewayens
32k-fönster → modellen svarade i löptext och bygget producerade NOLL filer
(FORMA_OBS gen-fail 2026-07-03). Servern ska nu säga ifrån RAKT UT i stället för
att skicka iväg ett anrop som ändå inte kan lyckas.

Offline & synkrona (samma stil som övriga tester): ingen gateway anropas —
budgetkollen ligger före allt nätverk, och i det negativa fallet stängs nätet av
genom att httpx.AsyncClient byts ut mot en som alltid felar."""
import asyncio
import json

from app import generate as gen_mod
from app.generate import (
    MAX_USER_CHARS,
    MAX_USER_CHARS_ABSOLUTE,
    generate_sse,
    max_user_chars,
)


def _collect(gen) -> list[dict]:
    """Kör SSE-generatorn till slut och returnera de avkodade händelserna."""
    async def _run() -> list[dict]:
        out: list[dict] = []
        async for chunk in gen:
            for line in chunk.splitlines():
                if line.startswith("data: "):
                    out.append(json.loads(line[len("data: "):]))
        return out
    return asyncio.run(_run())


class _DeadClient:
    """httpx.AsyncClient-ersättare som gör varje nätanrop till ett omedelbart fel →
    testerna kan aldrig råka nå policy eller gatewayen."""
    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, *a, **kw):
        raise OSError("nätverk avstängt i test")

    def stream(self, *a, **kw):
        raise OSError("nätverk avstängt i test")


def test_for_lang_prompt_ger_fel_utan_gateway_anrop():
    events = _collect(generate_sse("x" * (MAX_USER_CHARS + 1), "formai-coder"))
    assert len(events) == 1
    assert events[0]["type"] == "error"
    assert "för långt" in events[0]["message"]
    assert "error_id" in events[0]
    # Inget start-event → vi kom aldrig fram till modell-anropet.
    assert not [e for e in events if e["type"] == "start"]


def test_lang_historik_fäller_INTE_bygget(monkeypatch):
    """ÄNDRAT 2026-09-25. Förr gällde budgeten allt användarinnehåll, historiken med —
    och då fick den som byggt vidare på sin app ett fel hon omöjligt kunde åtgärda:
    *"Ditt underlag är för långt (382 086 tecken) … korta ner texten"* efter att ha
    skrivit två meningar. Tecknen var appens egen kod i tidigare svar.

    Nu beskärs historiken i stället, och användaren får veta det."""
    monkeypatch.setattr(gen_mod.httpx, "AsyncClient", _DeadClient)
    half = MAX_USER_CHARS // 2 + 10
    msgs = [{"role": "user", "content": "y" * half},
            {"role": "assistant", "content": "z" * half},
            {"role": "user", "content": "gör knappen blå"}]
    events = _collect(generate_sse("", "formai-coder", messages=msgs))
    assert not [e for e in events
                if e["type"] == "error" and "för långt" in (e.get("message") or "")],         "en kort fråga i ett långt samtal ska aldrig fällas"
    start = [e for e in events if e["type"] == "start"]
    assert start, "budgetgrinden ska ha släppt igenom"
    assert "äldsta" in (start[0].get("notis") or ""), "användaren fick ingen förklaring"


def test_egen_text_over_taket_fälls_fortfarande(monkeypatch):
    """Gränsen finns kvar där den GÅR att göra något åt: användarens egen text."""
    monkeypatch.setattr(gen_mod.httpx, "AsyncClient", _DeadClient)
    msgs = [{"role": "user", "content": "x" * (MAX_USER_CHARS_ABSOLUTE + 1)}]
    events = _collect(generate_sse("", "formai-coder", messages=msgs))
    assert events[0]["type"] == "error"
    assert "för långt" in events[0]["message"]


def test_prompt_precis_pa_taket_slapps_igenom(monkeypatch):
    """Gränsfall: exakt på taket ska INTE blockeras (annars är gränsen fel-inställd).
    Nätet är avstängt → körningen faller på gateway-anropet i stället, vilket är
    precis vad vi vill särskilja budget-felet från."""
    monkeypatch.setattr(gen_mod.httpx, "AsyncClient", _DeadClient)
    events = _collect(generate_sse("x" * MAX_USER_CHARS, "formai-coder"))
    assert [e for e in events if e["type"] == "start"], "budgetgrinden ska ha släppt igenom"
    assert not [e for e in events
                if e["type"] == "error" and "för långt" in (e.get("message") or "")]


# ---------------------------------------------------------------------------
# Modellberoende budget: molnmodellernas större fönster får bara tillämpas EFTER
# klassningen. Nedgraderas bygget till lokal modell gäller det lokala taket.
# ---------------------------------------------------------------------------

def _fake_classification(effective_model: str, klass: str, captured: dict | None = None):
    """Ersätter _effective_model så budgetlogiken kan testas utan policy-tjänst.
    Skriver den klassade beskrivningen till `captured` när en dict skickas in."""
    async def _fn(description, requested, requested_class=None, etiketter=None, project_id=None):
        if captured is not None:
            captured["description"] = description
        return effective_model, klass
    return _fn


def test_budgettabellen_ar_konsekvent():
    assert max_user_chars("formai-coder") == MAX_USER_CHARS
    assert max_user_chars("formai-cloud") > MAX_USER_CHARS
    assert max_user_chars("formai-frontier") > max_user_chars("formai-cloud")
    # Fail-safe: okänd/tom modell får ALDRIG en generösare budget än den lokala.
    assert max_user_chars("nagon-ny-modell") == MAX_USER_CHARS
    assert max_user_chars("") == MAX_USER_CHARS
    # Yttre spärren måste rymma det största modelltaket, annars är den fel satt.
    assert MAX_USER_CHARS_ABSOLUTE == max_user_chars("formai-frontier")


def test_oppet_bygge_far_stort_underlag_till_molnet(monkeypatch):
    """Öppet/icke-känsligt → frontier-modellens tak gäller, inte det lokala."""
    monkeypatch.setattr(gen_mod, "_effective_model", _fake_classification("formai-frontier", "öppen"))
    monkeypatch.setattr(gen_mod.httpx, "AsyncClient", _DeadClient)
    stort = "x" * (MAX_USER_CHARS + 50_000)  # sprängde det lokala taket före denna ändring
    events = _collect(generate_sse(stort, "formai-frontier", open_lane=True))
    assert [e for e in events if e["type"] == "start"], "molnlanen ska släppa igenom"
    assert not [e for e in events
                if e["type"] == "error" and "för långt" in (e.get("message") or "")]


def test_nedgraderat_bygge_far_lokala_taket(monkeypatch):
    """Samma stora underlag men klassat som personuppgift → tvingas till formai-coder,
    och då gäller det lokala 60k-taket. Detta är hela poängen med tvåstegskollen:
    den generösa budgeten får inte gälla bara för att användaren BAD om öppen lane."""
    monkeypatch.setattr(gen_mod, "_effective_model",
                        _fake_classification("formai-coder", "personuppgift"))
    monkeypatch.setattr(gen_mod.httpx, "AsyncClient", _DeadClient)
    stort = "x" * (MAX_USER_CHARS + 50_000)
    events = _collect(generate_sse(stort, "formai-frontier", open_lane=True))
    fel = [e for e in events if e["type"] == "error" and "för långt" in (e.get("message") or "")]
    assert fel, "nedgraderat bygge ska stoppas av det lokala taket"
    assert not [e for e in events if e["type"] == "start"]


def test_absoluta_sparren_galler_fore_klassningen(monkeypatch):
    """Över det absoluta taket stoppas anropet INNAN klassningen ens körs — annars
    skulle vi skicka godtyckligt stora payloads vidare."""
    called = {"n": 0}

    async def _boom(*a, **kw):
        called["n"] += 1
        return "formai-frontier", "öppen"

    monkeypatch.setattr(gen_mod, "_effective_model", _boom)
    events = _collect(generate_sse("x" * (MAX_USER_CHARS_ABSOLUTE + 1), "formai-frontier"))
    assert events[0]["type"] == "error" and "för långt" in events[0]["message"]
    assert called["n"] == 0, "klassningen ska inte ha anropats"


def test_hela_underlaget_klassas_inte_bara_borjan(monkeypatch):
    """Regression (steg A): beskrivningen kapades tidigare till 4000 tecken, så
    persondata längre ner i ett långt underlag var OSYNLIG för klassningsgrinden."""
    captured: dict = {}
    monkeypatch.setattr(gen_mod, "_effective_model",
                        _fake_classification("formai-coder", "öppen", captured))
    monkeypatch.setattr(gen_mod.httpx, "AsyncClient", _DeadClient)
    signal = "personnummer"
    prompt = ("a" * 10_000) + signal + ("b" * 5_000)
    _collect(generate_sse(prompt, "formai-frontier", open_lane=True))
    assert signal in captured["description"], "signalen efter tecken 10 000 måste nå klassningen"
    assert len(captured["description"]) >= len(prompt)
