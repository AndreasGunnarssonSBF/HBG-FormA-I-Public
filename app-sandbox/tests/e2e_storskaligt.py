"""STORT e2e-test (Deliverable B). Körs inifrån app-sandbox mot localhost:8090 + policy:8000.
Bygger nya skelett, testar ./data upp/ned, full RAG, delning (ägare/främling), kodgranskning
(GODKÄND/AVVISAD) och röd/gul/grön i appöversikten. Skelett-byggena behålls."""
import base64
import os
import time

import httpx

APP = "http://localhost:8090"
POLICY = "http://policy:8000"
MK = os.environ.get("MASTER_KEY", "")
OWNER = "e2e-owner@exempelby.se"
OK, FAIL = [], []


def H(email=OWNER):
    return {"X-Admin-Key": MK, "X-Auth-Request-Email": email}


def HID(email):
    # Speglar produktion: nginx injicerar INTE admin-nyckeln på /app/-vägen (bara /apps,
    # /shares). Delning gatas därför på IDENTITET (ägare), inte master-nyckel.
    return {"X-Auth-Request-Email": email}


def check(name, cond, extra=""):
    (OK if cond else FAIL).append(name)
    print(("PASS" if cond else "FAIL") + f"  {name}  {extra}")


def scaffold_files(tid):
    s = httpx.get(f"{POLICY}/templates/{tid}/scaffold", timeout=15).json()
    return [{"path": f["path"], "content": f["content"], "encoding": "utf8"} for f in s.get("files", [])]


def build(pid, files, owner=OWNER):
    httpx.post(f"{APP}/apps/{pid}/build", headers=H(owner),
               json={"title": pid, "description": "e2e " + pid, "files": files}, timeout=30)
    for _ in range(90):
        time.sleep(3)
        st = httpx.get(f"{APP}/apps/{pid}/build/status", headers=H(), timeout=15).json()
        if st.get("status") in ("done", "error"):
            return st
    return {"status": "timeout"}


def verdict(pid):
    return httpx.get(f"{APP}/apps/{pid}/codereview", headers=H(), timeout=15).json().get("verdict")


def as_list(j):
    return j if isinstance(j, list) else (j.get("records") or j.get("items") or j.get("data") or j.get("apps") or [])


MINI = {
    "package.json": '{"name":"a","type":"module","dependencies":{"react":"^18.3.1","react-dom":"^18.3.1"},'
                    '"devDependencies":{"vite":"^5.4.0","@vitejs/plugin-react":"^4.3.1"}}',
    "vite.config.js": "import react from '@vitejs/plugin-react'\nexport default { base:'./', plugins:[react()] }\n",
    "index.html": '<!doctype html><html lang="sv"><head><meta charset="utf-8"><title>A</title></head>'
                  '<body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>',
    "src/main.jsx": "import React from 'react'\nimport { createRoot } from 'react-dom/client'\nimport App from './App'\n"
                    "createRoot(document.getElementById('root')).render(<App/>)\n",
}


def files_from(extra_app):
    f = [{"path": p, "content": c, "encoding": "utf8"} for p, c in MINI.items()]
    f.append({"path": "src/App.jsx", "content": extra_app, "encoding": "utf8"})
    return f


print("=== 1) DOKUMENTARKIV: bygg + ./data upp/ned + delning ===")
pid_d = "e2e-dokumentarkiv"
st = build(pid_d, scaffold_files("dokumentarkiv"))
check("dokumentarkiv bygger", st.get("status") == "done", f"({st.get('status')})")
check("dokumentarkiv kodgranskning=GODKÄND", verdict(pid_d) == "GODKÄND", f"({verdict(pid_d)})")
blob = "data:text/plain;base64," + base64.b64encode("Hej Exempelby, testdokument.".encode()).decode()
up = httpx.post(f"{APP}/app/{pid_d}/data/dokument", headers=H(),
                json={"namn": "Testdok", "filnamn": "test.txt", "typ": "text/plain", "storlek": 30, "data": blob}, timeout=15)
check("./data UPPLADDNING (POST)", up.status_code == 200, f"({up.status_code})")
items = as_list(httpx.get(f"{APP}/app/{pid_d}/data/dokument", headers=H(), timeout=15).json())
# datalagret nästlar den inskickade posten under 'data' → blob ligger i it['data']['data'].
check("./data NEDLADDNING (GET, data matchar)",
      any((it.get("data") or {}).get("data") == blob for it in items), f"({len(items)} poster)")
# Delning gatas på identitet (utan admin-nyckel, som i produktion via nginx /app/).
so = httpx.post(f"{APP}/app/{pid_d}/share", headers=HID(OWNER), json={"email": "kollega@exempelby.se"}, timeout=15)
check("delning ÄGARE -> 200", so.status_code == 200, f"({so.status_code})")
ss = httpx.post(f"{APP}/app/{pid_d}/share", headers=HID("frammling@exempelby.se"), json={"email": "x@exempelby.se"}, timeout=15)
check("delning FRÄMLING -> 403", ss.status_code == 403, f"({ss.status_code})")

print("\n=== 2) KUNSKAPSBANK: bygg + full RAG (./ai/embed + ./ai/chat) ===")
pid_k = "e2e-kunskapsbank"
st = build(pid_k, scaffold_files("kunskapsbank"))
check("kunskapsbank bygger", st.get("status") == "done", f"({st.get('status')})")
emb = httpx.post(f"{APP}/app/{pid_k}/ai/embed", headers=H(),
                 json={"input": "Vid skyfall ska dagvatten ledas bort från byggnader."}, timeout=90).json()
vec = (emb.get("data") or [{}])[0].get("embedding")
check("RAG ./ai/embed", isinstance(vec, list) and len(vec) > 10, f"(dim={len(vec) if isinstance(vec, list) else 0})")
ch = httpx.post(f"{APP}/app/{pid_k}/ai/chat", headers=H(),
                json={"messages": [{"role": "user", "content": "Svara med ordet: fungerar"}], "max_tokens": 60}, timeout=120).json()
content = ((ch.get("choices") or [{}])[0].get("message") or {}).get("content")
check("RAG ./ai/chat", content is not None, f"(svar-fält finns={content is not None})")

print("\n=== 3) RÖD app: riskabel men byggbar kod -> AVVISAD ===")
pid_r = "e2e-rod-risk"
risky = ("import React from 'react'\nconst k='sk-livesecret1234567890abcd'\n"
         "function run(x){return eval(x)}\nexport default function App(){\n"
         "  const r=React.useRef(null)\n  React.useEffect(()=>{if(r.current)r.current.innerHTML='<b>x</b>'},[])\n"
         "  return <div ref={r}><h1>Risk</h1></div>\n}\n")
st = build(pid_r, files_from(risky))
check("röd-app bygger", st.get("status") == "done", f"({st.get('status')})")
check("röd-app kodgranskning=AVVISAD", verdict(pid_r) == "AVVISAD", f"({verdict(pid_r)})")

print("\n=== 4) Appöversikt: röd/gul/grön ===")
ov = as_list(httpx.get(f"{POLICY}/appar/data", headers=H(), timeout=25).json())
by = {a.get("project_id"): a for a in ov}
def color(a):
    if not a:
        return None
    for kk in ("farg", "color", "status_color", "fardig", "status_farg"):
        if a.get(kk):
            return a.get(kk)
    return a
for pid in (pid_d, pid_k, pid_r):
    a = by.get(pid) or {}
    print(f"   {pid}: farg={color(a)} | risknivå={a.get('risknivå')}")
check("röd-app visas som röd i översikten", str(color(by.get(pid_r))).lower().startswith("röd"))
check("dokumentarkiv EJ röd i översikten", not str(color(by.get(pid_d))).lower().startswith("röd"))

# städa röd-appen (lämna inte AVVISAD publik); skelett-byggena BEHÅLLS.
httpx.delete(f"{APP}/apps/{pid_r}", headers=H(), timeout=15)

print(f"\n===== SUMMERING: {len(OK)} PASS, {len(FAIL)} FAIL =====")
if FAIL:
    print("MISSLYCKADES:", FAIL)
