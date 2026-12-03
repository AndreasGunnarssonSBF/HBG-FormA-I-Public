"""Reparationsloopen isolerad — matar tillbaka byggfelen till modellen.

Samma loop som i svit B, men ensam och lättare att köra om när man petar på
prompten eller på felformateringen. Bygger, tar felen, ber modellen skriva om
ENDAST de filer som behövs, och försöker igen.

KÖRS INNE I app-sandbox-containern.

    docker exec -e AK=<admin-nyckel> formai-app-sandbox-1         python3 /app/scripts/e2e_repair.py

Kräver: AK.
"""
import os, json, time, httpx
AK=os.environ['AK']; BASE='http://localhost:8090'; ADM={'X-Admin-Key':AK,'Content-Type':'application/json'}
OWNER='e2e.owner@kommun.example'
def build(pid,fd):
    fl=[{'path':p,'content':c,'encoding':'utf8'} for p,c in fd.items()]; h=dict(ADM); h['X-Auth-Request-Email']=OWNER
    r=httpx.post(f'{BASE}/apps/{pid}/build',headers=h,json={'title':pid,'description':pid,'open_lane':False,'files':fl},timeout=60)
    if r.status_code!=200: return 'http-err',f'{r.status_code}'
    for _ in range(180):
        time.sleep(2.5); s=httpx.get(f'{BASE}/apps/{pid}/build/status',headers=ADM,timeout=30).json()
        if s.get('status') in ('done','error'): return s.get('status'),(s.get('errors') or s.get('error'))
    return 'timeout',None
def gen(pid,prompt=None,messages=None):
    files={};model=None;err=None;raw=[]; h=dict(ADM); h['X-Auth-Request-Email']=OWNER
    body={'open_lane':False}
    if messages: body['messages']=messages
    else: body['prompt']=prompt
    with httpx.Client(timeout=httpx.Timeout(connect=10,read=400,write=30,pool=10)) as c:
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
# 3 personuppgifts-prompter (routas till codestral) genom repair-loopen
PROMPTS=[
 ('rep-namn','Bygg ett anmalningsformular dar anstallda anmaler sig med namn och avdelning, sparar och listar anmalningar, och halsar anvandaren vid namn.'),
 ('rep-reg','Ett arende-register for personuppgifter: skapa arende med personnamn, status och anteckning, lista och markera klart, sparas mellan besok.'),
 ('rep-multi','Ett internt HR-verktyg med flera vyer i separata filer: lista over medarbetare (namn, avdelning), detaljvy och ett formular for ny medarbetare.'),
]
for pid,P in PROMPTS:
    files,model,err,raw=gen(pid,prompt=P)
    print(f'### {pid}: model={model} files={len(files) if files else 0} err={err}',flush=True)
    if not files: print('  ABORT gen',flush=True); continue
    hist=[{'role':'user','content':P},{'role':'assistant','content':raw}]; cur=dict(files); final=None; att=0
    for att in range(0,4):
        st,e=build(pid,cur)
        if st=='done': final=f'done@forsok{att}'; break
        errs=e if isinstance(e,list) else [str(e)]
        print(f'  forsok {att}: bygg-fel -> lagar: {str(errs)[:90]}',flush=True)
        rep='Bygget misslyckades:\n- '+('\n- '.join(map(str,errs)))[:1400]+'\n\nSkriv om ENDAST filerna som behovs for att fixa felen. Returnera hela filer som <boltAction type="file" filePath="...">-block.'
        nf,_,_,nraw=gen(pid,messages=hist+[{'role':'user','content':rep}])
        if not nf: final=f'gen-fail@forsok{att}'; break
        cur.update(nf); hist+=[{'role':'user','content':rep},{'role':'assistant','content':nraw}]
    else:
        final='kvar-fel-efter-3'
    print(f'  RESULTAT {pid}: {final}',flush=True)
print('=== REPAIR-TEST KLAR ===',flush=True)
