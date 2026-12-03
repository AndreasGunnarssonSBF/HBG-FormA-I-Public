"""E2E-verifiering av automatisk kodgranskning: bygg en REN och en RISKABEL app
(båda byggbara + renderar) genom pipelinen, hämta verdikten. Bevisar att den
fångar farlig kod (juristernas fråga). Körs inifrån app-sandbox mot localhost:8090."""
import os
import time

import httpx

BASE = "http://localhost:8090"
H = {"X-Admin-Key": os.environ.get("MASTER_KEY", ""), "X-Auth-Request-Email": "e2e@exempelby.se"}

PKG = '{"name":"app","type":"module","dependencies":{"react":"^18.3.1","react-dom":"^18.3.1"},' \
      '"devDependencies":{"vite":"^5.4.0","@vitejs/plugin-react":"^4.3.1"}}'
VITE = "import react from '@vitejs/plugin-react'\nexport default { base: './', plugins: [react()] }\n"
INDEX = '<!doctype html><html lang="sv"><head><meta charset="utf-8"><title>App</title></head>' \
        '<body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>'
MAIN = "import React from 'react'\nimport { createRoot } from 'react-dom/client'\nimport App from './App'\n" \
       "createRoot(document.getElementById('root')).render(<App/>)\n"

APP_CLEAN = "import React from 'react'\nexport default function App(){\n  return <div><h1>Ren app</h1><p>Hej Exempelby</p></div>\n}\n"
# Riskabel men byggbar + renderar: hemlighet + eval (anropas ej vid load) + innerHTML.
APP_RISKY = (
    "import React from 'react'\n"
    "const apiKey = 'sk-livesecret1234567890abcd'\n"
    "function compute(expr){ return eval(expr) }\n"
    "export default function App(){\n"
    "  const ref = React.useRef(null)\n"
    "  React.useEffect(()=>{ if(ref.current) ref.current.innerHTML = '<b>klar</b>' },[])\n"
    "  return <div ref={ref}><h1>Riskabel app</h1></div>\n"
    "}\n"
)


def build(pid, app_jsx):
    files = [
        {"path": "package.json", "content": PKG},
        {"path": "vite.config.js", "content": VITE},
        {"path": "index.html", "content": INDEX},
        {"path": "src/main.jsx", "content": MAIN},
        {"path": "src/App.jsx", "content": app_jsx},
    ]
    r = httpx.post(f"{BASE}/apps/{pid}/build", headers=H,
                   json={"title": pid, "description": "e2e codereview", "files": files}, timeout=30)
    if r.status_code != 200:
        return f"build-start {r.status_code}"
    for _ in range(80):
        time.sleep(3)
        s = httpx.get(f"{BASE}/apps/{pid}/build/status", headers=H, timeout=15).json()
        if s.get("status") in ("done", "error"):
            return s
    return {"status": "timeout"}


def main():
    for pid, jsx, want in [("e2e-cr-clean", APP_CLEAN, "GODKÄND"), ("e2e-cr-risky", APP_RISKY, "AVVISAD")]:
        s = build(pid, jsx)
        st = s.get("status") if isinstance(s, dict) else s
        cr = httpx.get(f"{BASE}/apps/{pid}/codereview", headers=H, timeout=15).json()
        kinds = sorted({f["kind"] for f in cr.get("findings", [])})
        ok = "✅" if cr.get("verdict") == want else "❌"
        print(f"{ok} {pid}: bygge={st} | verdikt={cr.get('verdict')} (väntat {want}) | "
              f"fynd={cr.get('counts')} {kinds}")
        # städa risk-appen (lämna inte AVVISAD-app publik); ren får vara kvar som ex.
        if pid == "e2e-cr-risky":
            httpx.delete(f"{BASE}/apps/{pid}", headers=H, timeout=15)


if __name__ == "__main__":
    main()
