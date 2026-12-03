"""Varje policy-serverad sida måste finnas i Traefik-routern.

**Fällan det här testet finns för.** forma-ui har en catch-all som svarar
`index.html` på allt som inte matchar en mer specifik router. Glömmer man lägga
till en ny policy-sida i `traefik.http.routers.policy.rule` blir symptomet inte
ett 404 — det blir att **SPA:ns startsida visas i stället för sidan**, och det
ser ut som att sidan är trasig eller att länken pekar fel.

Hänt två gånger: `/registry` (som `PathPrefix('/register')` inte täcker, därav
`PathRegexp` i regeln) och `/moten` 2026-09-08, upptäckt först av beställaren i
webbläsaren efter att allt annat verifierats grönt.

Testet läser compose-filen i repo-roten. Körs sviten inne i containern finns den
inte — då hoppas testet över i stället för att falla på fel grund.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app import funktioner

COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def _policy_regeln(router: str = "policy") -> str:
    for rad in COMPOSE.read_text(encoding="utf-8").splitlines():
        if f"traefik.http.routers.{router}.rule=" in rad:
            return rad
    raise AssertionError(f"Hittade ingen {router}-router i docker-compose.yml")


# Funktioner som med flit BARA finns i den öppna delen (skapa.formai.example, routern
# `policy-skapa`) och alltså INTE ska stå i forma-hostens regel.
BARA_SKAPA = {"/bevakning"}


@pytest.mark.skipif(not COMPOSE.exists(), reason="compose-filen finns inte i containern")
def test_alla_funktionssidor_finns_i_policy_routern():
    """En funktion med egen sidväg som inte står i routern blir SPA:ns startsida."""
    regel = _policy_regeln()
    saknas = [
        f["sidvag"]
        for f in funktioner.FUNKTIONER
        if f.get("sidvag") and f["sidvag"] not in BARA_SKAPA
        and f"PathPrefix(`{f['sidvag']}`)" not in regel
    ]
    assert not saknas, (
        f"Dessa sidor saknas i traefik.http.routers.policy.rule: {saknas}. "
        "Utan dem svarar forma-ui:s catch-all med index.html och sidan ser tom "
        "eller fel ut i stället för att ge 404."
    )


@pytest.mark.skipif(not COMPOSE.exists(), reason="compose-filen finns inte i containern")
def test_oppna_delens_sidor_finns_bara_pa_skapa():
    """Omvärldsbevakningen hör till den öppna delen (beslut 2026-09-30): den ska finnas
    på skapa-hosten, och INTE på forma-hosten där den säkra delen bor."""
    skapa, forma = _policy_regeln("policy-skapa"), _policy_regeln()
    for vag in BARA_SKAPA:
        assert f"PathPrefix(`{vag}`)" in skapa
        assert f"PathPrefix(`{vag}`)" not in forma


@pytest.mark.skipif(not COMPOSE.exists(), reason="compose-filen finns inte i containern")
def test_moten_finns_i_routern():
    """Uttrycklig rad för Lyssna — den som gick fel 2026-09-08."""
    assert "PathPrefix(`/moten`)" in _policy_regeln()


# API-sökvägar som INTE motsvarar någon funktion i FUNKTIONER och som testet
# ovan därför inte ser. En ny sådan syns inte som 404 utan som SPA:ns startsida,
# och i ett JSON-anrop som "Unexpected token '<'" — precis det beställaren fick
# 2026-09-08. Lägger du till en ny toppnivå-sökväg: skriv in den här också.
EXTRA_API_VAGAR = [
    "/lyssnagrupp",     # Lyssna-gruppen (admin-API)
    "/admins",          # hantera admins
    "/funktioner",      # funktionsflaggor
    "/consents",        # samtycken
    "/vem-ar-jag",      # testsida SSO + Graph (bara en person, 404 för andra)
]


@pytest.mark.skipif(not COMPOSE.exists(), reason="compose-filen finns inte i containern")
def test_api_vagar_utan_egen_funktion_finns_ocksa_i_routern():
    """FUNKTIONER-testet fångar bara sidor som hör till en funktion. Ett rent
    API som `/lyssnagrupp` har ingen `sidvag` och slinker därför igenom — tills
    någon upptäcker att admin-sidan inte kan spara."""
    regel = _policy_regeln()
    saknas = [v for v in EXTRA_API_VAGAR if f"PathPrefix(`{v}`)" not in regel]
    assert not saknas, (
        f"Dessa API-sökvägar saknas i traefik.http.routers.policy.rule: {saknas}."
    )


def test_tjanster_pa_flera_nat_sager_vilket_traefik_ska_anvanda():
    """2026-10-02: app-sandbox låg på formai-net + pii-net utan `traefik.docker.network`.
    Traefik valde ibland pii-net-adressen (internal, Traefik ligger inte där) → 30 s väntan
    → Cloudflare 504 när en användare öppnade sin app. Varje Traefik-exponerad tjänst på
    mer än ett nät MÅSTE säga vilket nät Traefik ska nå den på — i bas-filen eller i en
    deploy-överlagring (compose slår ihop dem)."""
    import yaml

    filer = [COMPOSE] + sorted((COMPOSE.parent / "deploy").glob("*/compose*.yml"))
    tjanster: dict[str, dict] = {}
    for f in filer:
        for namn, s in ((yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("services") or {}).items():
            t = tjanster.setdefault(namn, {"nat": set(), "etiketter": {}})
            nat = s.get("networks") or []
            t["nat"].update(nat if isinstance(nat, list) else nat.keys())
            et = s.get("labels") or []
            if isinstance(et, dict):
                t["etiketter"].update(et)
            else:
                t["etiketter"].update(str(x).split("=", 1) for x in et if "=" in str(x))
    saknas = [n for n, t in tjanster.items()
              if t["etiketter"].get("traefik.enable") == "true" and len(t["nat"]) > 1
              and "traefik.docker.network" not in t["etiketter"]]
    assert not saknas, f"lägg till traefik.docker.network=formai_formai-net på: {saknas}"
