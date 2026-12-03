"""Tester för nyckellagret till det publika API:et (S1, PLAN_Publikt_API_FormAI.md).

Fokus ligger på de egenskaper som är säkerhetslöften, inte bara på att koden går att
köra: klartexten finns bara en gång, hashen läcker inte ut, spärr och utgång biter, och
en nyckel kan inte ges ut utan ägare, klass, scope och tak.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app import api_keys
from app.config import settings


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    """Egen nyckeldatabas per test — inget delat tillstånd mellan testfallen."""
    monkeypatch.setattr(settings, "api_keys_db_path", str(tmp_path / "nycklar.db"))
    api_keys.init_db()


def _issue(**over):
    args = dict(
        consumer="Intranätets AI-widget",
        owner_email="Anna.Andersson@exempelby.se",
        klass="öppen",
        scopes=["ai:chat", "portfolio:read"],
        created_by="permanent.admin@exempelby.se",
    )
    args.update(over)
    return api_keys.issue_key(**args)


# ---------------------------------------------------------------------------
# Utgivning
# ---------------------------------------------------------------------------

def test_utgiven_nyckel_har_ratt_format_och_metadata():
    issued = _issue()
    rec = issued.record

    assert issued.raw_key.startswith(api_keys.KEY_PREFIX)
    # 256 bitar entropi -> urlsafe-strängen är alltid betydligt längre än prefixet.
    assert len(issued.raw_key) > len(api_keys.KEY_PREFIX) + 30
    assert rec["prefix"] == issued.raw_key[: len(api_keys.KEY_PREFIX) + 8]
    assert rec["status"] == api_keys.STATUS_ACTIVE
    assert rec["klass"] == "öppen"
    assert rec["scopes"] == ["ai:chat", "portfolio:read"]
    assert rec["owner_email"] == "anna.andersson@exempelby.se"   # normaliserad
    assert rec["created_by"] == "permanent.admin@exempelby.se"
    assert rec["rate_limit_per_min"] == settings.api_default_rate_limit_per_min
    assert rec["monthly_budget_usd"] == settings.api_default_monthly_budget_usd
    assert rec["last_used_at"] is None


def test_hashen_lamnar_aldrig_lagret():
    """key_hash får inte följa med ut i posten — den går till admin-vyer och loggar."""
    issued = _issue()
    for rec in (issued.record, api_keys.get_key(issued.record["id"]), *api_keys.list_keys()):
        assert "key_hash" not in rec
        # Klartexten ska heller inte råka ligga kvar i något fält.
        assert issued.raw_key not in str(rec)


def test_tva_nycklar_blir_aldrig_lika():
    a, b = _issue(), _issue()
    assert a.raw_key != b.raw_key
    assert a.record["id"] != b.record["id"]


def test_utgangsdatum_sätts_alltid():
    issued = _issue(valid_days=30)
    exp = datetime.fromisoformat(issued.record["expires_at"])
    assert timedelta(days=29) < (exp - datetime.now(timezone.utc)) <= timedelta(days=30)


@pytest.mark.parametrize(
    "kwargs, trasigt",
    [
        ({"scopes": ["ai:chat", "ai:chattt"]}, "scope"),          # stavfel
        ({"scopes": []}, "scope"),                                 # ingen scope
        ({"klass": "hemligstämplad"}, "dataklass"),                # okänd klass
        ({"klass": None}, "dataklass"),                            # ingen klass
        ({"owner_email": "ingen-adress"}, "e-post"),               # ägare utan e-post
        ({"consumer": "   "}, "Konsumentnamn"),                    # namnlös konsument
        ({"created_by": ""}, "created_by"),                        # ingen godkännare
        ({"rate_limit_per_min": 0}, "rate_limit"),                 # tak avstängt
        ({"monthly_budget_usd": 0}, "monthly_budget"),             # inget kostnadstak
        ({"valid_days": 0}, "valid_days"),                         # evig nyckel
        ({"valid_days": 400}, "valid_days"),                       # längre än ett år
    ],
)
def test_utgivning_ar_fail_closed(kwargs, trasigt):
    """Varje ofullständigt beslut ska stoppa utgivningen — inte ge en halv nyckel."""
    with pytest.raises(api_keys.ApiKeyError) as ei:
        _issue(**kwargs)
    assert trasigt.lower() in str(ei.value).lower()
    assert api_keys.list_keys() == []          # inget halvskrivet i lagret


def test_klassen_styr_tillatna_modeller():
    """PLAN §4c: klassen — inte appen — avgör modellvalet.

    'intern' är låst till den lokala modellen (beslut 2026-08-31), 'öppen' får moln.
    """
    intern = api_keys.allowed_models("intern")
    oppen = api_keys.allowed_models("öppen")
    assert intern == ["formai-coder"]
    assert "formai-coder" in oppen and len(oppen) > 1


# ---------------------------------------------------------------------------
# Uppslag
# ---------------------------------------------------------------------------

def test_verify_slapper_igenom_giltig_nyckel_och_stamplar_anvandning():
    issued = _issue()
    res = api_keys.verify(issued.raw_key)
    assert res.ok and res.reason is None
    assert res.record["id"] == issued.record["id"]
    assert res.record["last_used_at"] is not None
    assert api_keys.get_key(issued.record["id"])["last_used_at"] is not None


def test_verify_touch_false_rör_inte_last_used():
    issued = _issue()
    assert api_keys.verify(issued.raw_key, touch=False).ok
    assert api_keys.get_key(issued.record["id"])["last_used_at"] is None


@pytest.mark.parametrize("nyckel, orsak", [
    (None, "malformed"),
    ("", "malformed"),
    ("Bearer formai_live_abc", "malformed"),      # schema-strängen slank med
    ("sk-ant-nagot-annat", "malformed"),          # annan leverantörs format
    (api_keys.KEY_PREFIX, "malformed"),           # bara prefixet
    (api_keys.KEY_PREFIX + "kort", "malformed"),  # kortare än det synliga prefixet
])
def test_verify_avvisar_trasigt_format_utan_db_slag(nyckel, orsak):
    assert api_keys.verify(nyckel).reason == orsak


def test_verify_okand_nyckel_avslojar_inget():
    _issue()
    res = api_keys.verify(api_keys.KEY_PREFIX + "x" * 40)
    assert not res.ok and res.reason == "unknown"
    assert res.record is None          # inget om lagret läcker ut till anroparen


def test_verify_ratt_hash_men_annan_nyckel_ger_inte_traff():
    """Sanity: hashen är hela uppslaget — en nyckel som skiljer sig med ett tecken faller."""
    issued = _issue()
    trasig = issued.raw_key[:-1] + ("A" if issued.raw_key[-1] != "A" else "B")
    assert api_keys.verify(trasig).reason == "unknown"


def test_sparrad_nyckel_slapps_inte_igenom():
    issued = _issue()
    api_keys.revoke_key(issued.record["id"], by="admin@exempelby.se", reason="läckt i en commit")
    res = api_keys.verify(issued.raw_key)
    assert not res.ok and res.reason == "revoked"
    # Spärren ska inte heller stämpla användning — försöket hör till audit-loggen.
    assert api_keys.get_key(issued.record["id"])["last_used_at"] is None


def test_spärr_är_idempotent_och_behåller_första_beslutet():
    issued = _issue()
    första = api_keys.revoke_key(issued.record["id"], by="a@exempelby.se", reason="läckt")
    andra = api_keys.revoke_key(issued.record["id"], by="b@exempelby.se", reason="igen")
    assert andra["revoked_at"] == första["revoked_at"]
    assert andra["revoke_reason"] == "läckt"
    assert andra["revoked_by"] == "a@exempelby.se"


def test_spärr_av_okand_nyckel_ger_none():
    assert api_keys.revoke_key("finns-inte", by="a@exempelby.se") is None


def test_utgangen_nyckel_stangs_av_vid_forsta_anropet():
    """Lat utgång: nyckeln dör på tiden även om svep-jobbet inte hunnit köra."""
    issued = _issue(valid_days=1)
    framtiden = datetime.now(timezone.utc) + timedelta(days=2)
    res = api_keys.verify(issued.raw_key, now=framtiden)
    assert not res.ok and res.reason == "expired"
    # statusen är nu skriven i lagret, inte bara härledd i minnet
    assert api_keys.get_key(issued.record["id"])["status"] == api_keys.STATUS_EXPIRED
    assert api_keys.verify(issued.raw_key).reason == "expired"


def test_has_scope_ar_fail_closed():
    issued = _issue(scopes=["ai:chat"])
    rec = api_keys.verify(issued.raw_key).record
    assert api_keys.has_scope(rec, "ai:chat")
    assert api_keys.has_scope(rec, "AI:Chat")           # skiftläge spelar ingen roll
    assert not api_keys.has_scope(rec, "ai:image")
    assert not api_keys.has_scope(None, "ai:chat")      # ingen post = nej
    assert not api_keys.has_scope({}, "ai:chat")
    assert not api_keys.has_scope(rec, "")


# ---------------------------------------------------------------------------
# Förvaltning
# ---------------------------------------------------------------------------

def test_list_och_counts_filtrerar():
    a = _issue(owner_email="anna@exempelby.se")
    _issue(owner_email="bo@exempelby.se")
    api_keys.revoke_key(a.record["id"], by="admin@exempelby.se")

    assert len(api_keys.list_keys()) == 2
    assert len(api_keys.list_keys(status=api_keys.STATUS_ACTIVE)) == 1
    assert len(api_keys.list_keys(owner_email="ANNA@exempelby.se")) == 1
    c = api_keys.counts()
    assert c["active"] == 1 and c["revoked"] == 1 and c["total"] == 2


def test_rotation_ger_ny_nyckel_och_overgangsfonster():
    """PLAN §5.4: båda nycklarna fungerar under fönstret, sedan bara den nya."""
    gammal = _issue(valid_days=90)
    ny = api_keys.rotate_key(gammal.record["id"], by="admin@exempelby.se", grace_hours=24)

    assert ny.raw_key != gammal.raw_key
    assert ny.record["rotated_from"] == gammal.record["id"]
    assert ny.record["scopes"] == gammal.record["scopes"]
    assert ny.record["klass"] == gammal.record["klass"]
    assert ny.record["rate_limit_per_min"] == gammal.record["rate_limit_per_min"]

    g = api_keys.get_key(gammal.record["id"])
    assert g["status"] == api_keys.STATUS_ROTATING
    assert g["rotated_to"] == ny.record["id"]

    # Under fönstret: båda giltiga.
    assert api_keys.verify(gammal.raw_key).ok
    assert api_keys.verify(ny.raw_key).ok

    # Efter fönstret: bara den nya.
    efter = datetime.now(timezone.utc) + timedelta(hours=25)
    assert api_keys.verify(gammal.raw_key, now=efter).reason == "expired"
    assert api_keys.verify(ny.raw_key, now=efter).ok


def test_rotation_forlanger_inte_en_nyckel_som_snart_gar_ut():
    """En nyckel som gick ut i morgon får inte leva längre av att roteras."""
    gammal = _issue(valid_days=1)
    api_keys.rotate_key(gammal.record["id"], by="admin@exempelby.se", grace_hours=240)
    g = api_keys.get_key(gammal.record["id"])
    assert datetime.fromisoformat(g["expires_at"]) <= datetime.fromisoformat(
        gammal.record["expires_at"]
    )


def test_rotation_av_sparrad_eller_okand_nyckel_nekas():
    issued = _issue()
    api_keys.revoke_key(issued.record["id"], by="admin@exempelby.se")
    with pytest.raises(api_keys.ApiKeyError):
        api_keys.rotate_key(issued.record["id"], by="admin@exempelby.se")
    with pytest.raises(api_keys.ApiKeyError):
        api_keys.rotate_key("finns-inte", by="admin@exempelby.se")


def test_sweep_markerar_utgangna(monkeypatch):
    monkeypatch.setattr(settings, "api_unused_revoke_days", 0)     # bara utgångsregeln
    issued = _issue(valid_days=1)
    res = api_keys.sweep(now=datetime.now(timezone.utc) + timedelta(days=2))
    assert res["expired"] == [issued.record["id"]]
    assert api_keys.get_key(issued.record["id"])["status"] == api_keys.STATUS_EXPIRED


def test_sweep_sparrar_oanvand_nyckel(monkeypatch):
    """Aldrig hämtad nyckel räknas från created_at — annars levde den för evigt."""
    monkeypatch.setattr(settings, "api_unused_revoke_days", 90)
    issued = _issue(valid_days=365)
    res = api_keys.sweep(now=datetime.now(timezone.utc) + timedelta(days=91))
    assert res["auto_revoked_unused"] == [issued.record["id"]]
    rec = api_keys.get_key(issued.record["id"])
    assert rec["status"] == api_keys.STATUS_REVOKED
    assert rec["revoked_by"] == "system" and "oanvänd" in rec["revoke_reason"]


def test_sweep_ror_inte_en_nyckel_som_anvands(monkeypatch):
    """Tystnaden räknas från senaste användningen — 89 dagar är inte 90."""
    monkeypatch.setattr(settings, "api_unused_revoke_days", 90)
    issued = _issue(valid_days=365)
    api_keys.verify(issued.raw_key)                                # används i dag
    res = api_keys.sweep(now=datetime.now(timezone.utc) + timedelta(days=89))
    assert res["expired"] == [] and res["auto_revoked_unused"] == []
    assert api_keys.get_key(issued.record["id"])["status"] == api_keys.STATUS_ACTIVE


def test_sweep_ar_idempotent(monkeypatch):
    monkeypatch.setattr(settings, "api_unused_revoke_days", 0)
    _issue(valid_days=1)
    framtiden = datetime.now(timezone.utc) + timedelta(days=2)
    assert api_keys.sweep(now=framtiden)["expired_antal"] == 1
    assert api_keys.sweep(now=framtiden)["expired_antal"] == 0      # inget dubbelarbete


def test_expiring_soon_ger_underlag_for_paminnelser():
    snart = _issue(valid_days=10)
    _issue(valid_days=300)
    lista = api_keys.expiring_soon(days=30)
    assert [r["id"] for r in lista] == [snart.record["id"]]
    assert lista[0]["dagar_kvar"] in (9, 10)


def test_expiring_soon_hoppar_over_sparrade():
    issued = _issue(valid_days=10)
    api_keys.revoke_key(issued.record["id"], by="admin@exempelby.se")
    assert api_keys.expiring_soon(days=30) == []


def test_scope_katalogen_matchar_planen():
    """Vaktar mot att en scope smyger in i koden utan att stå i PLAN §6."""
    assert set(api_keys.VALID_SCOPES) == {
        "ai:chat", "ai:embed", "ai:image", "text:transcribe",
        "portfolio:read", "portfolio:write", "classify", "mcp",
    }
    assert all(beskrivning for beskrivning in api_keys.VALID_SCOPES.values())
