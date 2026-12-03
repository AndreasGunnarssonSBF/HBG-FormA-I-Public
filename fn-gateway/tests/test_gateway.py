"""fn-gateway: bara /_fn/<api>/… med en nyckel går vidare, och bara Authorization och
Content-Type följer med till app-sandbox – aldrig en identitets-header."""
import http.client
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import gateway

NYCKEL = "Bearer " + "a" * 43


@pytest.mark.parametrize("metod,vag", [
    ("GET", "/_fn/data/bokningar"),
    ("GET", "/_fn/data/bokningar/abc?pass=1&limit=5"),
    ("POST", "/_fn/data/bokningar"),
    ("PUT", "/_fn/data/bokningar/abc"),
    ("DELETE", "/_fn/data/bokningar/abc"),
    ("POST", "/_fn/ai/chat"),
    ("GET", "/_fn/extern/smhi/x/y"),
    ("GET", "/_fn/paminnelser"),
    ("GET", "/_fn/me"),
    ("GET", "/_fn/data/b%C3%B6cker"),
])
def test_tillatna_vagar(metod, vag):
    assert gateway.bedom(metod, vag, NYCKEL) is None


@pytest.mark.parametrize("metod,vag,auth,status", [
    ("GET", "/_fn/data/x", None, 401),
    ("GET", "/_fn/data/x", "Bearer kort", 401),
    ("GET", "/_fn/data/x", "Basic " + "a" * 43, 401),
    ("GET", "/app/abc/data/x", NYCKEL, 404),            # appens vägar direkt: nej
    ("GET", "/apps/abc/source", NYCKEL, 404),           # hantering: nej
    ("GET", "/_fn/fn/annan", NYCKEL, 404),              # en funktion startar inte en funktion
    ("GET", "/_fn/files/abc", NYCKEL, 404),
    ("GET", "/_fn/peer/x/data/y", NYCKEL, 404),
    ("GET", "/_fn/data/../../apps/x", NYCKEL, 400),
    ("GET", "/_fn/data/%2e%2e/%2e%2e/apps", NYCKEL, 400),
    ("GET", "/_fn/data/a%2fb", NYCKEL, 400),
    ("GET", "/_fn/data//x", NYCKEL, 400),
    ("GET", "http://evil/_fn/data/x", NYCKEL, 404),
    ("PATCH", "/_fn/data/x", NYCKEL, 405),
    ("CONNECT", "/_fn/data/x", NYCKEL, 405),
    ("GET", "/health", NYCKEL, 404),
])
def test_nekade(metod, vag, auth, status):
    assert gateway.bedom(metod, vag, auth)[0] == status


class _Uppstroms(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    sett: list = []

    def _svar(self):
        n = int(self.headers.get("Content-Length") or 0)
        kropp = self.rfile.read(n).decode() if n else ""
        _Uppstroms.sett.append({"metod": self.command, "vag": self.path, "huvuden": dict(self.headers),
                                "kropp": kropp})
        data = json.dumps({"ok": True}).encode()
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_DELETE = _svar

    def log_message(self, *a):
        return


@pytest.fixture
def servrar(monkeypatch):
    upp = ThreadingHTTPServer(("127.0.0.1", 0), _Uppstroms)
    threading.Thread(target=upp.serve_forever, daemon=True).start()
    monkeypatch.setattr(gateway, "UPPSTROMS", gateway.urlsplit(f"http://127.0.0.1:{upp.server_port}"))
    gw = ThreadingHTTPServer(("127.0.0.1", 0), gateway.Hanterare)
    threading.Thread(target=gw.serve_forever, daemon=True).start()
    _Uppstroms.sett = []
    yield gw.server_port
    gw.shutdown()
    upp.shutdown()


def _anropa(port, metod, vag, kropp=None, huvuden=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(metod, vag, body=kropp, headers=huvuden or {})
    r = c.getresponse()
    return r.status, r.read()


def test_bara_nyckel_och_innehallstyp_foljer_med(servrar):
    status, _ = _anropa(servrar, "POST", "/_fn/data/bokningar?x=1", b'{"pass":1}', {
        "Authorization": NYCKEL, "Content-Type": "application/json",
        "X-Auth-Request-Email": "annan@exempelby.se", "Cookie": "_forma_oauth2=stulen",
        "X-Forwarded-For": "1.2.3.4"})
    assert status == 201
    s = _Uppstroms.sett[0]
    assert s["vag"] == "/_fn/data/bokningar?x=1" and s["kropp"] == '{"pass":1}'
    namn = {k.lower() for k in s["huvuden"]}
    assert "x-auth-request-email" not in namn and "cookie" not in namn and "x-forwarded-for" not in namn
    assert s["huvuden"]["Authorization"] == NYCKEL


def test_nekat_nar_aldrig_uppstroms(servrar):
    status, _ = _anropa(servrar, "GET", "/apps/x/source", None, {"Authorization": NYCKEL})
    assert status == 404
    assert _Uppstroms.sett == []


def test_for_stor_kropp(servrar):
    status, _ = _anropa(servrar, "POST", "/_fn/data/x", b"x" * (gateway.MAX_IN + 1),
                        {"Authorization": NYCKEL, "Content-Type": "application/json"})
    assert status == 413
    assert _Uppstroms.sett == []
