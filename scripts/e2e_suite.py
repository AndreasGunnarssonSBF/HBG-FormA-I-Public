"""E2E-svit A — hela kedjan i den SÄKRA lanen, mot en riktig app-sandbox.

Det här är sådant enhetstesterna inte kan visa: att en app faktiskt genereras,
byggs och att dess runtime fungerar. Täcker:

  · generering + bygge av en "kitchen sink"-app (./data + ./files + ./me)
  · ./data CRUD, inklusive att en TOM collection ger 200 och inte ett fel
  · ./files upload/download — kontrollerar att filen är BYTE-PERFEKT tillbaka
  · ./me via X-Auth-Request-Email, och att Cf-Access-huvudet ensamt INTE ger någon identitet
    (F-SAK-01, 2026-11-21: Cloudflare Access används inte, så huvudet kan bara komma från klienten)
  · ./ai/chat svarar
  · delning: ägare begär → admin godkänner → B släpps in → ägare återkallar,
    och att en icke-ägare inte kan dela, och att en utomstående nekas
  · öppen lane: att frontier-modellen faktiskt får bädda in iframes

KÖRS INNE I app-sandbox-containern — den importerar `app.main.reg` för att
nollställa delningar mellan körningar, och `localhost:8090` är appen själv.

    docker exec -e AK=<admin-nyckel> formai-app-sandbox-1         python3 /app/scripts/e2e_suite.py

Kräver: AK. Lämnar efter sig apparna `e2e-suite-*` i sandboxen.
"""
import os, json, time, httpx
AK=os.environ['AK']; BASE='http://localhost:8090'
ADM={'X-Admin-Key':AK,'Content-Type':'application/json'}
OWNER='e2e.owner@kommun.example'; USERB='e2e.userb@kommun.example'; USERC='e2e.userc@kommun.example'
res=[]
def check(name, cond, detail=''):
    res.append((name,bool(cond),detail)); print(('PASS' if cond else 'FAIL')+f'  {name}'+(f'  [{detail}]' if detail else ''), flush=True)
def gen(pid, prompt, ol, owner=OWNER):
    files={};model=None;err=None; h=dict(ADM); h['X-Auth-Request-Email']=owner
    try:
      with httpx.Client(timeout=httpx.Timeout(connect=10,read=300,write=30,pool=10)) as c:
        with c.stream('POST',f'{BASE}/apps/{pid}/generate',headers=h,json={'prompt':prompt,'open_lane':ol}) as r:
            if r.status_code!=200: return None,None,f'HTTP {r.status_code}'
            for line in r.iter_lines():
                if not line or not line.startswith('data:'): continue
                try: ev=json.loads(line[5:].strip())
                except: continue
                t=ev.get('type')
                if t=='start': model=ev.get('model')
                elif t=='file': files[ev['path']]=ev.get('content','')
                elif t=='done': break
                elif t=='error': err=ev.get('message'); break
    except Exception as e: return None,None,f'EXC {e}'
    return files, model, err
def build(pid, fdict, ol, owner=OWNER):
    fl=[{'path':p,'content':c,'encoding':'utf8'} for p,c in fdict.items()]; h=dict(ADM); h['X-Auth-Request-Email']=owner
    r=httpx.post(f'{BASE}/apps/{pid}/build',headers=h,json={'title':pid,'description':pid,'open_lane':ol,'files':fl},timeout=60)
    if r.status_code!=200: return 'http-err', f'{r.status_code}:{r.text[:120]}'
    for _ in range(160):
        time.sleep(2.5)
        s=httpx.get(f'{BASE}/apps/{pid}/build/status',headers=ADM,timeout=30).json()
        if s.get('status') in ('done','error'): return s.get('status'), (s.get('errors') or s.get('error'))
    return 'timeout', None
def H(email=OWNER, **extra):
    """Identitet som Traefik ger den inloggade (X-Auth-Request-Email). Sviten anropar app-sandbox
    direkt på localhost, alltså bakom strip-identity – där är huvudet det som SSO har satt."""
    return {'X-Auth-Request-Email':email, **extra}
def J(r):
    try: return r.json()
    except: return {}

KS='e2e-suite-ks'
print('### BYGGER kitchen-sink (./data+./files+./me)', flush=True)
files,model,err=gen(KS,'Bygg ett internt verktyg dar man skapar anteckningar (titel+text) som sparas och listas, kan ladda upp en bildbilaga, och som halsar inloggad anvandare vid namn.',False)
check('KS generering', bool(files) and not err, f'model={model} files={len(files) if files else 0} err={err}')
if files:
    st,e=build(KS,files,False); check('KS bygge', st=='done', f'status={st} {e if st!="done" else ""}')

print('### RUNTIME ./data CRUD', flush=True)
try:
    r=httpx.post(f'{BASE}/app/{KS}/data/notes',headers=H(**{'Content-Type':'application/json'}),json={'title':'T1','text':'hej'},timeout=20); rid=J(r).get('id')
    check('data POST',(r.status_code==200 and rid),f'{r.status_code} id={rid}')
    r=httpx.get(f'{BASE}/app/{KS}/data/notes',headers=H(),timeout=20); recs=J(r).get('records')
    check('data GET list',(r.status_code==200 and isinstance(recs,list) and len(recs)>=1),f'{r.status_code} n={len(recs) if isinstance(recs,list) else None}')
    r=httpx.get(f'{BASE}/app/{KS}/data/tomt',headers=H(),timeout=20); check('data tom collection ger 200 (ej fel)', r.status_code==200, f'{r.status_code}')
    if rid:
        r=httpx.put(f'{BASE}/app/{KS}/data/notes/{rid}',headers=H(**{'Content-Type':'application/json'}),json={'title':'T1b','text':'x'},timeout=20); check('data PUT',r.status_code==200,f'{r.status_code}')
        r=httpx.get(f'{BASE}/app/{KS}/data/notes/{rid}',headers=H(),timeout=20); check('data PUT persisterad', J(r).get('data',{}).get('title')=='T1b', f"{J(r).get('data',{}).get('title')}")
        r=httpx.delete(f'{BASE}/app/{KS}/data/notes/{rid}',headers=H(),timeout=20); check('data DELETE', r.status_code in (200,204), f'{r.status_code}')
except Exception as e: check('data CRUD (exception)', False, str(e))

print('### RUNTIME ./files', flush=True)
try:
    blob=os.urandom(2048)
    r=httpx.post(f'{BASE}/app/{KS}/files',headers=H(**{'X-Filename':'t.bin','Content-Type':'application/octet-stream'}),content=blob,timeout=20); fid=J(r).get('id')
    check('files upload',(r.status_code==200 and fid),f'{r.status_code} id={fid}')
    if fid:
        r=httpx.get(f'{BASE}/app/{KS}/files/{fid}',headers=H(),timeout=20); check('files download byte-perfekt',(r.status_code==200 and r.content==blob),f'{r.status_code} len={len(r.content)}')
        r=httpx.delete(f'{BASE}/app/{KS}/files/{fid}',headers=H(),timeout=20); check('files delete',r.status_code in (200,204),f'{r.status_code}')
except Exception as e: check('files (exception)', False, str(e))

print('### RUNTIME ./me', flush=True)
try:
    r=httpx.get(f'{BASE}/app/{KS}/me',headers={'X-Auth-Request-Email':OWNER},timeout=20); check('me via X-Auth', J(r).get('email')==OWNER, f"{r.status_code} {J(r)}")
    r=httpx.get(f'{BASE}/app/{KS}/me',headers={'Cf-Access-Authenticated-User-Email':OWNER},timeout=20); check('Cf-Access ensamt ger ingen identitet', J(r).get('email')!=OWNER, f'{r.status_code} {J(r).get("email")}')
except Exception as e: check('me (exception)', False, str(e))

print('### RUNTIME ./ai/chat', flush=True)
try:
    r=httpx.post(f'{BASE}/app/{KS}/ai/chat',headers=H(**{'Content-Type':'application/json'}),json={'messages':[{'role':'user','content':'Svara kort: hej'}]},timeout=120)
    j=J(r); content=(j.get('choices',[{}])[0].get('message',{}).get('content') if isinstance(j.get('choices'),list) else j.get('reply') or str(j))
    check('ai/chat svarar 200 + innehåll',(r.status_code==200 and content and len(str(content))>0),f'{r.status_code} {str(content)[:60]}')
except Exception as e: check('ai/chat (exception)', False, str(e))

print('### DELNING + ÅTKOMST', flush=True)
from app.main import reg
for em in (USERB,USERC):
    try: reg.revoke_share(KS,em)
    except: pass
def gate(email):
    return httpx.get(f'{BASE}/access/gate',headers=H(email, **{'X-Forwarded-Uri':f'/app/{KS}/'}),timeout=15).status_code
try:
    r=httpx.post(f'{BASE}/app/{KS}/share',headers=H(**{'Content-Type':'application/json'}),json={'email':USERB},timeout=15); check('ägare begär delning',r.status_code==200,f'{r.status_code}'); sid=J(r).get('share',{}).get('id')
    r=httpx.post(f'{BASE}/app/{KS}/share',headers=H(USERC, **{'Content-Type':'application/json'}),json={'email':'z@kommun.example'},timeout=15); check('icke-ägare nekas dela (403)',r.status_code==403,f'{r.status_code}')
    check('B nekas FÖRE godkännande (403)', gate(USERB)==403, f'gate={gate(USERB)}')
    if sid:
        r=httpx.post(f'{BASE}/shares/{sid}/approve',headers=ADM,timeout=15); check('admin godkänner',r.status_code==200,f'{r.status_code}')
    check('B får åtkomst EFTER godkännande (204)', gate(USERB)==204, f'gate={gate(USERB)}')
    check('ägare har åtkomst (204)', gate(OWNER)==204, f'gate={gate(OWNER)}')
    check('utomstående C nekas (403)', gate(USERC)==403, f'gate={gate(USERC)}')
    r=httpx.delete(f'{BASE}/app/{KS}/share?email={USERB}',headers=H(),timeout=15); check('ägare återkallar',r.status_code==200,f'{r.status_code}')
    check('B nekas efter återkallande (403)', gate(USERB)==403, f'gate={gate(USERB)}')
except Exception as e: check('delning (exception)', False, str(e))

print('### BYGGER öppen lane med embed', flush=True)
OL='e2e-suite-open'
files,model,err=gen(OL,'Skapa en festsida med en inbaddad Spotify-spelare (iframe) och en YouTube-video.',True)
check('Open generering frontier',(bool(files) and not err),f'model={model} files={len(files) if files else 0}')
if files:
    code=' '.join(files.values()).lower(); check('Open: iframe-embed i koden','<iframe' in code,f'iframe={"<iframe" in code}')
    st,e=build(OL,files,True); check('Open bygge',st=='done',f'status={st} {e if st!="done" else ""}')

p=sum(1 for _,ok,_ in res if ok); f=len(res)-p
print(f'\n=== SAMMANFATTNING: PASS {p}/{len(res)}  FAIL {f} ===', flush=True)
for n,ok,d in res:
    if not ok: print(f'  FAIL: {n}  [{d}]', flush=True)
print('=== SUITE KLAR ===', flush=True)
