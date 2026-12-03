"""Skapa-röktest: en RIKTIG end-to-end-generering genom skapa.formai.example:s routing.

Komplement till smoke_cutover.py (som går via forma.formai.example). Här går ALLT genom
`http://traefik` med Host=skapa.formai.example → forma-ui:s nginx (injicerar admin-nyckeln
serverside + härleder identitet ur Cf-Access-headern) → app-sandbox/policy. Dvs EXAKT
samma väg som en inloggad användare på det nya GUI:t.

Validerar BÅDA de refaktorerade tjänsterna i drift:
  * policy (via /templates → core-routern): mall-scaffold.
  * app-sandbox (via /apps + /app → manage/runtime-routrarna): generate→build→preview→delete.

Öppen lane: open_lane=true skickas (en miniräknare klassas 'öppen' → öppen-lane-CSP vid
servering). Modell tvingas till formai-cloud (tillåten i öppen lane) för att undvika
frontier-kostnad i ett röktest.

Steg: policy /templates → generate (SSE) → build → poll → preview → städa upp.

⚠️ **KRÄVER EN SSO-SESSION SEDAN 2026-09-08.** Beskrivningen nedan om Cloudflare Access
gäller inte längre: `skapa.formai.example` gatas av Entra via oauth2-proxy, och Traefiks
sso-middleware svarar 302 mot login.microsoftonline.com på ett anrop utan session.
Testet föll alltså på HTTP 302 utan att det sa något om plattformen. Kör med en riktig
sessionscookie (`SMOKE_COOKIE`, se `smoke_cutover.py`); utan den hoppar testet över sig
självt och avslutar **3** (= HOPPAT, skilt från både 0 och 1).
"""
import json
import os
import sys
import time

import httpx

BASE = "http://traefik"
HOST = "skapa.formai.example"
IDENT = "permanent.admin@exempelby.se"
PID = "smoke-skapa-test"
# Cf-Access-headern behålls: forma-ui:s nginx härleder fortfarande X-Auth-Request-Email
# ur den, så identiteten fungerar när anropet väl kommit förbi SSO:n. Den ÖPPNAR
# däremot ingenting längre — sedan Entra-cutovern gatar Traefiks sso-middleware
# hostnamnet, och utan sessionscookie blir svaret 302 mot Entra. Se docstringen.
COOKIE = os.environ.get("SMOKE_COOKIE", "").strip()
H = {"Host": HOST, "Cf-Access-Authenticated-User-Email": IDENT}
if COOKIE:
    H["Cookie"] = COOKIE
PROMPT = "Bygg en enkel miniräknare med knappar för plus, minus, gånger och delat och en tydlig display."


def main() -> int:
    if not COOKIE:
        print("HOPPAS ÖVER: ingen SSO-session (sätt SMOKE_COOKIE — se smoke_cutover.py).")
        print("=> SKAPA-ROKTEST HOPPAT ÖVER — kedjan innanför SSO:n täcks av e2e_kedja.py")
        return 3   # 3 = HOPPAT (skilt fran 0=PASS) sa sviten inte far en falsk gron rad

    # 0) POLICY genom skapa: mall-listan (bevisar policy-routing + core-routern lever)
    with httpx.Client(timeout=20.0) as c:
        rt = c.get(f"{BASE}/templates", headers=H)
    n_templates = None
    if rt.status_code == 200:
        try:
            data = rt.json()
            n_templates = len(data.get("templates", data if isinstance(data, list) else []))
        except Exception:
            n_templates = None
    print(f"0) POLICY /templates (via skapa): HTTP {rt.status_code}, mallar={n_templates}")
    if rt.status_code != 200:
        print("POLICY-routing genom skapa FEL -> avbryter.")
        return 1

    # 1) GENERATE (SSE) genom skapa -> samla fil-events
    files: list[dict] = []
    model = None
    err = None
    with httpx.Client(timeout=httpx.Timeout(180.0)) as c:
        with c.stream("POST", f"{BASE}/apps/{PID}/generate", headers=H,
                      json={"prompt": PROMPT, "model": "formai-cloud", "open_lane": True}) as r:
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

    # 2) BUILD genom skapa (nginx injicerar admin-nyckeln), öppen lane
    with httpx.Client(timeout=30.0) as c:
        rb = c.post(f"{BASE}/apps/{PID}/build", headers=H,
                    json={"title": "Skapa-röktest miniräknare", "description": PROMPT,
                          "open_lane": True, "files": files})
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

    # 4) PREVIEW genom skapa (forma-ui /app/-proxy → app-sandbox serve-routern)
    with httpx.Client(timeout=15.0, follow_redirects=False) as c:
        rp = c.get(f"{BASE}{url}", headers=H)
    has_html = "<div" in rp.text or "<!doctype" in rp.text.lower()
    csp = rp.headers.get("content-security-policy", "")
    # Öppen lane → CSP:n innehåller en egress-allowlist (mer än 'self' på frame/img/media).
    open_lane_csp = "frame-src" in csp and "'self'" != csp.strip()
    print(f"4) PREVIEW {url}: HTTP {rp.status_code}, html={has_html}, csp_langd={len(csp)}, "
          f"open_lane_csp~={open_lane_csp}")

    # 5) STÄDA (radera röktest-appen så prod inte får skräp)
    with httpx.Client(timeout=15.0) as c:
        rd = c.delete(f"{BASE}/apps/{PID}", headers=H)
    print(f"5) CLEANUP DELETE /apps/{PID}: HTTP {rd.status_code}")

    ok = status == "done" and rp.status_code == 200 and has_html
    print("=> SKAPA-ROKTEST " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
