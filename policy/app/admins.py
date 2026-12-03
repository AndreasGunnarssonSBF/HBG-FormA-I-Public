"""Admin-behörighet för FormA(I).

Vem som är administratör styrs av:
  1. En "permanent" frö-lista från konfiguration (ADMIN_EMAILS) — kan inte tas bort
     via gränssnittet, så att man aldrig kan låsa ut sig själv.
  2. En redigerbar lista som lagras i projekt-volymen (_admins.json) och hanteras
     från admin-sidan (/admin/users).

Identiteten kommer från SSO/Cloudflare Access (e-post). Jämförelse sker
gemen-okänsligt och trimmat. Lägg alltid bakom SSO + Traefik."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from . import adresser
from .config import settings


def _path() -> str:
    p = settings.admins_path or os.path.join(settings.projects_dir, "_admins.json")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


def _norm(email: str | None) -> str:
    return (email or "").strip().lower()


def _seed_emails() -> set[str]:
    """Permanenta admins från konfiguration (kommaseparerat)."""
    raw = settings.admin_emails or ""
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


def is_admin(email: str | None) -> bool:
    """True om e-posten är permanent admin (frö) eller finns i den redigerbara listan."""
    e = _norm(email)
    if not e:
        return False
    if e in _seed_emails():
        return True
    return any(_norm(r.get("email")) == e for r in _load())


def list_admins() -> list[dict]:
    """Alla admins: permanenta (frö) + tillagda. permanent=True kan inte tas bort."""
    seed = _seed_emails()
    out: dict[str, dict] = {}
    for e in sorted(seed):
        out[e] = {"email": e, "permanent": True, "added_at": None, "added_by": "konfiguration"}
    for r in _load():
        e = _norm(r.get("email"))
        if not e or e in out:
            continue
        out[e] = {
            "email": e,
            "permanent": False,
            "added_at": r.get("added_at"),
            "added_by": r.get("added_by"),
        }
    return sorted(out.values(), key=lambda r: (not r["permanent"], r["email"]))


def add_admin(email: str, added_by: str | None = None) -> dict:
    """Lägg till en admin i den redigerbara listan."""
    e = _norm(email)
    if not e or "@" not in e:
        return {"ok": False, "reason": "Ogiltig e-postadress."}
    if e in _seed_emails():
        return {"ok": False, "reason": "Adressen är redan en permanent admin."}
    items = _load()
    if any(_norm(r.get("email")) == e for r in items):
        return {"ok": False, "reason": "Adressen är redan admin."}
    items.append({"email": e, "added_at": _now(), "added_by": _norm(added_by) or "okänd"})
    _save(items)
    return {"ok": True, "email": e}


def remove_admin(email: str) -> dict:
    """Ta bort en admin från den redigerbara listan. Permanenta admins kan inte tas bort."""
    e = _norm(email)
    if e in _seed_emails():
        return {"ok": False, "reason": "Permanenta admins (från konfiguration) kan inte tas bort här."}
    items = _load()
    new_items = [r for r in items if _norm(r.get("email")) != e]
    if len(new_items) == len(items):
        return {"ok": False, "reason": "Adressen var inte admin."}
    _save(new_items)
    return {"ok": True, "email": e}


# --- Admin-hanteringssida (GET /admin/users) ---------------------------------
ADMINS_HTML = adresser.fyll(r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hantera admins — FormA(I)</title>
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
</style>
</head>
<body>
<header>
  <h1>Hantera admins</h1>
  <a href="/admin">← Tillbaka till granskning</a>
</header>
<main>
  <div id="msg" class="msg"></div>
  <div class="add">
    <input id="email" type="email" placeholder="ny.admin@[[MEJLDOMAN]]" onkeydown="if(event.key==='Enter')addAdmin()">
    <button onclick="addAdmin()">Lägg till admin</button>
  </div>
  <table>
    <thead><tr><th>E-post</th><th>Typ</th><th>Tillagd</th><th></th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
  <p class="muted">Permanenta admins kommer från serverns konfiguration (ADMIN_EMAILS) och kan
  inte tas bort här — det förhindrar att man låser ut sig själv.</p>
</main>
<script>
  function esc(s){ return (s==null?'':String(s)).replace(/[&<>"]/g, function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];}); }
  function showMsg(text, kind){ var m=document.getElementById('msg'); m.textContent=text; m.className='msg '+kind; }
  async function load(){
    try{
      var r=await fetch('/admins'); 
      if(r.status===403){ document.body.innerHTML='<main style="padding:40px 28px"><h1>Åtkomst nekad</h1><p>Du är inte administratör.</p></main>'; return; }
      var d=await r.json();
      render(d.admins||[]);
    }catch(e){ showMsg('Kunde inte hämta listan: '+e, 'err'); }
  }
  function render(items){
    document.getElementById('rows').innerHTML = items.map(function(a){
      var tag = a.permanent ? '<span class="tag perm">permanent</span>' : '<span class="tag">tillagd</span>';
      var when = a.added_at ? esc(a.added_at) : '—';
      var rm = a.permanent ? '' : '<button class="remove" onclick="removeAdmin(\'' + esc(a.email) + '\')">Ta bort</button>';
      return '<tr><td>'+esc(a.email)+'</td><td>'+tag+'</td><td class="muted">'+when+'</td><td>'+rm+'</td></tr>';
    }).join('');
  }
  async function addAdmin(){
    var email=document.getElementById('email').value.trim();
    if(!email){ showMsg('Skriv en e-postadress.', 'err'); return; }
    try{
      var r=await fetch('/admins',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email})});
      var d=await r.json();
      if(!r.ok || d.ok===false){ showMsg(d.reason || ('Fel '+r.status), 'err'); return; }
      document.getElementById('email').value='';
      showMsg('La till '+d.email+'.', 'ok');
      load();
    }catch(e){ showMsg('Något gick fel: '+e, 'err'); }
  }
  async function removeAdmin(email){
    if(!confirm('Ta bort '+email+' som admin?')) return;
    try{
      var r=await fetch('/admins/'+encodeURIComponent(email),{method:'DELETE'});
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
