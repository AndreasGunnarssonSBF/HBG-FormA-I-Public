"""fn-gateway – serverfunktionernas enda väg ut (2026-11-22, app-sandbox/app/serverfn.py).

Varje anrop till en apps serverfunktion körs i en egen Deno-container på `fn-net`. Nätet är
`internal: true` (inget internet) och värden är spärrad i brandväggen. Det ENDA containern
når är den här tjänsten, som också sitter på formai-net, och Deno får dessutom bara öppna
anslutningar till fn-gateway:8098 (--allow-net).

Gatewayen släpper bara igenom

    GET|POST|PUT|DELETE /_fn/<data|ai|extern|paminnelser|me>[/<väg>]   med  Authorization: Bearer <nyckel>

till app-sandbox. Där görs nyckeln om till appen och användaren som startade körningen,
och anropet går in i appens vanliga vägar med användarens behörighet. Gatewayen litar
alltså inte på något själv och har inga hemligheter; den finns för att funktionen aldrig
ska nå app-sandbox (eller något annat på formai-net) direkt. app-sandbox litar på
X-Auth-Request-Email från interna nät, och den headern skickas aldrig vidare härifrån:
bara Authorization och Content-Type följer med.

Bara standardbiblioteket, så det finns inga beroenden att hålla uppdaterade.
"""
from __future__ import annotations

import http.client
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

UPPSTROMS = urlsplit(os.environ.get("FN_GATEWAY_UPPSTROMS", "http://app-sandbox:8090"))
PORT = int(os.environ.get("FN_GATEWAY_PORT", "8098"))
MAX_IN = 1_000_000
MAX_UT = 5_000_000
TIDSGRANS = 20

VAG = re.compile(r"^/_fn/(data|ai|extern|paminnelser|me)(?:/[A-Za-z0-9._~%!$&'()*+,;=:@/-]*)?$")
NYCKEL = re.compile(r"^Bearer [A-Za-z0-9_-]{20,100}$")
METODER = ("GET", "POST", "PUT", "DELETE")


def bedom(metod: str, sokvag: str, auth: str | None) -> tuple[int, str] | None:
    """None = släpp igenom, annars (status, skäl). Ren funktion, så att den går att testa."""
    if metod not in METODER:
        return 405, "metoden är inte tillåten"
    vag, _, _ = sokvag.partition("?")
    if not VAG.match(vag):
        return 404, "okänd väg"
    lag = vag.lower()
    if ".." in vag or "//" in vag or "%2e" in lag or "%2f" in lag or "%5c" in lag or "%00" in lag:
        return 400, "ogiltig sökväg"
    if not NYCKEL.match(auth or ""):
        return 401, "nyckel saknas"
    return None


class Hanterare(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "fn-gateway"
    sys_version = ""
    timeout = 15          # sekunder per läsning från klienten; en körning lever högst 10 s

    def _svar(self, status: int, data: bytes, ct: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def _neka(self, status: int, skal: str) -> None:
        self._svar(status, ('{"detail":"fn-gateway: ' + skal + '"}').encode())

    def _vidare(self) -> None:
        fel = bedom(self.command, self.path, self.headers.get("Authorization"))
        if fel:
            return self._neka(*fel)
        if self.headers.get("Transfer-Encoding"):
            return self._neka(411, "skicka Content-Length")
        try:
            langd = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._neka(400, "ogiltig Content-Length")
        if langd < 0 or langd > MAX_IN:
            return self._neka(413, "för mycket data")
        kropp = self.rfile.read(langd) if langd else None
        huvuden = {"Authorization": self.headers["Authorization"], "Host": UPPSTROMS.netloc}
        if kropp is not None:
            huvuden["Content-Type"] = self.headers.get("Content-Type") or "application/json"
        conn = http.client.HTTPConnection(UPPSTROMS.hostname, UPPSTROMS.port or 80, timeout=TIDSGRANS)
        try:
            conn.request(self.command, self.path, body=kropp, headers=huvuden)
            r = conn.getresponse()
            data = r.read(MAX_UT + 1)
            if len(data) > MAX_UT:
                return self._neka(502, "svaret är för stort")
            self._svar(r.status, data, r.getheader("Content-Type") or "application/json")
        except OSError:
            self._neka(502, "app-sandbox svarar inte")
        finally:
            conn.close()

    do_GET = do_POST = do_PUT = do_DELETE = _vidare

    def do_HEAD(self) -> None:  # noqa: N802
        self._neka(405, "metoden är inte tillåten")

    do_PATCH = do_OPTIONS = do_CONNECT = do_TRACE = do_HEAD

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        """Ingen åtkomstlogg: sökvägarna kan innehålla samlingsnamn och id:n. app-sandbox
        loggar varje körning (app, funktion, tid, status)."""
        return


def main() -> None:
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Hanterare)
    srv.daemon_threads = True
    print(f"fn-gateway lyssnar på {PORT} → {UPPSTROMS.geturl()}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
