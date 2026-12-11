"""Bildläget i promptrutan: klassningsvisning och grinden i POST /images.

Bildskaparen flyttade in i promptrutan som ett tredje läge bredvid Bygg och Chatta.
Det som gör bild annorlunda än de andra två: **det finns ingen lokal bildmodell**.
Husets regel är att persondata bara får mötas av den lokala modellen — när det inte
finns någon lokal väg blir svaret nej, inte "moln ändå".

Två saker måste därför hålla ihop, och det är dem testerna vaktar:

1. Förhandsvisningen i rutan säger nej INNAN användaren trycker (och innan kostnaden).
2. `POST /images` säger nej också. Utan den andra halvan är visningen bara dekoration
   — och en klassningsvisning som säger nej medan endpointen säger ja är värre än
   ingen visning alls.
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from app import funktioner
from app.config import settings
from app.routers import classification as klass_rutt
from app.routers import core

PERSONDATA = "Ett porträtt av en medborgare med namn och personnummer på en skylt"
NEUTRAL = "En akvarell av Exempelbys hamn i soluppgång"


@pytest.fixture(autouse=True)
def _flaggfil(tmp_path, monkeypatch):
    """Egen flaggfil: bildläget grindas av funktionsflaggan och får inte läcka mellan test."""
    monkeypatch.setattr(settings, "funktioner_path", str(tmp_path / "_funktioner.json"))


def _forhandsvisa(text: str) -> dict:
    return asyncio.run(klass_rutt.classification_forhandsvisning(
        klass_rutt.ForhandsReq(text=text, lage="bild")))


# --- Klassningsvisningen ------------------------------------------------------

def test_bildlage_sager_moln_inte_lokalt():
    """Bilden ritas alltid i molnet. Säger visningen "lokalt" har den ljugit om
    var beskrivningen hamnar."""
    d = _forhandsvisa(NEUTRAL)
    assert d["blockerad"] is False
    assert d["lokal"] is False
    assert d["modell"] == settings.image_model


def test_bildlage_blockerar_persondata():
    d = _forhandsvisa(PERSONDATA)
    assert d["blockerad"] is True
    assert "molnmodell" in d["orsak"]


def test_tom_text_ger_ingen_visning():
    """Innan man skrivit något ska rutan vara tyst, inte gissa en klass."""
    assert _forhandsvisa("")["klass"] is None


# --- Grinden i endpointen -----------------------------------------------------

def _images(prompt: str) -> dict:
    return asyncio.run(core.images(
        core.ImageReq(prompt=prompt),
        x_auth_request_email="nagon@exempelby.se",
        cf_access_authenticated_user_email=None))


def test_images_blockerar_persondata_utan_att_anropa_molnet(monkeypatch):
    """Grinden ska slå FÖRE gatewayen — annars har beskrivningen redan lämnat huset
    och anropet redan kostat pengar."""
    anrop = []

    async def _fusk(*a, **kw):
        anrop.append(a)
        return {"data": []}

    monkeypatch.setattr(core.gateway, "generate_image", _fusk)
    svar = _images(PERSONDATA)
    assert svar["ok"] is False and svar["blocked"] is True
    assert not anrop, "bildmodellen anropades trots persondata i prompten"


def test_images_slapper_igenom_neutral_prompt(monkeypatch):
    async def _fusk(prompt, size="1024x1024", n=1, user_email=None):
        return {"data": [{"b64_json": "AAAA"}]}

    monkeypatch.setattr(core.gateway, "generate_image", _fusk)
    svar = _images(NEUTRAL)
    assert svar["ok"] is True and svar["ai_generated"] is True
    assert svar["disclosure"], "AI-märkningen måste följa med till klienten"


def test_images_kostnaden_bokas_pa_sso_identiteten(monkeypatch):
    """Kostnaden följer den inloggade (X-Auth-Request-Email), aldrig Cf-Access-headern,
    som bara kan komma från klienten sedan Cloudflare Access kopplades bort."""
    bokad = []

    async def _fusk(prompt, size="1024x1024", n=1, user_email=None):
        bokad.append(user_email)
        return {"data": [{"b64_json": "AAAA"}]}

    monkeypatch.setattr(core.gateway, "generate_image", _fusk)
    asyncio.run(core.images(core.ImageReq(prompt=NEUTRAL), x_auth_request_email="nagon@exempelby.se",
                            cf_access_authenticated_user_email="annan@exempelby.se"))
    asyncio.run(core.images(core.ImageReq(prompt=NEUTRAL), x_auth_request_email=None,
                            cf_access_authenticated_user_email="annan@exempelby.se"))
    assert bokad == ["nagon@exempelby.se", None]


def test_images_ar_stangd_nar_funktionen_ar_avstangd(monkeypatch):
    """Bildläget i promptrutan anropar /images direkt — grinden måste sitta här."""
    monkeypatch.setattr(core.gateway, "generate_image", None)  # får inte nås
    funktioner.satt("bild", False)
    with pytest.raises(HTTPException) as e:
        _images(NEUTRAL)
    assert e.value.status_code == 404
