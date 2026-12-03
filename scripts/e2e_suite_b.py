"""E2E-svit B — det som ska GÅ FEL, plus klassningen och reparationsloopen.

Svit A visar att det som ska fungera fungerar. Den här visar att grindarna
håller — och de flesta av dessa fel är tysta om de slutar fungera:

  · klassningsmatrisen: personnummer/diagnoser och personuppgifter tvingas till
    lokal modell, öppen klass får frontier, intern hamnar på formai-cloud
  · en tom app ska FALLA i smoke-testet (annars levereras vita sidor)
  · en JS-krasch ska FALLA
  · ett externt <script> i main-frame ska FALLA — iframe-isoleringen får inte
    ha ett hål bredvid sig
  · ett påhittat npm-paket ska nekas (skydd mot hallucinerade beroenden)
  · DATAISOLERING: app B får inte kunna läsa app A:s data
  · reparationsloopen: bygget ska självläka inom tre försök när modellen får
    felmeddelandena tillbaka

KÖRS INNE I app-sandbox-containern (når `policy:8000` över formai-net).

    docker exec -e AK=<admin-nyckel> formai-app-sandbox-1         python3 /app/scripts/e2e_suite_b.py

Kräver: AK. Lämnar efter sig apparna `e2e-b-*` i sandboxen.
"""
import os, json, time, httpx
AK=os.environ['AK']; BASE='http://localhost:8090'; ADM={'X-Admin-Key':AK,'Content-Type':'application/json'}
OWNER='e2e.owner@kommun.example'
res=[]
def check(n,c,d=''): res.append((n,bool(c),d)); print(('PASS' if c else 'FAIL')+f'  {n}'+(f'  [{d}]' if d else ''),flush=True)
def J(r):
    try: return r.json()
    except: return {}
def build(pid,fd,ol,owner=OWNER):
    fl=[{'path':p,'content':c,'encoding':'utf8'} for p,c in fd.items()]; h=dict(ADM); h['X-Auth-Request-Email']=owner
    r=httpx.post(f'{BASE}/apps/{pid}/build',headers=h,json={'title':pid,'description':pid,'open_lane':ol,'files':fl},timeout=60)
    if r.status_code!=200: return 'http-err',f'{r.status_code}:{r.text[:120]}'
    for _ in range(180):
        time.sleep(2.5); s=httpx.get(f'{BASE}/apps/{pid}/build/status',headers=ADM,timeout=30).json()
        if s.get('status') in ('done','error'): return s.get('status'),(s.get('errors') or s.get('error'))
    return 'timeout',None
def gen(pid,prompt,ol,messages=None,owner=OWNER):
    files={};model=None;err=None;raw=[]; h=dict(ADM); h['X-Auth-Request-Email']=owner
    body={'open_lane':ol}; 
    if messages: body['messages']=messages
    else: body['prompt']=prompt
    with httpx.Client(timeout=httpx.Timeout(connect=10,read=300,write=30,pool=10)) as c:
        with c.stream('POST',f'{BASE}/apps/{pid}/generate',headers=h,json=body) as r:
            if r.status_code!=200: return None,None,f'HTTP {r.status_code}',''
            for line in r.iter_lines():
                if not line or not line.startswith('data:'): continue
                try: ev=json.loads(line[5:].strip())
                except: continue
                t=ev.get('type')
                if t=='start': model=ev.get('model')
                elif t=='token': raw.append(ev.get('text',''))
                elif t=='file': files[ev['path']]=ev.get('content','')
                elif t=='done': break
                elif t=='error': err=ev.get('message'); break
    return files,model,err,''.join(raw)

# ---- 5. KLASSNINGS-MATRIS (snabb) ----
print('### KLASSNINGS-MATRIS',flush=True)
GM='http://policy:8000/classification/guard-model'
def klass(desc, rc=None, rm='formai-cloud'):
    b={'description':desc,'requested_model':rm}
    if rc: b['requested_class']=rc
    return httpx.post(GM,json=b,timeout=15).json()
k=klass('App med kommuninvanares personnummer och diagnoser'); check('känsligt -> formai-coder',k.get('effective_model')=='formai-coder',str(k))
k=klass('Lista med anstalldas namn och e-post'); check('personuppgift -> formai-coder',k.get('effective_model')=='formai-coder',str(k))
k=klass('En festsida med nedrakning',rc='öppen',rm='formai-frontier'); check('öppen+frontier -> frontier',k.get('effective_model')=='formai-frontier',str(k))
k=klass('Ett internt verktyg for att boka motesrum'); check('intern -> formai-cloud',k.get('effective_model')=='formai-cloud',str(k))

# Hjälp: minimal giltig app-bas
def MIN(appjsx, idx=None, pkg=None):
    return {
     'package.json': pkg or '{"name":"e2e-b","private":true,"version":"0.0.0","type":"module","scripts":{"build":"vite build"},"dependencies":{"react":"^18.3.1","react-dom":"^18.3.1"},"devDependencies":{"vite":"^5.4.0","@vitejs/plugin-react":"^4.3.1"}}',
     'index.html': idx or '<!doctype html><html><head><meta charset="utf-8"></head><body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>',
     'vite.config.js':'import react from "@vitejs/plugin-react";\nexport default { base: "./", plugins: [react()] };\n',
     'src/main.jsx':'import React from "react";\nimport { createRoot } from "react-dom/client";\nimport App from "./App.jsx";\ncreateRoot(document.getElementById("root")).render(<App/>);\n',
     'src/App.jsx': appjsx,
    }

# ---- 3. NEGATIV SMOKE: tom app ----
print('### NEGATIV: tom app ska falla',flush=True)
st,e=build('e2e-b-empty', MIN('export default function App(){ return null; }\n'), False)
check('tom app -> bygget FALLER (smoke fångar)', st=='error', f'status={st} {str(e)[:80]}')

# ---- 4. NEGATIV SMOKE: JS-krasch ----
print('### NEGATIV: JS-krasch ska falla',flush=True)
st,e=build('e2e-b-jserr', MIN('export default function App(){ const x=undefined; return <div>{x.foo}</div>; }\n'), False)
check('JS-krasch -> bygget FALLER', st=='error', f'status={st} {str(e)[:80]}')

# ---- 5. SÄKERHET: externt main-frame script ----
print('### SÄKERHET: externt <script> i main-frame ska flaggas',flush=True)
idx='<!doctype html><html><head><meta charset="utf-8"><script src="https://cdn.jsdelivr.net/npm/evil-xyz@1/e.js"></script></head><body><div id="root"></div><script type="module" src="/src/main.jsx"></script></body></html>'
st,e=build('e2e-b-extscript', MIN('export default function App(){ return <div><h1>Hej</h1></div>; }\n', idx=idx), False)
check('externt script (main-frame) -> FALLER (iframe-fix inte hål)', st=='error', f'status={st} {str(e)[:80]}')

# ---- 6. SÄKERHET: påhittat npm-paket ----
print('### SÄKERHET: påhittat npm-paket ska nekas',flush=True)
pkg='{"name":"e2e-b","private":true,"version":"0.0.0","type":"module","scripts":{"build":"vite build"},"dependencies":{"react":"^18.3.1","react-dom":"^18.3.1","this-package-does-not-exist-zzz999":"^1.0.0"},"devDependencies":{"vite":"^5.4.0","@vitejs/plugin-react":"^4.3.1"}}'
st,e=build('e2e-b-fakepkg', MIN('export default function App(){ return <div>Hej</div>; }\n', pkg=pkg), False)
check('påhittat paket -> bygget FALLER', st=='error', f'status={st} {str(e)[:80]}')

# ---- 7. DATAISOLERING ----
print('### DATAISOLERING mellan appar',flush=True)
stA,_=build('e2e-b-isoA', MIN('export default function App(){ return <div>A</div>; }\n'), False)
stB,_=build('e2e-b-isoB', MIN('export default function App(){ return <div>B</div>; }\n'), False)
if stA=='done' and stB=='done':
    httpx.post(f'{BASE}/app/e2e-b-isoA/data/hem',headers={'Content-Type':'application/json'},json={'secret':'A-data'},timeout=20)
    rb=httpx.get(f'{BASE}/app/e2e-b-isoB/data/hem',timeout=20); recsB=J(rb).get('records') or []
    leaked=any('A-data' in json.dumps(x) for x in recsB)
    check('app B ser INTE app A:s data', not leaked, f'B records={len(recsB)} leaked={leaked}')
else:
    check('dataisolering (kunde bygga bägge)', False, f'A={stA} B={stB}')

# ---- 2. REPARATIONSLOOP (codestral självläker) ----
print('### REPARATIONSLOOP (codestral)',flush=True)
P='Bygg ett internt verktyg med flera komponenter: en lista, ett formular och en detaljvy, i separata filer.'
files,model,err,raw=gen('e2e-b-repair', P, False)
check('repair: forsta generering', bool(files), f'model={model} files={len(files) if files else 0}')
attempt=0; final=None
if files:
    hist=[{'role':'user','content':P},{'role':'assistant','content':raw}]
    cur=dict(files)
    for attempt in range(1,4):
        st,e=build('e2e-b-repair', cur, False)
        if st=='done': final='done'; break
        errs=e if isinstance(e,list) else [str(e)]
        rep=('Bygget misslyckades med foljande fel:\n- '+'\n- '.join(map(str,errs))[:1500]+
             '\n\nSkriv om ENDAST de filer som behovs for att fixa felen. Returnera hela filer som <boltAction type="file" filePath="...">-block.')
        msgs=hist+[{'role':'user','content':rep}]
        nf,_,_,nraw=gen('e2e-b-repair', None, False, messages=msgs)
        if not nf: final='gen-fail'; break
        cur.update(nf); hist+=[{'role':'user','content':rep},{'role':'assistant','content':nraw}]
    else:
        st,e=build('e2e-b-repair', cur, False); final='done' if st=='done' else 'kvar-fel'
    check(f'repair: bygget lyckas inom 3 forsok (forsok={attempt})', final=='done', f'final={final}')

p=sum(1 for _,ok,_ in res if ok); f=len(res)-p
print(f'\n=== SAMMANFATTNING SUITE B: PASS {p}/{len(res)}  FAIL {f} ===',flush=True)
for n,ok,d in res:
    if not ok: print(f'  FAIL: {n}  [{d}]',flush=True)
print('=== SUITE B KLAR ===',flush=True)
