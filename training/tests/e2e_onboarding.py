# -*- coding: utf-8 -*-
"""Provet från början till slut: en ny medarbetare går in i FormA(I) första gången.

Körs för hand (ingår inte i pytest-sviten, som provar delarna var för sig):

    cd training && py -3 tests/e2e_onboarding.py

Det här är vägen en riktig människa går, i ordning, mot den riktiga tjänsten:
  1. spärren stänger hela FormA(I) — chatten, apparna, bilden;
  2. utbildningens egna sidor släpps fram, annars kan hon inte läsa utbildningen;
  3. /welcome och /consent släpps fram, annars loopar inloggningen;
  4. hon hämtar kunskapstestet — rätta svar följer ALDRIG med;
  5. fel svar underkänns, och ett obesvarat svar avvisas;
  6. rätt svar godkänns, men spärren är kvar: förbindelsen återstår;
  7. hon godkänner förbindelsen → hon är utbildad och spärren öppnar;
  8. den som klarade dagens test (version 3.0) påverkas inte alls.
"""
from __future__ import annotations

import os
import sys
import tempfile

HAR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HAR))

_butik = os.path.join(tempfile.mkdtemp(prefix="e2e-onboarding-"), "_training.json")
os.environ["STORE_PATH"] = _butik
os.environ["ONBOARDING_V2"] = "forhandsvisning"
os.environ["ONBOARDING_FORHANDSVISNING"] = "anna@exempelby.se"
os.environ["GATE_EXEMPT"] = ""

from fastapi.testclient import TestClient            # noqa: E402

from app import onboarding, store                    # noqa: E402
from app.main import app                             # noqa: E402

c = TestClient(app)
ANNA = {"X-Auth-Request-Email": "anna@exempelby.se"}
HTML = {**ANNA, "Accept": "text/html"}
BO = {"X-Auth-Request-Email": "bo@exempelby.se"}   # gamla flödet

fel: list[str] = []
steg = 0


def kolla(vad: str, villkor: bool, extra: str = "") -> None:
    global steg
    steg += 1
    print(("  OK  %2d. %s" if villkor else "  FEL %2d. %s") % (steg, vad) + (f"   [{extra}]" if extra else ""))
    if not villkor:
        fel.append(vad)


def grind(vag: str, headers: dict, metod: str = "GET"):
    return c.request("GET", "/gate", headers={**headers, "X-Forwarded-Uri": vag,
                                              "X-Forwarded-Method": metod}, follow_redirects=False)


print("\n1) Anna loggar in första gången. Spärren ska stänga hela FormA(I).")
kolla("/chatt skickar henne till startsidan (303)", grind("/chatt", HTML).status_code == 303,
      grind("/chatt", HTML).headers.get("location", ""))
kolla("/bild skickar henne till startsidan (303)", grind("/bild", HTML).status_code == 303)
kolla("ett anrop till /apps nekas med 403 och en förklaring",
      grind("/apps", ANNA).status_code == 403 and "utbildningen" in grind("/apps", ANNA).json()["detail"])

print("\n2) Men utbildningen måste hon komma åt, annars kan hon inte bli klar.")
for vag in ("/", "/index.html", "/assets/index-abc.js", "/utbildning/utbildning.json",
            "/utbildning-api/status", "/profil", "/profil/palett.css"):
    kolla(f"{vag} släpps fram (204)", grind(vag, HTML).status_code == 204)

print("\n3) Och inloggningskedjan får inte loopa: consent -> /welcome -> utbildning.")
for vag in ("/welcome", "/consent", "/help", "/funktioner", "/oauth2/start"):
    kolla(f"{vag} släpps fram (204)", grind(vag, HTML).status_code == 204)

print("\n4) Hon öppnar utbildningen i FormA(I) och hämtar kunskapstestet.")
st = c.get("/api/onboarding/status", headers=ANNA).json()
kolla("status säger: nya onboardingen, inte utbildad, inget godkänt test",
      st["nya_onboardingen"] and not st["utbildad"] and not st["test_godkant"])
test = c.get("/api/onboarding/test", headers=ANNA).json()
kolla("testet har frågor", len(test["fragor"]) > 0, f"{len(test['fragor'])} frågor")
rå = __import__("json").dumps(test, ensure_ascii=False).lower()
kolla("rätta svar lämnar ALDRIG servern",
      '"ratt"' not in rå and '"korrekt"' not in rå and '"facit"' not in rå)

print("\n5) Hon chansar först: fel svar, och ett hon hoppar över.")
alla = {str(f["id"]): f["alternativ"][0]["id"] for f in test["fragor"]}
halva = {k: v for i, (k, v) in enumerate(alla.items()) if i > 0}
r = c.post("/api/onboarding/test", headers=ANNA, json={"svar": halva})
kolla("obesvarad fråga avvisas (422) och pekas ut", r.status_code == 422,
      str(r.json()["detail"]["obesvarade"]))

# Facit läses ur innehållsfilen, inte ur svaret till webbläsaren — där finns det inte.
facit = {str(f["id"]): next(o["id"] for o in f["options"] if o.get("correct"))
         for f in onboarding.FRAGOR}
alt = {nr: next((o["id"] for o in f["options"] if o["id"] != facit[nr]), facit[nr])
       for f in onboarding.FRAGOR for nr in [str(f["id"])]}
r = c.post("/api/onboarding/test", headers=ANNA, json={"svar": alt}).json()
kolla("alla fel underkänns", not r["godkand"], f"{r['ratt']}/{r['antal']}")
kolla("spärren är kvar efter ett underkänt test", grind("/chatt", HTML).status_code == 303)
kolla("hon får veta VILKA frågor som blev fel", bool(r.get("fel")), f"{len(r.get('fel', []))} st")

print("\n6) Hon läser igen och svarar rätt.")
r = c.post("/api/onboarding/test", headers=ANNA, json={"svar": facit}).json()
kolla("testet godkänns", r["godkand"], f"{r['ratt']}/{r['antal']}")
kolla("men hon är INTE utbildad än — förbindelsen återstår",
      not c.get("/api/onboarding/status", headers=ANNA).json()["utbildad"])
kolla("och spärren är fortfarande stängd", grind("/chatt", HTML).status_code == 303)
kolla("förbindelsen kan inte godkännas med en gammal text (409)",
      c.post("/api/onboarding/forbindelse", headers=ANNA, json={"version": "gammal"}).status_code == 409)

print("\n7) Hon läser förbindelsen och skriver under.")
fb = c.get("/api/onboarding/forbindelse").json()
kolla("förbindelsen har text och version", bool(fb["text"]) and bool(fb["version"]), fb["version"])
r = c.post("/api/onboarding/forbindelse", headers=ANNA, json={"version": fb["version"]})
kolla("godkännandet går igenom", r.status_code == 200 and r.json()["utbildad"])
kolla("nu är hon utbildad", c.get("/api/onboarding/status", headers=ANNA).json()["utbildad"])
for vag in ("/chatt", "/apps", "/bild", "/"):
    kolla(f"spärren öppnar {vag} (204)", grind(vag, HTML).status_code == 204)
post = store.completion_for("anna@exempelby.se", "byggare")
kolla("det som sparades går att gå tillbaka till",
      post.get("version") == "4.0" and bool(post.get("pledge_version")) and bool(post.get("pledge_at")),
      f"version {post.get('version')}, förbindelse {post.get('pledge_version')}")

print("\n8) Den som klarade dagens test (3.0) ska inte göra om något.")
store.record("bo@exempelby.se", "byggare", score=18, total=20, version="3.0")
kolla("Bo (3.0) släpps rakt igenom", grind("/chatt", {**BO, "Accept": "text/html"}).status_code == 204)
kolla("Bo ligger kvar i gamla flödet",
      not c.get("/api/onboarding/status", headers=BO).json()["nya_onboardingen"])

print("\n9) Och den som INTE är med i förhandsvisningen får gamla flödet.")
store._save([r for r in store._load() if r.get("user") != "bo@exempelby.se"])
r = grind("/chatt", {**BO, "Accept": "text/html"})
kolla("Bo skickas till utbildning.formai.example, inte till FormA(I)",
      r.status_code == 303 and "utbildning" in r.headers.get("location", ""),
      r.headers.get("location", ""))

print("\n" + ("=" * 72))
if fel:
    print(f"{len(fel)} av {steg} steg FEL:")
    for f in fel:
        print("  -", f)
    sys.exit(1)
print(f"Alla {steg} steg gick igenom. Vägen in i FormA(I) fungerar från början till slut.")
