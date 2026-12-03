"""Jämför byggmodeller på SAMMA prompt — hur lång tid de tar och vad de producerar.

Användes för att välja byggmodell (LOGG: modellstrategi). Kör varje modell med
`keep_alive: 0` så att den laddas ur GPU:n mellan varven — annars mäter man
cacheeffekter i stället för modellen.

KÖRS INNE I app-sandbox-containern: den importerar `app.generate` för att få
exakt den systemprompt som byggena faktiskt använder, och når `ollama:11434`
över formai-net. Från värden fungerar den inte.

    docker exec -e AK=<admin-nyckel> formai-app-sandbox-1         python3 /app/scripts/bench.py

Kräver: AK (admin-nyckeln).
"""
import os, time, httpx
from app import generate
SYS = generate.FORMA_BUILD_SYSTEM_PROMPT
BASE='http://localhost:8090'; OLL='http://ollama:11434/api/chat'
AK=os.environ['AK']; H={'X-Admin-Key':AK,'Content-Type':'application/json'}
PROMPT=("Bygg ett internt anmalningsformular till fika: man fyller i sin avdelning och valjer en tid, "
        "anmalan sparas och listas, och appen halsar anvandaren vid namn. Visa en snygg lista over anmalda.")
MODELS=['qwen3-coder:30b','qwen2.5-coder:32b','codestral:22b']
def gen(model):
    t0=time.time()
    try:
        r=httpx.post(OLL, json={'model':model,'messages':[{'role':'system','content':SYS},{'role':'user','content':PROMPT}],
            'stream':False,'keep_alive':0,'options':{'temperature':0.2,'num_ctx':16384,'num_predict':8192}}, timeout=1200)
    except Exception as e:
        return None, f'EXC {type(e).__name__}: {e}', round(time.time()-t0,1)
    dt=round(time.time()-t0,1)
    if r.status_code!=200: return None, f'HTTP {r.status_code}: {r.text[:200]}', dt
    text=r.json().get('message',{}).get('content','')
    return generate.parse_files(text), len(text), dt
def build(pid, fdict):
    fl=[{'path':p,'content':c,'encoding':'utf8'} for p,c in fdict.items()]
    r=httpx.post(f'{BASE}/apps/{pid}/build', headers=H, json={'title':pid,'description':pid,'open_lane':False,'files':fl}, timeout=60)
    if r.status_code!=200: return 'http-err', f'{r.status_code}:{r.text[:150]}', None
    t0=time.time()
    for _ in range(160):
        time.sleep(2.5)
        try: s=httpx.get(f'{BASE}/apps/{pid}/build/status', headers=H, timeout=30).json()
        except Exception as e: s={'status':'pollerr','error':str(e)}
        st=s.get('status')
        if st in ('done','error','http-err','pollerr'): return st, (s.get('errors') or s.get('error')), round(time.time()-t0,1)
    return 'timeout', None, None
for m in MODELS:
    print(f'### MODEL {m}', flush=True)
    files, meta, gdt = gen(m)
    if files is None: print(f'  GEN FAIL: {meta} ({gdt}s)\n', flush=True); continue
    fd={f["path"]:f["content"] for f in files}
    print(f'  gen: {len(fd)} filer, {meta} tecken, {gdt}s | package.json={"package.json" in fd} index.html={"index.html" in fd}', flush=True)
    pid='bench-'+m.replace(':','-').replace('.','')
    st, err, bdt = build(pid, fd)
    ok = (st=='done')
    print(f'  build: {st} ({bdt}s) ' + ('OK' if ok else f'ERR={err}'), flush=True)
    if ok:
        try:
            pr=httpx.get(f'{BASE}/app/{pid}/', timeout=20); print(f'  preview: HTTP {pr.status_code} bytes={len(pr.text)}', flush=True)
        except Exception as e: print(f'  preview EXC {e}', flush=True)
    print('', flush=True)
print('=== BENCH KLAR ===', flush=True)
