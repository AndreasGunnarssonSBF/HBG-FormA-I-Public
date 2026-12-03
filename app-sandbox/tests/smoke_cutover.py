"""B8 cutover-röktest: en RIKTIG end-to-end-generering genom forma.formai.example:s routing.

Körs inifrån app-sandbox-containern (har httpx) men anropar `http://traefik` med
Host=forma.formai.example — dvs EXAKT samma väg som en inloggad användare: Traefik → SSO →
training-gate → forma-ui nginx (injicerar admin-nyckeln) → app-sandbox. Bevisar att hela
bygg-loopen funkar genom cutover-routingen.

Steg: generate (SSE) → build → poll status → hämta preview → städa upp appen.

⚠️ **KRÄVER EN SSO-SESSION SEDAN 2026-09-08.** Testet autentiserade sig med en
Cf-Access-header. Den slutade betyda något vid Entra-cutovern: Traefiks sso-middleware
svarar nu 302 mot login.microsoftonline.com, och testet föll på HTTP 302 utan att det
sa något om plattformen — den fungerade hela tiden. (Uppmätt 2026-09-09; `Location`
pekar på Entra.)

En LLM kan inte logga in. Kör därför testet med en riktig sessionscookie från din egen
inloggade webbläsare:

    docker exec -e SMOKE_COOKIE="_forma_oauth2=..." -e PYTHONPATH=/app -w /app \
        formai-app-sandbox-1 python -B tests/smoke_cutover.py

Utan `SMOKE_COOKIE` HOPPAR testet över sig självt och avslutar **3** — inte 0, för ett
överhoppat test är inte ett godkänt test, och inte 1, för ett test som alltid är rött
slutar man läsa. `scripts/e2e_total.py` visar 3 som `HOPPAT`.

Vill du bara pröva kedjan INNANFÖR SSO:n kör `e2e_kedja.py` — den går direkt på forma-ui
och täcker nginx-routingen.
"""
import json
import os
import sys
import time

import httpx

BASE = "http://traefik"
HOST = "forma.formai.example"
IDENT = "permanent.admin@exempelby.se"
PID = "smoke-cutover-test"
COOKIE = os.environ.get("SMOKE_COOKIE", "").strip()
H = {"Host": HOST, "Cf-Access-Authenticated-User-Email": IDENT}
if COOKIE:
    H["Cookie"] = COOKIE
PROMPT = "Bygg en enkel miniräknare med knappar för plus, minus, gånger och delat och en tydlig display."


def main() -> int:
    if not COOKIE:
        print("HOPPAS ÖVER: ingen SSO-session (sätt SMOKE_COOKIE — se docstringen).")
        print("=> ROKTEST HOPPAT ÖVER — kedjan innanför SSO:n täcks av e2e_kedja.py")
        return 3   # 3 = HOPPAT (skilt fran 0=PASS) sa sviten inte far en falsk gron rad

    # 1) GENERATE (SSE) genom forma -> samla fil-events
    files: list[dict] = []
    model = None
    err = None
    with httpx.Client(timeout=httpx.Timeout(180.0)) as c:
        with c.stream("POST", f"{BASE}/apps/{PID}/generate", headers=H,
                      json={"prompt": PROMPT, "model": "formai-cloud"}) as r:
            if r.status_code != 200:
                print(f"GENERATE FEL: HTTP {r.status_code}")
                return 1
            for line in r.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(line[5:].strip())
                except Exception:
                    continue
                t = ev.get("type")
                if t == "start":
                    model = ev.get("model")
                elif t == "file":
                    files.append({"path": ev["path"], "content": ev["content"]})
                elif t == "error":
                    err = ev.get("message")
                elif t == "done":
                    break
    print(f"1) GENERATE: modell={model}, filer={len(files)}" + (f", FEL={err}" if err else ""))
    if not files:
        print("INGA FILER genererade -> avbryter.")
        return 1

    # 2) BUILD genom forma (nginx injicerar admin-nyckeln)
    with httpx.Client(timeout=30.0) as c:
        rb = c.post(f"{BASE}/apps/{PID}/build", headers=H,
                    json={"title": "Cutover-röktest miniräknare", "description": PROMPT, "files": files})
    print(f"2) BUILD start: HTTP {rb.status_code} -> {rb.text[:120]}")
    if rb.status_code != 200:
        return 1

    # 3) POLL status
    status, url, berr, eid = None, None, None, None
    with httpx.Client(timeout=15.0) as c:
        for _ in range(60):  # ~180 s
            time.sleep(3)
            rs = c.get(f"{BASE}/apps/{PID}/build/status", headers=H)
            st = rs.json()
            status = st.get("status")
            if status in ("done", "error"):
                url = st.get("url")
                berr = st.get("error")
                eid = st.get("error_id")
                break
    print(f"3) BUILD status: {status}" + (f", url={url}" if url else "")
          + (f", error={berr} (fel-id={eid})" if berr else ""))
    if status != "done":
        return 1

    # 4) PREVIEW genom forma (apps-router + app-access; ägaren=identiteten -> 204)
    with httpx.Client(timeout=15.0, follow_redirects=False) as c:
        rp = c.get(f"{BASE}{url}", headers=H)
    has_html = "<div" in rp.text or "<!doctype" in rp.text.lower()
    print(f"4) PREVIEW {url}: HTTP {rp.status_code}, html={has_html}")

    # 5) STÄDA (radera röktest-appen så prod inte får skräp)
    with httpx.Client(timeout=15.0) as c:
        rd = c.delete(f"{BASE}/apps/{PID}", headers=H)
    print(f"5) CLEANUP DELETE /apps/{PID}: HTTP {rd.status_code}")

    ok = status == "done" and rp.status_code == 200 and has_html
    print("=> ROKTEST " + ("PASS ✅" if ok else "FAIL ❌"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
