"""Mötesgruppen ("Meetings") — vilka som får använda organisationens mötesverktyg.

**Utökad 2026-09-09:** gruppen hette Lyssna-gruppen och grindade bara mötesboten.
**Ändrat 2026-10-06 (beslut):** Transkribering och Transkript är öppna för
alla inloggade ("alla ska kunna transkribera"). Gruppen grindar nu bara Lyssna.
**Ändrat 2026-11-02 (beslut):** Transkribering och Transkript ligger i en egen
funktionsgrupp (funktionsgrupper.py), liksom övriga verktyg utöver grunden. Den här listan
är fortfarande Lyssnas grupp, och admin-sidan /admin/grupper hanterar den via modulen här.

Beställaren vill att SAMMA krets styr alla tre mötesverktygen — Transkribering,
Transkript (spela in möte) och Lyssna (mötesbot) — och att pilotanvändaren inte
ens ser dem. Lagringen är oförändrad (`_lyssnagrupp.json`, `LYSSNA_EMAILS`), så
ingen som redan är tillagd tappar sin behörighet; det är bara vad medlemskapet
öppnar som blivit bredare. `far_anvanda_moteverktyg()` är det namn som ska
användas framåt; `far_anvanda_lyssna` finns kvar som alias.

Alla tre hanterar inspelat tal från möten med människor som inte själva klickade
i FormA(I). Det är samma sorts handling, och därför samma krets.

--- Ursprunglig beskrivning ---
Lyssna-gruppen — vilka som får skicka in mötesboten i ett Teams-möte.

Samma mönster som `admins.py` och `dataadmins.py`: frö-lista från konfigurationen
(`LYSSNA_EMAILS`, permanenta och kan inte tas bort i UI) + en redigerbar lista i
projekt-volymen (`_lyssnagrupp.json`). Admins är **superset** — de kommer alltid in.

**Varför Lyssna har en egen grupp och inte bara funktionsflaggan:** flaggan är av
eller på för alla. Att skicka in en bot i ett möte är en annan sorts handling än
att sammanfatta en text — boten sitter med bland människor, spelar in dem och
namnger den som skickade in den i deltagarlistan. Det ska vara en avgränsad krets
som gör det, inte alla med ett konto.

**Gruppen bor i FormA(I), inte i Entra** (beslut 2026-09-08). SSO:n skickar inga
grupp-claim idag (`scope = "openid profile email offline_access"`), så en riktig
säkerhetsgrupp hade krävt både en grupp i Entra och ett grupp-claim i
app-registreringen. Priset för den här vägen: **listan synkas inte med
organisationen** — slutar någon ligger de kvar tills en admin tar bort dem.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from . import adresser
from . import admins
from .config import settings


def _path() -> str:
    p = settings.lyssnagrupp_path or os.path.join(settings.projects_dir, "_lyssnagrupp.json")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


def _norm(email: str | None) -> str:
    return (email or "").strip().lower()


def _seed() -> set[str]:
    raw = settings.lyssna_emails or ""
    return {_norm(e) for e in raw.split(",") if _norm(e)}


def _load() -> list[dict]:
    p = _path()
    if not os.path.exists(p):
        return []
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def _save(items: list[dict]) -> None:
    p = _path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def far_anvanda_moteverktyg(email: str | None) -> bool:
    """True om adressen är i gruppen (frö eller tillagd) ELLER är admin (superset).

    Gäller alla tre mötesverktygen: /transkribering, /transkript och /moten.

    En TOM grupp släpper bara in admins. Det är med flit: en ny installation ska
    inte råka stå öppen för hela organisationen bara för att ingen hunnit fylla i listan.
    """
    e = _norm(email)
    if not e:
        return False
    if e in _seed():
        return True
    if any(_norm(r.get("email")) == e for r in _load()):
        return True
    return admins.is_admin(e)


# Bakåtkompatibelt namn — anropas från äldre kod och tester.
far_anvanda_lyssna = far_anvanda_moteverktyg

# Funktionsflaggan som mötesgruppen styr. Menyerna filtreras via funktionsgrupper.py.
MOTESFUNKTIONER = ("moten",)


def lista() -> list[dict]:
    seed = _seed()
    out: dict[str, dict] = {}
    for e in sorted(seed):
        out[e] = {"email": e, "permanent": True, "added_at": None, "added_by": "konfiguration"}
    for r in _load():
        e = _norm(r.get("email"))
        if not e or e in out:
            continue
        out[e] = {"email": e, "permanent": False,
                  "added_at": r.get("added_at"), "added_by": r.get("added_by")}
    return sorted(out.values(), key=lambda r: (not r["permanent"], r["email"]))


def lagg_till(email: str, added_by: str | None = None) -> dict:
    e = _norm(email)
    if not e or "@" not in e:
        return {"ok": False, "reason": "Ogiltig e-postadress."}
    items = _load()
    if e in _seed():
        return {"ok": False, "reason": "Adressen ligger redan permanent i gruppen."}
    if any(_norm(r.get("email")) == e for r in items):
        return {"ok": False, "reason": "Adressen finns redan i gruppen."}
    items.append({"email": e, "added_at": _now(), "added_by": _norm(added_by) or "okänd"})
    _save(items)
    return {"ok": True, "email": e}


def ta_bort(email: str) -> dict:
    e = _norm(email)
    if e in _seed():
        return {"ok": False, "reason": "Permanenta medlemmar kan inte tas bort här."}
    items = _load()
    nya = [r for r in items if _norm(r.get("email")) != e]
    if len(nya) == len(items):
        return {"ok": False, "reason": "Adressen fanns inte i gruppen."}
    _save(nya)
    return {"ok": True, "email": e}


LYSSNAGRUPP_HTML = adresser.fyll(r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lyssna-gruppen &mdash; FormA(I)</title>
<style>
  :root { --navy:var(--ink); --teal:var(--accent); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris); }
  * { box-sizing: border-box; }
  body { margin:0; font-family: 'Segoe UI', Roboto, Arial, sans-serif; color:var(--navy); background:#fff; }
  header { padding:20px 28px; border-bottom:1px solid var(--line); display:flex; align-items:center; gap:16px; flex-wrap:wrap; }
  h1 { font-size:20px; margin:0; }
  header a { color:var(--teal); font-size:14px; margin-left:auto; }
  main { padding:20px 28px; max-width:760px; }
  .add { display:flex; gap:10px; margin-bottom:20px; flex-wrap:wrap; }
  .add input { flex:1; min-width:240px; padding:9px 12px; border:1px solid var(--line); border-radius:8px; font:inherit; }
  button { font:inherit; border:none; border-radius:8px; padding:9px 14px; cursor:pointer; background:var(--teal); color:#fff; font-weight:600; }
  button.remove { background:var(--tegel); padding:6px 12px; font-weight:500; }
  table { width:100%; border-collapse:collapse; }
  th, td { text-align:left; padding:11px 8px; border-bottom:1px solid var(--line); font-size:14px; }
  th { color:var(--muted); font-weight:600; }
  .tag { font-size:12px; font-weight:700; padding:3px 9px; border-radius:999px; background:var(--bg); color:var(--muted); }
  .tag.perm { background:var(--teal); color:#fff; }
  .msg { margin:0 0 16px; padding:10px 14px; border-radius:8px; font-size:14px; display:none; }
  .msg.err { display:block; background:var(--tegel-bg); color:var(--tegel); border:1px solid var(--tegel-line); }
  .msg.ok { display:block; background:var(--gran-bg); color:var(--gran); border:1px solid var(--gran-line); }
  .muted { color:var(--muted); font-size:13px; }
  .info { background:var(--bg); border-left:4px solid var(--teal); padding:12px 16px; border-radius:0 8px 8px 0; margin-bottom:20px; font-size:14px; }
</style>
</head>
<body>
<header>
  <h1>Lyssna-gruppen</h1>
  <a href="/admin">&larr; Tillbaka till granskning</a>
</header>
<main>
  <div class="info">
    Bara de som st&aring;r h&auml;r kan skicka in m&ouml;tesboten i ett Teams-m&ouml;te.
    Att skicka in en bot i ett m&ouml;te &auml;r inte som att sammanfatta en text &mdash;
    boten sitter med bland m&auml;nniskor, spelar in dem, och den som skickade in den
    st&aring;r med namn i deltagarlistan. D&auml;rf&ouml;r en avgr&auml;nsad krets.<br><br>
    <b>Listan synkas inte med organisationen.</b> Slutar n&aring;gon ligger de kvar tills
    n&aring;gon tar bort dem h&auml;r.
  </div>
  <div id="msg" class="msg"></div>
  <div class="add">
    <input id="email" type="email" placeholder="fornamn.efternamn@[[MEJLDOMAN]]" onkeydown="if(event.key==='Enter')laggTill()">
    <button onclick="laggTill()">L&auml;gg till i gruppen</button>
  </div>
  <table>
    <thead><tr><th>E-post</th><th>Typ</th><th>Tillagd</th><th></th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
  <p class="muted">Permanenta medlemmar kommer fr&aring;n serverns konfiguration
  (LYSSNA_EMAILS) och kan inte tas bort h&auml;r. Administrat&ouml;rer kommer alltid in,
  &auml;ven utan att st&aring; i listan.</p>
</main>
<script>
  function esc(s){ return (s==null?'':String(s)).replace(/[&<>"]/g, function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];}); }
  function showMsg(text, kind){ var m=document.getElementById('msg'); m.textContent=text; m.className='msg '+kind; }
  async function load(){
    try{
      var r=await fetch('/lyssnagrupp');
      if(r.status===403){ document.body.innerHTML='<main style="padding:40px 28px"><h1>Åtkomst nekad</h1><p>Du är inte administratör.</p></main>'; return; }
      var d=await r.json();
      render(d.medlemmar||[]);
    }catch(e){ showMsg('Kunde inte hämta listan: '+e, 'err'); }
  }
  function render(items){
    if(!items.length){
      document.getElementById('rows').innerHTML =
        '<tr><td colspan="4" class="muted">Gruppen är tom — just nu kommer bara administratörer in.</td></tr>';
      return;
    }
    document.getElementById('rows').innerHTML = items.map(function(a){
      var tag = a.permanent ? '<span class="tag perm">permanent</span>' : '<span class="tag">tillagd</span>';
      var when = a.added_at ? esc(a.added_at) : '—';
      var rm = a.permanent ? '' : '<button class="remove" onclick="taBort(\'' + esc(a.email) + '\')">Ta bort</button>';
      return '<tr><td>'+esc(a.email)+'</td><td>'+tag+'</td><td class="muted">'+when+'</td><td>'+rm+'</td></tr>';
    }).join('');
  }
  async function laggTill(){
    var email=document.getElementById('email').value.trim();
    if(!email){ showMsg('Skriv en e-postadress.', 'err'); return; }
    try{
      var r=await fetch('/lyssnagrupp',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email})});
      var d=await r.json();
      if(!r.ok || d.ok===false){ showMsg(d.reason || ('Fel '+r.status), 'err'); return; }
      document.getElementById('email').value='';
      showMsg('La till '+d.email+' i gruppen.', 'ok');
      load();
    }catch(e){ showMsg('Något gick fel: '+e, 'err'); }
  }
  async function taBort(email){
    if(!confirm('Ta bort '+email+' ur Lyssna-gruppen?')) return;
    try{
      var r=await fetch('/lyssnagrupp/'+encodeURIComponent(email),{method:'DELETE'});
      var d=await r.json();
      if(!r.ok || d.ok===false){ showMsg(d.reason || ('Fel '+r.status), 'err'); return; }
      showMsg('Tog bort '+email+'.', 'ok');
      load();
    }catch(e){ showMsg('Något gick fel: '+e, 'err'); }
  }
  load();
</script>
</body>
</html>""")
