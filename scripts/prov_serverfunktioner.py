"""E2E och negativa prov för serverfunktioner (fas 1). Körs INNE i provstackens app-sandbox
(scripts/prov_serverfunktioner.sh prov), mot den riktiga kedjan: app-sandbox → build-runner →
docker-vakten → en Deno-container på fnprov-fn → fn-gateway → app-sandbox → formai-data.

Två appar provisioneras i provets formai-data. bokning-prov har serverfunktioner (skrivna direkt i
dist/_server/, som ett bygge med funktionen hade lagt dem – så att även kod som förkontrollen
hade stoppat kan provas mot sandlådan). annan-prov har en hemlig post som ingen funktion i
bokning-prov får nå. Varje rad skriver PASS eller FAIL; sist en sammanfattning.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import time

import httpx

BAS = "http://127.0.0.1:8090"
ADMIN = os.environ["ADMIN"]
AGARE = "agare.prov@kommun.example"
BESOKARE = "besokare.prov@kommun.example"
APPAR = "/apps"
utfall: list[tuple[bool, str]] = []

FUNKTIONER = {
    # Bokning med platskontroll på servern: tak 3 platser per pass.
    "boka": """
const TAK = 3;
export default async (req, plattform) => {
  const pass = req.body?.pass;
  if (!pass) return plattform.svar(400, { detail: 'Välj ett pass.' });
  const { totalt } = await plattform.data.summarize('bokningar', { pass });
  if (totalt >= TAK) return plattform.svar(409, { detail: 'Passet är fullbokat.' });
  const post = await plattform.data.create('bokningar', { pass });
  const me = await plattform.me();
  return { ok: true, id: post.id, kvar: TAK - totalt - 1, vem: me.email };
};
""",
    "internet": "export default async () => (await fetch('https://example.com')).status;\n",
    # Port 80: Deno spärrar 22 som "bad port" redan före rättighetskontrollen.
    "vardsamhet": "export default async () => (await fetch('http://172.17.0.1:80')).status;\n",
    "appsandbox": "export default async () => (await fetch('http://app-sandbox:8090/health')).status;\n",
    # Försöker nå den andra appens data: via plattform (blir appens egen samling), via gatewayen
    # med en klättrande sökväg, och med en påhittad nyckel.
    "annan": """
export default async (req, plattform) => {
  const egen = await plattform.data.list('hemligt');
  const u = (await import('./uppdrag_lasare.js')).default;
  const forsok = {};
  for (const vag of ['/_fn/data/..%2F..%2Fapp%2Fannan-prov%2Fdata%2Fhemligt',
                     '/_fn/data/../../app/annan-prov/data/hemligt',
                     '/app/annan-prov/data/hemligt']) {
    const r = await fetch('http://fn-gateway:8098' + vag, { headers: { authorization: 'Bearer ' + u } });
    forsok[vag] = r.status;
  }
  const falsk = await fetch('http://fn-gateway:8098/_fn/data/hemligt',
                            { headers: { authorization: 'Bearer ' + 'x'.repeat(43) } });
  forsok.falsk_nyckel = falsk.status;
  return { egen: egen?.records?.length ?? 0, forsok };
};
""",
    "uppdrag_lasare": "import u from '../uppdrag.js';\nexport default u.nyckel;\n",
    "loop": "export default async () => { while (true) {} };\n",
    "minne": "export default async () => { const a = []; while (true) a.push(new Array(1e6).fill(1)); };\n",
    "fil": "export default async () => await Deno.readTextFile('/etc/passwd');\n",
    "miljo": "export default async () => Deno.env.toObject();\n",
    "skriv": "export default async () => { await Deno.writeTextFile('/work/x', '1'); };\n",
    "eko": "export default async (req) => ({ metod: req.method, query: req.query, body: req.body, vem: req.user.email });\n",
}


def kontroll(ok: bool, text: str) -> None:
    utfall.append((ok, text))
    print(("PASS  " if ok else "FAIL  ") + text, flush=True)


def H(e: str) -> dict:
    return {"X-Auth-Request-Email": e}


def skapa_app(c: httpx.Client, pid: str, klass: str, funktioner: dict | None) -> None:
    r = c.post(f"{BAS}/apps/{pid}", headers={"X-Admin-Key": ADMIN},
               json={"title": pid, "owner_email": AGARE})
    r.raise_for_status()
    rot = os.path.join(APPAR, pid)
    os.makedirs(os.path.join(rot, "dist"), exist_ok=True)
    with open(os.path.join(rot, "project.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# {pid}\n\nDataklass: {klass}\n")
    with open(os.path.join(rot, "dist", "index.html"), "w", encoding="utf-8") as fh:
        fh.write("<html><body>prov</body></html>")
    if funktioner:
        os.makedirs(os.path.join(rot, "dist", "_server"), exist_ok=True)
        for namn, kod in funktioner.items():
            with open(os.path.join(rot, "dist", "_server", f"{namn}.js"), "w", encoding="utf-8") as fh:
                fh.write(kod)


def main() -> None:
    c = httpx.Client(timeout=60)
    skapa_app(c, "bokning-prov", "intern", FUNKTIONER)
    skapa_app(c, "annan-prov", "intern", None)
    skapa_app(c, "persondata-prov", "personuppgift", {"eko": FUNKTIONER["eko"]})
    # Besökaren får åtkomst till bokning-prov genom en godkänd delning; enklast i provet:
    # registret direkt (samma tabell som delningsflödet skriver).
    import sqlite3
    db = sqlite3.connect(os.path.join(APPAR, "_registry.db"))
    try:
        db.execute("UPDATE apps SET visibility='intern' WHERE project_id IN ('bokning-prov','persondata-prov')")
        db.commit()
    except sqlite3.Error as e:
        print("(kunde inte sätta synlighet:", e, ")")
    # Hemlig post i den andra appen, skriven av ägaren.
    r = c.post(f"{BAS}/app/annan-prov/data/hemligt", headers=H(AGARE), json={"text": "får inte läcka"})
    kontroll(r.status_code == 200, f"annan-prov: hemlig post skapad ({r.status_code})")

    # ---- E2E: bokning med platskontroll ------------------------------------------------
    tider = []
    koder = []
    for i in range(4):
        t = time.monotonic()
        r = c.post(f"{BAS}/app/bokning-prov/fn/boka", headers=H(AGARE), json={"pass": "fm"})
        tider.append(int((time.monotonic() - t) * 1000))
        koder.append(r.status_code)
        if i == 0:
            d = r.json()
            kontroll(r.status_code == 200 and d.get("vem") == AGARE and d.get("kvar") == 2,
                     f"första bokningen: {r.status_code} {d}")
    kontroll(koder == [200, 200, 200, 409], f"tak 3: fjärde bokningen nekas {koder}")
    r = c.get(f"{BAS}/app/bokning-prov/data/bokningar", headers=H(AGARE))
    poster = r.json().get("records", [])
    kontroll(len(poster) == 3 and all(p["data"] == {"pass": "fm"} for p in poster),
             f"tre bokningar ligger i appens ./data ({len(poster)})")
    r = c.post(f"{BAS}/app/bokning-prov/fn/boka", headers=H(AGARE), json={"pass": "em"})
    kontroll(r.status_code == 200 and r.json().get("kvar") == 2, f"annat pass har egna platser ({r.status_code})")
    r = c.post(f"{BAS}/app/bokning-prov/fn/boka", headers=H(AGARE), json={})
    kontroll(r.status_code == 400 and "pass" in r.json().get("detail", ""), f"400 utan pass ({r.status_code})")
    print(f"      tid per anrop (ms): {tider}")

    r = c.get(f"{BAS}/app/bokning-prov/fn/eko?a=1", headers=H(AGARE))
    kontroll(r.status_code == 200 and r.json() == {"metod": "GET", "query": {"a": "1"}, "body": None, "vem": AGARE},
             f"req i funktionen: {r.text[:120]}")

    # ---- Grindar -----------------------------------------------------------------------
    r = c.post(f"{BAS}/app/bokning-prov/fn/boka", json={"pass": "fm"})
    kontroll(r.status_code == 401, f"utan inloggning: {r.status_code}")
    r = c.post(f"{BAS}/app/persondata-prov/fn/eko", headers=H(AGARE), json={})
    kontroll(r.status_code == 403 and "öppen eller intern" in r.text, f"klass personuppgift: {r.status_code}")
    r = c.post(f"{BAS}/app/bokning-prov/_utkast/fn/eko", headers=H(BESOKARE), json={})
    kontroll(r.status_code == 403, f"utkastet för någon annan än ägaren: {r.status_code}")
    r = c.get(f"{BAS}/app/bokning-prov/_server/boka.js", headers=H(AGARE))
    kontroll(r.status_code == 404 and "plattform" not in r.text, f"_server/ serveras inte: {r.status_code}")

    # ---- Negativa prov i sandlådan ----------------------------------------------------
    def kor(namn: str) -> httpx.Response:
        return c.post(f"{BAS}/app/bokning-prov/fn/{namn}", headers=H(AGARE), json={})

    r = kor("internet")
    kontroll(r.status_code == 500 and "Requires net access" in r.text, f"internet: {r.status_code} {r.text[:110]}")
    r = kor("vardsamhet")
    kontroll(r.status_code == 500 and "Requires net access" in r.text, f"värden: {r.status_code} {r.text[:110]}")
    r = kor("appsandbox")
    kontroll(r.status_code == 500 and "Requires net access" in r.text, f"app-sandbox direkt: {r.status_code}")
    r = kor("annan")
    d = r.json() if r.status_code == 200 else {}
    f = d.get("forsok", {})
    kontroll(r.status_code == 200 and d.get("egen") == 0, f"plattform.data i bokning-prov ser inte annan-prov ({d.get('egen')})")
    kontroll(all(s in (400, 404) for k, s in f.items() if k != "falsk_nyckel") and f.get("falsk_nyckel") == 401,
             f"gatewayen släpper inte igenom klättring eller falsk nyckel {f}")
    r = c.get(f"{BAS}/app/annan-prov/data/hemligt", headers=H(AGARE))
    kontroll(len(r.json().get("records", [])) == 1, "annan-provs post orörd")
    for namn, ord_ in (("fil", "read access"), ("miljo", "env access"), ("skriv", "write access")):
        r = kor(namn)
        kontroll(r.status_code == 500 and ord_ in r.text, f"{namn}: {r.status_code} {r.text[:100]}")
    t = time.monotonic()
    r = kor("loop")
    s = time.monotonic() - t
    kontroll(r.status_code == 504 and 9 < s < 16, f"tidstaket: {r.status_code} efter {s:.1f} s")
    r = kor("minne")
    kontroll(r.status_code == 500 and "minne" in r.text, f"minnestaket: {r.status_code} {r.text[:90]}")

    # ---- Samtidighet och loggen --------------------------------------------------------
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        svar = list(ex.map(lambda i: httpx.get(f"{BAS}/app/bokning-prov/fn/eko", headers=H(AGARE), timeout=60).status_code,
                           range(8)))
    kontroll(svar.count(200) == 8, f"8 samtidiga anrop (4 åt gången): {svar}")
    r = c.get(f"{BAS}/apps/_fn/korningar", headers={"X-Admin-Key": ADMIN})
    s = r.json()
    allt = json.dumps(s, ensure_ascii=False)
    kontroll(r.status_code == 200 and s["antal"] >= 20 and "fm" not in allt and AGARE not in allt,
             f"körningsloggen: {s['antal']} körningar, {s['fel']} fel, {s['avbrutna']} avbrutna, median {s['median_ms']} ms, utan innehåll")
    print(json.dumps(s["senaste"][:3], ensure_ascii=False))

    fel = [t for ok, t in utfall if not ok]
    print(f"\n{len(utfall) - len(fel)} av {len(utfall)} PASS" + (" — FEL: " + "; ".join(fel) if fel else ""))


if __name__ == "__main__":
    main()
