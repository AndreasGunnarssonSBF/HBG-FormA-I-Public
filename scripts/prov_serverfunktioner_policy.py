"""Fejkad policy för provstacken (scripts/prov_serverfunktioner.sh). Bara det app-sandbox
frågar om vid ./fn: funktionsflaggan per person (/funktioner) och admin (/admin/status).
Ägaren av provappen har serverfunktioner påslagna; alla andra inte."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AGARE_MED_FUNKTION = {"agare.prov@kommun.example"}


class H(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        epost = (self.headers.get("X-Auth-Request-Email") or "").strip().lower()
        if self.path == "/funktioner":
            d = {"funktioner": [{"id": "serverfunktioner", "pa": epost in AGARE_MED_FUNKTION}]}
        elif self.path == "/admin/status":
            d = {"is_admin": False}
        else:
            self.send_response(404)
            self.end_headers()
            return
        data = json.dumps(d).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        return


ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
