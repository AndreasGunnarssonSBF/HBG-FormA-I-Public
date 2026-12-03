"""T-2: förkontrollens registerfråga utan npm. Range-reglerna ska följa node-semver.
Offline — registret ersätts av en fejkad httpx-transport."""
import asyncio

import httpx
import pytest

from app import npmregistry as nr

V = ["0.0.3", "0.1.0", "0.2.5", "1.0.0", "1.2.3", "1.2.9", "1.3.0", "2.0.0-beta.1",
     "2.0.0", "2.1.0", "3.0.0-rc.1"]


def ok(spec):
    return nr.bedom(spec, V, {"latest": "2.1.0", "next": "3.0.0-rc.1"})


@pytest.mark.parametrize("spec,svar", [
    ("", True), ("*", True), ("latest", True), ("next", True),
    ("1.2.3", True), ("v1.2.3", True), ("1.2.4", False), ("=1.2.3", True),
    ("^1.2.3", True), ("^1.4.0", False), ("^2.2.0", False), ("^0.2.0", True), ("^0.3.0", False),
    ("^0.0.3", True), ("^0.0.4", False), ("^0.0.x", True), ("^0.x", True), ("^4", False),
    ("~1.2.4", True), ("~1.3.1", False), ("~1", True), ("~>1.2", True), ("~4", False),
    ("1.x", True), ("1.2.x", True), ("1.4.x", False), ("4.x", False), ("1", True), ("1.4", False),
    (">=2.1.0", True), (">2.1.0", False), (">2.0", True), (">2.1", False), (">1", True), ("<0.0.3", False),
    ("<=0.0.3", True), ("<0.1", True), (">=4 <5", False), (">=1.2.0 <1.3.0", True),
    ("^3 || ^1.2", True), ("^5 || ^4", False), ("1.2.4 - 1.2.8", False), ("1.2.4 - 1.3", True),
    ("1.0.0 - 2", True), (">= 1.2.3", True),
    # Förhandsversioner räknas bara när specen själv nämner en på samma tupel.
    ("^2.0.0-alpha", True), (">=2.2.0", False), ("^3.0.0-rc.0", True), ("^3.0.0", False),
    ("3.0.0-rc.1", True), ("3.0.0-rc.2", False),
    # Inte en range: okänd tagg → kan inte avgöras.
    ("beta", None), ("npm:preact@10", None),
])
def test_bedom(spec, svar):
    assert ok(spec) is svar, spec


def test_split_spec():
    assert nr.split_spec("react@^18") == ("react", "^18")
    assert nr.split_spec("@types/react@18.2.0") == ("@types/react", "18.2.0")
    assert nr.split_spec("@scope/x") == ("@scope/x", "")
    assert nr.split_spec("lodash") == ("lodash", "")


def _med_registret(handler, spec):
    riktig = httpx.AsyncClient

    def fejk(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return riktig(*a, **kw)
    nr.httpx.AsyncClient = fejk
    try:
        return asyncio.run(nr.finns(spec))
    finally:
        nr.httpx.AsyncClient = riktig


def test_finns_mot_registret():
    sedda = []

    def handler(req):
        sedda.append(req.url.raw_path.decode())
        if req.url.raw_path.endswith(b"/paahittat-paket"):
            return httpx.Response(404, json={"error": "Not found"})
        return httpx.Response(200, json={"dist-tags": {"latest": "18.3.1"},
                                         "versions": {"18.2.0": {}, "18.3.1": {}}})
    assert _med_registret(handler, "react@^18.2.0") is True
    assert _med_registret(handler, "react@19.0.0") is False
    assert _med_registret(handler, "paahittat-paket") is False
    assert _med_registret(handler, "@types/react@^18") is True
    assert "/@types%2Freact" in sedda


def test_finns_osaker_vid_natfel():
    def handler(req):
        raise httpx.ConnectError("nej")
    assert _med_registret(handler, "react") is None

    def fel500(req):
        return httpx.Response(503)
    assert _med_registret(fel500, "react") is None


def test_ogiltigt_namn_ej_avgjort():
    assert asyncio.run(nr.finns("../etc/passwd")) is None
