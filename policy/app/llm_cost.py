"""Admin-sida "AI-kostnad" (/kostnad) — visar total LLM-kostnad + budgetläge.

Single source of truth: hämtar samma data som felfixarens statuspanel INTERNT
från agent-fixer (`/llm-status`) på formai-net. Så master-nyckeln stannar i
felfixarens cron-jobb (felfixare_spend_snapshot) — policy behöver den inte.
Faller tillbaka på ett tydligt meddelande om felfixaren inte svarar."""
from __future__ import annotations

import os

import httpx

# agent-fixer nås internt på formai-net (samma nät som policy). Override via env vid behov.
FELFIXARE_URL = os.environ.get("FELFIXARE_URL", "http://agent-fixer:8080").rstrip("/")


async def fetch_cost(user_email: str) -> dict:
    """Hämtar LLM-status/kostnad från felfixaren. Returnerar dict eller {'error': ...}."""
    try:
        async with httpx.AsyncClient(timeout=20.0) as c:
            r = await c.get(
                f"{FELFIXARE_URL}/llm-status",
                headers={"X-Auth-Request-Email": user_email or "policy-internal"},
            )
        if r.status_code == 200:
            return r.json()
        return {"error": f"felfixaren svarade {r.status_code}"}
    except httpx.HTTPError as e:
        return {"error": f"kunde inte nå felfixaren: {e}"}


KOSTNAD_HTML = r"""<!DOCTYPE html>
<html lang="sv"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI-kostnad — FormA(I)</title><style>
 body{font-family:system-ui,Segoe UI,Arial,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;color:var(--ink)}
 h1{color:var(--tegel)} .card{border:1px solid var(--tegel-line);border-radius:12px;padding:1.1rem 1.2rem;margin:.9rem 0;background:#fff}
 .big{font-size:2rem;font-weight:700;color:var(--tegel);margin:.2rem 0}
 .muted{color:#775} button{background:var(--tegel);color:#fff;border:0;border-radius:8px;padding:.5rem 1rem;cursor:pointer;font:inherit}
 .statusrow{display:flex;align-items:center;gap:.6rem;margin:.4rem 0;font-size:.95rem}
 .bar{flex:1;height:10px;background:#eee;border-radius:999px;overflow:hidden}
 .bar>span{display:block;height:100%;border-radius:999px}
 .b-ok>span{background:var(--gran)} .b-warn>span{background:var(--sommar-dot)} .b-capped>span{background:var(--tegel)} .b-unknown>span{background:#9aa}
 .pill{font-size:.72rem;font-weight:700;padding:.05rem .45rem;border-radius:999px;margin-left:.3rem}
 .p-ok{background:var(--gran-bg);color:var(--gran)} .p-warn{background:var(--sommar-bg);color:var(--ink)} .p-capped{background:var(--tegel-bg);color:var(--tegel)} .p-unknown{background:var(--bris);color:#556}
 .dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:.4rem;vertical-align:middle}
 .d-ok{background:var(--gran)} .d-down{background:var(--tegel)} .d-unknown{background:var(--sommar-dot)}
 table{border-collapse:collapse;width:100%;font-size:.92rem} td{padding:.25rem .3rem;border-bottom:1px solid var(--tegel-line)}
 td.r{text-align:right;white-space:nowrap}
</style></head><body>
<h1>AI-kostnad</h1>
<p class="muted">Samlad kostnad för AI-modellerna i FormA(I)/Skapa, och hur nära budgettaket vi är.
Uppdateras automatiskt. Endast för administratörer.</p>
<div id="content"><p class="muted">Laddar…</p></div>
<div style="margin-top:1rem"><button id="refresh">Uppdatera nu</button>
 <span class="muted" id="meta" style="margin-left:.6rem;font-size:.85rem"></span></div>
<script>
const BSTAT={ok:{p:'p-ok',t:'OK'},warn:{p:'p-warn',t:'Nära taket'},capped:{p:'p-capped',t:'I taket!'},unknown:{p:'p-unknown',t:'Okänt'}};
const MSTAT={ok:{d:'d-ok',t:'svarar'},down:{d:'d-down',t:'svarar inte'},unknown:{d:'d-unknown',t:'kunde ej kontrolleras'}};
function esc(s){return (s||'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
function fmtDate(iso){if(!iso)return '';try{return new Date(iso).toLocaleDateString('sv-SE');}catch(e){return '';}}
function fmtDateTime(iso){if(!iso)return '';try{return new Date(iso).toLocaleString('sv-SE',{dateStyle:'short',timeStyle:'short'});}catch(e){return '';}}
async function load(force){const box=document.getElementById('content');
 try{const r=await fetch('kostnad/data'+(force?'?force=1':''));const d=await r.json();
  if(d.error){box.innerHTML='<div class="card"><b>Kunde inte hämta kostnaden.</b><div class="muted">'+esc(d.error)+'</div></div>';return;}
  // Total
  let html='<div class="card">';
  if(d.total_spend!=null){
   html+='<div class="muted">Total AI-kostnad hittills (sedan start)</div><div class="big">$'+d.total_spend+'</div>';
   if((d.per_model||[]).length){html+='<table>'+d.per_model.map(m=>'<tr><td>'+esc(m.model)+'</td><td class="r">$'+m.spend+'</td></tr>').join('')+'</table>';}
  } else { html+='<div class="muted">Totalsumman är inte tillgänglig ännu (uppdateras var 10:e minut).</div>'; }
  html+='</div>';
  // Budgetar (denna period)
  const budgets=(d.budgets||[]).map(b=>{const s=BSTAT[b.status]||BSTAT.unknown;const pct=Math.min(100,b.percent||0);
   const meta=[]; if(b.reset)meta.push('nollställs '+fmtDate(b.reset)); if(b.last_active)meta.push('senast använd '+fmtDateTime(b.last_active));
   const tot=(b.total!=null)?'<b>totalt $'+b.total+'</b> <span class="muted">·</span> ':'';
   return '<div class="statusrow"><span style="min-width:12rem">'+esc(b.label)+'</span>'+
    '<span class="bar b-'+b.status+'"><span style="width:'+pct+'%"></span></span>'+
    '<span style="min-width:12rem;text-align:right">'+tot+'$'+b.spend+'/$'+b.budget+' <span class="muted">denna period</span></span>'+
    '<span class="pill '+s.p+'">'+s.t+'</span></div>'+
    (meta.length?'<div class="muted" style="font-size:.78rem;margin:-.15rem 0 .45rem 12.6rem">'+meta.join(' · ')+'</div>':'');}).join('');
  if(budgets){html+='<div class="card"><b>Budget (nuläge mot taket)</b>'+budgets+
   (d.note?'<div class="muted" style="font-size:.82rem;margin-top:.4rem">ⓘ '+esc(d.note)+'</div>':'')+'</div>';}
  // Modell-hälsa
  const models=(d.models||[]).map(m=>{const s=MSTAT[m.status]||MSTAT.unknown;
   return '<span style="display:inline-block;margin:.15rem 1rem .15rem 0"><span class="dot '+s.d+'"></span>'+esc(m.name)+' <span class="muted" style="font-size:.82rem">('+s.t+')</span></span>';}).join('');
  if(models){html+='<div class="card"><b>Modeller</b><div style="margin-top:.4rem">'+models+'</div></div>';}
  box.innerHTML=html;
  const dt=d.checked_at?new Date(d.checked_at*1000).toLocaleTimeString('sv-SE',{hour:'2-digit',minute:'2-digit'}):'';
  document.getElementById('meta').textContent=dt?('kontrollerad '+dt):'';
 }catch(e){box.innerHTML='<div class="card"><b>Kunde inte hämta kostnaden just nu.</b></div>';}}
document.getElementById('refresh').onclick=()=>load(true);
load(false);
</script></body></html>"""
