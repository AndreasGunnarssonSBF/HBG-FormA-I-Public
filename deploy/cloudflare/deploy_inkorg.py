"""Driftsätt inkorgen för nyhetsbrev i Cloudflare (körs från en admindator, inte servern).

  python deploy/cloudflare/deploy_inkorg.py --nyckel-fil <fil med INKORG_NYCKEL>

Gör, idempotent:
  1. laddar upp Email Workern `formai-inkorg` (inkorg-worker.js) med bindningarna
     NYCKEL (hemlig) och MAL,
  2. slår på Email Routing för zonen och för underdomänen inkorg.<domän> (MX/SPF-poster),
  3. sätter en regel: allt till *@inkorg.<domän> → Workern.

Inloggning: Global API Key i ~/.cloudflared/.api-token + .api-token.email (se minnet
reference_cloudflare_api). Nyckeln skrivs aldrig ut.

Stäng av igen: ta bort regeln i Email Routing (eller kör med --av), så studsar all post
till underdomänen. Servern svarar dessutom 503 när INKORG_NYCKEL är tom.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

ZON = "149f457b16b25e643127046921f4772b"
KONTO = "5dd78741d57d1e521e3d89b99f65e76d"
DOMAN = "formai.example"
UNDERDOMAN = f"inkorg.{DOMAN}"
WORKER = "formai-inkorg"
MAL = f"https://formaapi.{DOMAN}/inkorg/bevakning"
API = "https://api.cloudflare.com/client/v4"


def _auth() -> dict:
    d = os.path.join(os.path.expanduser("~"), ".cloudflared")
    with open(os.path.join(d, ".api-token"), encoding="utf-8") as fh:
        nyckel = fh.read().strip()
    with open(os.path.join(d, ".api-token.email"), encoding="utf-8") as fh:
        epost = fh.read().strip()
    return {"X-Auth-Key": nyckel, "X-Auth-Email": epost}


def anrop(metod: str, vag: str, data=None, headers: dict | None = None, raw: bytes | None = None) -> dict:
    h = {**_auth(), **(headers or {})}
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    if raw is None and data is not None:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(API + vag, data=body, method=metod, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read() or b"{}") | {"_status": e.code}


def ladda_upp_worker(hemlighet: str) -> None:
    kod = open(os.path.join(os.path.dirname(__file__), "inkorg-worker.js"), encoding="utf-8").read()
    meta = {"main_module": "worker.js", "compatibility_date": "2025-01-01",
            "bindings": [{"type": "secret_text", "name": "NYCKEL", "text": hemlighet},
                         {"type": "plain_text", "name": "MAL", "text": MAL}]}
    grans = "----formai-inkorg-boundary-7d1f"      # ASCII: HTTP-huvuden tål inte å/ä/ö
    delar = []
    for namn, filnamn, typ, innehall in (("metadata", "metadata.json", "application/json", json.dumps(meta)),
                                         ("worker.js", "worker.js", "application/javascript+module", kod)):
        delar.append(f"--{grans}\r\nContent-Disposition: form-data; name=\"{namn}\"; filename=\"{filnamn}\"\r\n"
                     f"Content-Type: {typ}\r\n\r\n{innehall}\r\n")
    raw = ("".join(delar) + f"--{grans}--\r\n").encode("utf-8")
    r = anrop("PUT", f"/accounts/{KONTO}/workers/scripts/{WORKER}", raw=raw,
              headers={"Content-Type": f"multipart/form-data; boundary={grans}"})
    print("worker:", "ok" if r.get("success") else r.get("errors"))


def sla_pa_routing() -> None:
    r = anrop("GET", f"/zones/{ZON}/email/routing")
    if not (r.get("result") or {}).get("enabled"):
        r = anrop("POST", f"/zones/{ZON}/email/routing/enable", {})
        print("email routing (zon):", "ok" if r.get("success") else r.get("errors"))
    r = anrop("POST", f"/zones/{ZON}/email/routing/dns", {"name": UNDERDOMAN})
    print(f"email routing ({UNDERDOMAN}):", "ok" if r.get("success") else r.get("errors"))


def satt_regel(av: bool = False) -> None:
    """Catch-all → Workern. Regler i Email Routing matchar exakta adresser (inga jokertecken),
    och bevakningarnas adresser är slumpade — därför catch-all. Policy svarar 404 på allt som
    inte är en bevakningsadress på inkorg-underdomänen, och då studsar Workern brevet."""
    regler = anrop("GET", f"/zones/{ZON}/email/routing/rules?per_page=50").get("result") or []
    gammal = next((x for x in regler if x.get("name") == "formai-inkorg"), None)
    if gammal:                                  # första versionen: literal "*@…" (matchade inte)
        anrop("DELETE", f"/zones/{ZON}/email/routing/rules/{gammal['id']}")
    regel = ({"enabled": False, "matchers": [{"type": "all"}], "actions": [{"type": "drop"}]} if av else
             {"enabled": True, "name": "formai-inkorg", "matchers": [{"type": "all"}],
              "actions": [{"type": "worker", "value": [WORKER]}]})
    r = anrop("PUT", f"/zones/{ZON}/email/routing/rules/catch_all", regel)
    print("catch-all:", ("av" if av else "-> " + WORKER) if r.get("success") else r.get("errors"))


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--nyckel-fil", help="fil med INKORG_NYCKEL (samma som serverns .env)")
    a.add_argument("--av", action="store_true", help="ta bort routingregeln (stäng inkorgen)")
    arg = a.parse_args()
    if arg.av:
        satt_regel(av=True)
        sys.exit(0)
    hemlighet = open(arg.nyckel_fil, encoding="utf-8").read().strip()
    if len(hemlighet) < 32:
        sys.exit("Nyckeln är för kort (minst 32 tecken).")
    ladda_upp_worker(hemlighet)
    sla_pa_routing()
    satt_regel()
