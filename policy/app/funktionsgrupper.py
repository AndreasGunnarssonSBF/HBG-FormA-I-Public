"""Funktionsgrupper — vem som ser och får använda FormA(I):s verktyg utöver grunden.

**Beslut 2026-11-02:** FormA(I) är i första hand en säker och managerad plattform
för vibekodning. Alla ska inte se hela utbudet. Grunden för alla inloggade är Bygg, Mina
appar, Chatt, Hjälp och Bakom kulisserna; övriga verktyg ligger i grupper som en admin lägger
användare i efter hand.

Skillnaden mot funktionsflaggorna (funktioner.py): en flagga är av eller på för ALLA, en grupp
avgör vilka det gäller. En funktion måste vara påslagen OCH personen ha tillgång. Flaggan
prövas först, så att en avstängd funktion ser avstängd ut (404) och inte "avstängd för dig".

Tre regler:

1. **Stängt tills någon öppnat.** En saknad fil, en trasig fil eller en tom grupp släpper bara
   in admins — samma regel som Lyssna-gruppen. Grunden påverkas aldrig, så ingen kan låsas ute
   från att bygga för att den här filen gått sönder.
2. **Admins är superset.** De ska aldrig behöva lägga till sig själva.
3. **Att dölja är inte åtkomstkontroll.** Menyfiltreringen är kosmetik; grinden sitter i
   endpointen (`krav_tillgang`), annars räcker det att gissa adressen.

Lyssna behåller sin egen lista (lyssnagrupp.py) och sin egen motivering: boten sitter med bland
människor som inte själva klickade i FormA(I). Därför går just den gruppen inte att öppna för
alla här. De andra kan öppnas (`oppen`) — det är också vägen tillbaka utan driftsättning.

Listorna synkas inte med organisationen. Slutar någon ligger de kvar tills en admin tar bort
dem; samma pris som Lyssna-gruppen betalar för att inte kräva grupp-claim från Entra.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from fastapi import HTTPException

from . import adresser
from . import admins, funktioner, lyssnagrupp
from .config import settings

# Ordningen är den som visas på admin-sidan. En funktion får bara ligga i en grupp.
GRUPPER: list[dict] = [
    {"id": "kallor", "namn": "Fråga organisationens källor", "funktioner": ["intranat", "sharepoint"],
     "beskrivning": "Fråga intranätet och Fråga SharePoint. Svaren tas fram av den lokala modellen."},
    {"id": "omvarld", "namn": "Omvärldsbevakning", "funktioner": ["bevakning"],
     "beskrivning": "Egna bevakningar, analys, ledningsrapport och nyhetsbrev. Den öppna delen: "
                    "inga personuppgifter. Morgonmejl från redan sparade bevakningar fortsätter "
                    "även om ägaren tas bort här."},
    {"id": "bild", "namn": "Bildskapare", "funktioner": ["bild"],
     "beskrivning": "Bilder från en molnmodell, kostar per bild. Både egna sidan och läget "
                    "„Skapa bild” i promptrutan."},
    {"id": "transkribering", "namn": "Transkribering", "funktioner": ["transkribering", "transkript"],
     "beskrivning": "Ladda upp en inspelning eller spela in i webbläsaren. Ljudet stannar på "
                    "organisationens server."},
    {"id": "serverfunktioner", "namn": "Serverfunktioner", "funktioner": ["serverfunktioner"],
     "beskrivning": "Får bygga appar med egen serverkod (./fn). Gäller appar som personen äger; "
                    "alla med åtkomst till appen kan sedan använda funktionerna. Bara klass öppen "
                    "och intern. Funktionsflaggan måste också vara på."},
    {"id": "lyssna", "namn": "Mötesboten Lyssna", "funktioner": ["moten"], "alltid_stangd": True,
     "beskrivning": "Boten sitter med i Teams-mötet och står med beställarens namn i "
                    "deltagarlistan. Kan inte öppnas för alla."},
]

_GRUPP_FOR_FUNKTION = {fid: g["id"] for g in GRUPPER for fid in g["funktioner"]}
_GRUPP = {g["id"]: g for g in GRUPPER}
LYSSNA = "lyssna"


def _path() -> str:
    p = settings.funktionsgrupper_path or os.path.join(settings.projects_dir, "_funktionsgrupper.json")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


def _norm(email: str | None) -> str:
    return (email or "").strip().lower()


def _load() -> dict:
    p = _path()
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 — trasig fil = stängda grupper, aldrig en fälld sida
        return {}


def _save(data: dict) -> None:
    p = _path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, p)


def _post(data: dict, gid: str) -> dict:
    post = data.get(gid)
    return post if isinstance(post, dict) else {}


def _medlemmar(post: dict) -> list[dict]:
    rader = post.get("medlemmar")
    return [r for r in rader if isinstance(r, dict)] if isinstance(rader, list) else []


def har_tillgang(fid: str, epost: str | None) -> bool:
    """Får den här personen använda funktionen? Funktioner utanför grupperna är grunden och
    svarar alltid ja. Bara flaggan `oppen: true` öppnar för alla — ett skräpvärde gör det inte."""
    gid = _GRUPP_FOR_FUNKTION.get(fid)
    if gid is None:
        return True
    if gid == LYSSNA:
        return lyssnagrupp.far_anvanda_moteverktyg(epost)
    post = _post(_load(), gid)
    if post.get("oppen") is True:
        return True
    e = _norm(epost)
    if not e:
        return False
    if any(_norm(r.get("email")) == e for r in _medlemmar(post)):
        return True
    return admins.is_admin(e)


def krav_tillgang(fid: str, epost: str | None) -> None:
    """Grinden för JSON-endpoints: flaggan först (404), sedan gruppen (403)."""
    funktioner.krav_pa(fid)
    if not har_tillgang(fid, epost):
        raise HTTPException(
            status_code=403,
            detail=f"{funktioner._NAMN.get(fid, 'Funktionen')} är inte öppnad för dig. "
                   "Be en administratör lägga till dig i gruppen.",
        )


def ej_behorig_html(fid: str) -> str:
    """Vänlig sida för den som går direkt på ett verktyg utan att vara med i gruppen."""
    namn = funktioner._NAMN.get(fid, "Funktionen")
    return (
        "<!DOCTYPE html><html lang=\"sv\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{namn} — inte öppnad för dig</title></head><body style=\"font-family:Segoe UI,"
        "Roboto,Arial,sans-serif;max-width:600px;margin:80px auto;padding:0 24px;color:var(--ink);"
        "line-height:1.6\">"
        f"<h1>{namn} är inte öppnad för dig</h1>"
        "<p>FormA(I) är i första hand till för att bygga egna verktyg på ett säkert sätt. Bygga, "
        "chatta och läsa Bakom kulisserna kan alla; övriga verktyg öppnas per grupp.</p>"
        "<p>Behöver du den här funktionen i ditt arbete? <b>Be en administratör lägga till dig "
        "i gruppen.</b></p>"
        "<p><a href=\"/\" style=\"color:var(--ink-2)\">← Tillbaka till FormA(I)</a></p>"
        "</body></html>"
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def alla_grupper() -> list[dict]:
    """Katalogen + läge och medlemmar (för admin-sidan). Innehåller namngivna personer —
    får bara lämnas ut till admins."""
    data = _load()
    ut = []
    for g in GRUPPER:
        rad = {"id": g["id"], "namn": g["namn"], "beskrivning": g["beskrivning"],
               "funktioner": [funktioner._NAMN.get(fid, fid) for fid in g["funktioner"]],
               "alltid_stangd": bool(g.get("alltid_stangd"))}
        if g["id"] == LYSSNA:
            rad["oppen"] = False
            rad["medlemmar"] = lyssnagrupp.lista()
        else:
            post = _post(data, g["id"])
            rad["oppen"] = post.get("oppen") is True
            rad["medlemmar"] = sorted(
                ({"email": _norm(r.get("email")), "permanent": False,
                  "added_at": r.get("added_at"), "added_by": r.get("added_by")}
                 for r in _medlemmar(post) if _norm(r.get("email"))),
                key=lambda r: r["email"])
        ut.append(rad)
    return ut


def lagg_till(gid: str, email: str, added_by: str | None = None) -> dict:
    if gid not in _GRUPP:
        return {"ok": False, "reason": "Okänd grupp."}
    if gid == LYSSNA:
        return lyssnagrupp.lagg_till(email, added_by=added_by)
    e = _norm(email)
    if not e or "@" not in e:
        return {"ok": False, "reason": "Ogiltig e-postadress."}
    data = _load()
    post = dict(_post(data, gid))
    rader = _medlemmar(post)
    if any(_norm(r.get("email")) == e for r in rader):
        return {"ok": False, "reason": "Adressen finns redan i gruppen."}
    post["medlemmar"] = rader + [{"email": e, "added_at": _now(), "added_by": _norm(added_by) or "okänd"}]
    data[gid] = post
    _save(data)
    return {"ok": True, "email": e}


def ta_bort(gid: str, email: str) -> dict:
    if gid not in _GRUPP:
        return {"ok": False, "reason": "Okänd grupp."}
    if gid == LYSSNA:
        return lyssnagrupp.ta_bort(email)
    e = _norm(email)
    data = _load()
    post = dict(_post(data, gid))
    rader = _medlemmar(post)
    nya = [r for r in rader if _norm(r.get("email")) != e]
    if len(nya) == len(rader):
        return {"ok": False, "reason": "Adressen fanns inte i gruppen."}
    post["medlemmar"] = nya
    data[gid] = post
    _save(data)
    return {"ok": True, "email": e}


def satt_oppen(gid: str, oppen: bool) -> dict:
    """Öppna en grupp för alla inloggade, eller stäng den igen. Medlemslistan rörs inte."""
    grupp = _GRUPP.get(gid)
    if grupp is None:
        return {"ok": False, "reason": "Okänd grupp."}
    if grupp.get("alltid_stangd"):
        return {"ok": False, "reason": f"{grupp['namn']} kan inte öppnas för alla."}
    data = _load()
    post = dict(_post(data, gid))
    post["oppen"] = bool(oppen)
    data[gid] = post
    _save(data)
    return {"ok": True, "id": gid, "oppen": bool(oppen)}


# --- Admin-sida (GET /admin/grupper) -----------------------------------------
# Samma form och ton som LYSSNAGRUPP_HTML: självständig sida, ingen byggkedja.
GRUPPER_HTML = adresser.fyll(r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Funktionsgrupper &mdash; FormA(I)</title>
<style>
  :root { --navy:var(--ink); --teal:var(--accent); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris); }
  * { box-sizing: border-box; }
  body { margin:0; font-family: 'Segoe UI', Roboto, Arial, sans-serif; color:var(--navy); background:#fff; }
  header { padding:20px 28px; border-bottom:1px solid var(--line); display:flex; align-items:center; gap:16px; flex-wrap:wrap; }
  h1 { font-size:20px; margin:0; }
  h2 { font-size:17px; margin:0 0 4px; }
  header a { color:var(--teal); font-size:14px; margin-left:auto; }
  main { padding:20px 28px; max-width:820px; }
  .info { background:var(--bg); border-left:4px solid var(--teal); padding:12px 16px; border-radius:0 8px 8px 0; margin-bottom:20px; font-size:14px; line-height:1.55; }
  .grupp { border:1px solid var(--line); border-radius:12px; padding:16px 18px; margin-bottom:16px; }
  .topp { display:flex; gap:12px; align-items:flex-start; justify-content:space-between; flex-wrap:wrap; }
  .muted { color:var(--muted); font-size:13px; }
  .add { display:flex; gap:10px; margin:12px 0; flex-wrap:wrap; }
  .add input { flex:1; min-width:220px; padding:9px 12px; border:1px solid var(--line); border-radius:8px; font:inherit; }
  button { font:inherit; border:none; border-radius:8px; padding:9px 14px; cursor:pointer; background:var(--teal); color:#fff; font-weight:600; }
  button.remove { background:var(--tegel); padding:6px 12px; font-weight:500; }
  button.oppna { background:transparent; color:var(--teal); border:1px solid var(--teal); padding:6px 12px; font-weight:500; }
  table { width:100%; border-collapse:collapse; }
  td { text-align:left; padding:8px 6px; border-top:1px solid var(--line); font-size:14px; }
  .tag { font-size:12px; font-weight:700; padding:3px 9px; border-radius:999px; background:var(--bg); color:var(--muted); white-space:nowrap; }
  .tag.oppen { background:var(--gran-bg); color:var(--gran); border:1px solid var(--gran-line); }
  .msg { margin:0 0 16px; padding:10px 14px; border-radius:8px; font-size:14px; display:none; }
  .msg.err { display:block; background:var(--tegel-bg); color:var(--tegel); border:1px solid var(--tegel-line); }
  .msg.ok { display:block; background:var(--gran-bg); color:var(--gran); border:1px solid var(--gran-line); }
</style>
</head>
<body>
<header>
  <h1>Funktionsgrupper</h1>
  <a href="/admin">&larr; Tillbaka till granskning</a>
</header>
<main>
  <div class="info">
    <b>Bygg, Mina appar, Chatt, Hj&auml;lp och Bakom kulisserna</b> ser alla inloggade. &Ouml;vriga
    verktyg ser bara de som st&aring;r i verktygets grupp, och adressen &auml;r st&auml;ngd f&ouml;r
    alla andra. Administrat&ouml;rer kommer alltid in. &Auml;ndringen g&auml;ller vid n&auml;sta
    sidladdning.<br><br>
    <b>Listorna synkas inte med organisationen.</b> Slutar n&aring;gon ligger de kvar tills
    n&aring;gon tar bort dem h&auml;r.
  </div>
  <div id="msg" class="msg"></div>
  <div id="grupper"></div>
</main>
<script>
  function esc(s){ return (s==null?'':String(s)).replace(/[&<>"']/g, function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];}); }
  function showMsg(text, kind){ var m=document.getElementById('msg'); m.textContent=text; m.className='msg '+kind; }
  async function load(){
    try{
      var r=await fetch('/admin/grupper/data');
      if(r.status===403){ document.body.innerHTML='<main style="padding:40px 28px"><h1>&Aring;tkomst nekad</h1><p>Du &auml;r inte administrat&ouml;r.</p></main>'; return; }
      var d=await r.json();
      render(d.grupper||[]);
    }catch(e){ showMsg('Kunde inte hämta grupperna: '+e, 'err'); }
  }
  function render(grupper){
    document.getElementById('grupper').innerHTML = grupper.map(function(g){
      var rader = g.medlemmar.length ? g.medlemmar.map(function(m){
        var rm = m.permanent ? '<span class="tag">permanent</span>'
          : '<button class="remove" data-grupp="'+esc(g.id)+'" data-epost="'+esc(m.email)+'" onclick="taBort(this)">Ta bort</button>';
        return '<tr><td>'+esc(m.email)+'</td><td class="muted">'+esc(m.added_at||'')+'</td><td style="text-align:right">'+rm+'</td></tr>';
      }).join('') : '<tr><td class="muted">Ingen tillagd — bara administratörer kommer in.</td></tr>';
      var lage = g.oppen ? '<span class="tag oppen">Öppen för alla</span>' : '<span class="tag">Bara gruppen</span>';
      var vaxel = g.alltid_stangd ? ''
        : '<button class="oppna" data-grupp="'+esc(g.id)+'" data-oppen="'+(g.oppen?'0':'1')+'" onclick="vaxla(this)">'+(g.oppen?'Stäng för alla':'Öppna för alla')+'</button>';
      return '<section class="grupp"><div class="topp"><div><h2>'+esc(g.namn)+'</h2>'+
        '<div class="muted">'+esc(g.funktioner.join(' · '))+'</div>'+
        '<div class="muted" style="margin-top:4px">'+esc(g.beskrivning)+'</div></div>'+
        '<div style="display:flex;gap:8px;align-items:center">'+lage+vaxel+'</div></div>'+
        '<div class="add"><input type="email" id="ny-'+esc(g.id)+'" aria-label="E-postadress att lägga till i '+esc(g.namn)+'" placeholder="fornamn.efternamn@[[MEJLDOMAN]]">'+
        '<button data-grupp="'+esc(g.id)+'" onclick="laggTill(this)">Lägg till</button></div>'+
        '<table><tbody>'+rader+'</tbody></table></section>';
    }).join('');
  }
  async function skicka(url, metod, kropp){
    var r=await fetch(url,{method:metod,headers:{'Content-Type':'application/json'},body:kropp?JSON.stringify(kropp):undefined});
    var d=await r.json();
    if(!r.ok || d.ok===false){ throw new Error(d.reason || d.detail || ('Fel '+r.status)); }
    return d;
  }
  async function laggTill(knapp){
    var gid=knapp.dataset.grupp, falt=document.getElementById('ny-'+gid), email=falt.value.trim();
    if(!email){ showMsg('Skriv en e-postadress.', 'err'); return; }
    try{ var d=await skicka('/admin/grupper/'+encodeURIComponent(gid)+'/medlemmar','POST',{email:email});
      showMsg('La till '+d.email+'.', 'ok'); load();
    }catch(e){ showMsg(e.message, 'err'); }
  }
  async function taBort(knapp){
    var gid=knapp.dataset.grupp, email=knapp.dataset.epost;
    if(!confirm('Ta bort '+email+' ur gruppen?')) return;
    try{ await skicka('/admin/grupper/'+encodeURIComponent(gid)+'/medlemmar/'+encodeURIComponent(email),'DELETE');
      showMsg('Tog bort '+email+'.', 'ok'); load();
    }catch(e){ showMsg(e.message, 'err'); }
  }
  async function vaxla(knapp){
    var oppen=knapp.dataset.oppen==='1';
    try{ await skicka('/admin/grupper/'+encodeURIComponent(knapp.dataset.grupp)+'/oppen','POST',{oppen:oppen});
      showMsg(oppen?'Gruppen är öppen för alla inloggade.':'Gruppen är stängd för andra än medlemmarna.', 'ok'); load();
    }catch(e){ showMsg(e.message, 'err'); }
  }
  load();
</script>
</body>
</html>""")
