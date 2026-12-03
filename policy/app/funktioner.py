"""Av/på-växlar för FormA(I):s funktioner (bannerns poster).

Beställaren ska kunna stänga ner en enskild funktion — t.ex. Bildskaparen — utan
att någon rör koden eller startar om tjänsten. Lagringen följer samma mönster som
`admins.py` och `consent.py`: en JSON-fil i projekt-volymen som läses vid varje
anrop. Ingen cache: en växel som slås om ska gälla på nästa sidladdning, och
filen är så liten att en läsning inte kostar något.

Två regler bär hela modulen:

1. **Default = på.** En tom fil, en saknad fil, en okänd nyckel eller en trasig
   fil beter sig precis som i dag. En ny installation ska aldrig starta med
   halva huset släckt för att någon glömde skriva en konfigurationsfil.
2. **Att dölja en länk är inte åtkomstkontroll.** Menyfiltreringen är kosmetik.
   Grinden sitter i endpointen: en avstängd funktion svarar 404 på sin egen
   adress, annars kan vem som helst gå direkt på `/bild` och använda den ändå.

Två funktioner går medvetet INTE att stänga (`alltid_pa`), av samma skäl som
permanenta admins inte går att ta bort — man ska inte kunna låsa ut sig själv:

* **Bygg** är husets syfte och SPA:ns fallback-vy; att dölja länken hade bara
  ljugit, eftersom startsidan ändå renderas. Vill man stoppa själva byggandet är
  det en större spak (app-sandbox), inte den här.
* **Hjälp** (`/welcome`) ska alltid gå att nå: det är där en ny medarbetare hittar
  vad FormA(I) är. (Den hårda samtyckesgrinden som skickade hit togs bort 2026-11-23.)
"""
from __future__ import annotations

import json
import os

from fastapi import HTTPException

from .config import settings

# Katalogen över vad som går att slå av och på. `sidvag` är funktionens EGEN adress
# (tom för vyer som bara finns i SPA:n) och används av grinden; `id` är nyckeln i
# JSON-filen och i båda menyerna. Ordningen är den som visas i admin-gränssnittet
# och speglar bannern, så att listan går att jämföra med skärmen post för post.
FUNKTIONER: list[dict] = [
    {"id": "bygg", "namn": "Bygg", "sidvag": "", "alltid_pa": True,
     "beskrivning": "Startsidans byggyta. Kan inte stängas — den är SPA:ns fallback-vy."},
    {"id": "kom-igang", "namn": "Kom igång", "sidvag": "",
     "beskrivning": "Guiden för nya användare (vy i SPA:n)."},
    {"id": "chatt", "namn": "Chatt", "sidvag": "/chatt",
     "beskrivning": "Chattläget i promptrutan och den fristående chattsidan."},
    {"id": "mina-appar", "namn": "Mina appar", "sidvag": "",
     "beskrivning": "Listan över egna appar (vy i SPA:n)."},
    {"id": "intranat", "namn": "Fråga intranätet", "sidvag": "/intranet",
     "kraver": "INTRANET_BASE_URL",
     "beskrivning": "RAG-agenten mot intranätet."},
    {"id": "sharepoint", "namn": "Fråga SharePoint", "sidvag": "/sharepoint",
     "beskrivning": "RAG-agenten mot SharePoint-dokument."},
    {"id": "bevakning", "namn": "Omvärldsbevakning", "sidvag": "/bevakning",
     "beskrivning": "Egna omvärldsbevakningar med morgonmejl, och snabbrapporter. Öppen del "
                    "(skapa.formai.example). Avstängd stoppar sidan och API:t — morgonkörningen "
                    "av redan sparade bevakningar fortsätter (den styrs av cron)."},
    {"id": "bild", "namn": "Bildskapare", "sidvag": "/bild",
     "beskrivning": "Bildgenerering — egen sida och läget „Skapa bild” i promptrutan."},
    {"id": "transkribering", "namn": "Transkribering", "sidvag": "/transkribering",
     "beskrivning": "Ladda upp ljud/video och få text (lokal KB-Whisper)."},
    {"id": "transkript", "namn": "Transkript (spela in möte)", "sidvag": "/transkript",
     "beskrivning": "Spela in mötet i webbläsaren och transkribera löpande."},
    {"id": "moten", "namn": "Lyssna (mötesbot)", "sidvag": "/moten",
     "beskrivning": "Skickar in organisationens egen bot som gäst i ett Teams-möte och "
                    "transkriberar löpande. Stäng av den här om botens närvaro i "
                    "möten ska pausas — grinden sitter i endpointen, inte i menyn."},
    {"id": "behovsprocess", "namn": "Behov och förankring", "sidvag": "/behov",
     "default_pa": False,
     "beskrivning": "Processen före bygget: behovsformulär, förankring hos ansvarig chef, "
                    "ägarfrågan, test och återrapportering (förslag från piloten 2026-10). AV som "
                    "standard — byggd men inte påslagen. Medan den är av ser bara admins "
                    "sidan, och inga mejl skickas."},
    {"id": "serverfunktioner", "namn": "Serverfunktioner i appar", "sidvag": "",
     "default_pa": False,
     "beskrivning": "Egen serverkod per app (server/<namn>.js, anropas på ./fn/<namn>), för appar "
                    "i klass öppen och intern. Körs i en isolerad container på servern, med "
                    "användarens behörighet och utan internet. AV som standard. Påslagen gäller "
                    "den för appar vars ÄGARE är med i gruppen Serverfunktioner: byggprompten får "
                    "receptet och appens funktioner går att köra. Grinden sitter i app-sandbox."},
    {"id": "hjalp", "namn": "Hjälp", "sidvag": "/welcome", "alltid_pa": True,
     "beskrivning": "Välkomst/samtycke. Kan inte stängas — samtyckesgrinden skickar hit."},
    {"id": "bakom-kulisserna", "namn": "Bakom kulisserna", "sidvag": "/bakom-kulisserna",
     "beskrivning": "Publik sida om hur plattformen byggs och driftas."},
]

_ALLTID_PA = {f["id"] for f in FUNKTIONER if f.get("alltid_pa")}
# Funktioner som är AV tills en admin slår på dem (2026-10-08). Regel 1 ovan — default =
# på — gäller allt som redan fanns; en NY funktion som ska byggas färdigt men inte släppas
# måste kunna landa avstängd, annars är den på i samma stund som den driftsätts.
_DEFAULT_AV = {f["id"] for f in FUNKTIONER if f.get("default_pa") is False}
_KANDA = {f["id"] for f in FUNKTIONER}
_NAMN = {f["id"]: f["namn"] for f in FUNKTIONER}
# Funktioner som behöver en adress i .env för att fungera (paketeringen 2026-12-03). Saknas den
# är funktionen av, vad flaggfilen än säger – annars hade menyn visat ett verktyg som bara
# svarar med fel hos en kommun som inte har kopplat det.
_KRAVER = {f["id"]: f["kraver"] for f in FUNKTIONER if f.get("kraver")}


def saknar_konfig(fid: str) -> str | None:
    """Namnet på variabeln som saknas, eller None."""
    var = _KRAVER.get(fid)
    return var if var and not os.getenv(var, "").strip() else None


def _path() -> str:
    p = settings.funktioner_path or os.path.join(settings.projects_dir, "_funktioner.json")
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    return p


def _load() -> dict:
    """Rå-innehållet i flaggfilen. Saknad eller trasig fil = tomt läge = allt på.

    Okända nycklar behålls som de är: filen kan skrivas av en nyare version än den
    som kör, och att tyst kasta bort någon annans data vore värre än att ignorera den.
    """
    p = _path()
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 — en trasig fil får aldrig fälla sidorna
        return {}


def _save(data: dict) -> None:
    p = _path()
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, p)


def ar_pa(fid: str) -> bool:
    """Är funktionen påslagen? Okänt id och saknat värde svarar True (default på).

    Att ett id utanför katalogen alltid svarar True är ett medvetet val: `satt()`
    vägrar skriva okända id:n, så ett False för ett id vi inte känner igen hade
    blivit ett låst läge som ingen kan slå på igen via gränssnittet."""
    if fid in _ALLTID_PA or fid not in _KANDA:
        return True
    return _lage_for(fid, _load())


def _lage_for(fid: str, data: dict) -> bool:
    """Läget för ett känt id givet flaggfilen. Bara ett uttryckligt True/False är ett
    beslut; ett skräpvärde (sträng, null, tal) faller tillbaka på funktionens default —
    på för allt utom `_DEFAULT_AV`."""
    if fid in _ALLTID_PA:
        return True
    if saknar_konfig(fid):
        return False
    varde = data.get(fid)
    if varde is True or varde is False:
        return varde
    return fid not in _DEFAULT_AV


def lage() -> dict[str, bool]:
    """Alla kända funktioner med sitt nuvarande läge (för menyfiltrering)."""
    data = _load()
    return {fid: _lage_for(fid, data) for fid in _KANDA}


def alla() -> list[dict]:
    """Katalogen + läget, i visningsordning (för admin-sidan och /funktioner)."""
    data = _load()
    ut = []
    for f in FUNKTIONER:
        alltid = bool(f.get("alltid_pa"))
        ut.append({
            "id": f["id"],
            "namn": f["namn"],
            "sidvag": f["sidvag"],
            "beskrivning": f["beskrivning"],
            "alltid_pa": alltid,
            "pa": _lage_for(f["id"], data),
            "saknar_konfig": saknar_konfig(f["id"]),
        })
    return ut


def satt(fid: str, pa: bool) -> dict:
    """Slå av eller på en funktion. Okänt id avvisas — annars hade en felstavning
    tyst skrivit en flagga som ingenting läser, och admin trott att den bet."""
    fid = (fid or "").strip()
    if fid not in _KANDA:
        return {"ok": False, "reason": "Okänd funktion."}
    if fid in _ALLTID_PA:
        return {"ok": False, "reason": f"{_NAMN[fid]} kan inte stängas av."}
    if pa and saknar_konfig(fid):
        return {"ok": False, "reason": f"{_NAMN[fid]} kräver {saknar_konfig(fid)} i .env."}
    data = _load()
    data[fid] = bool(pa)
    _save(data)
    return {"ok": True, "id": fid, "pa": bool(pa)}


# --- Grinden -----------------------------------------------------------------
# Menyfiltreringen döljer bara länken. Det här är den del som faktiskt stänger
# funktionen, och den måste sitta på BÅDE sidan och de endpoints sidan anropar:
# en avstängd bildskapare vars POST /images fortfarande svarar är inte avstängd.

def krav_pa(fid: str) -> None:
    """Kasta 404 om funktionen är avstängd (för JSON-endpoints).

    404 och inte 403: för den som inte ska se funktionen finns den inte, och
    detaljen tillför inget. Texten är ändå begriplig i felsvaret."""
    if not ar_pa(fid):
        raise HTTPException(status_code=404, detail=f"{_NAMN.get(fid, 'Funktionen')} är avstängd.")


def avstangd_html(fid: str) -> str:
    """Vänlig sida för den som går direkt på en avstängd funktions adress."""
    namn = _NAMN.get(fid, "Funktionen")
    return (
        "<!DOCTYPE html><html lang=\"sv\"><head><meta charset=\"utf-8\">"
        f"<title>{namn} är avstängd</title></head><body style=\"font-family:Segoe UI,Arial,"
        "sans-serif;max-width:560px;margin:80px auto;padding:0 24px;color:var(--ink)\">"
        f"<h1>{namn} är avstängd</h1><p>Funktionen är tillfälligt avstängd av en "
        "administratör. Kontakta FormA(I)-supporten om du behöver den.</p>"
        "<p><a href=\"/\" style=\"color:var(--ink-2)\">← Tillbaka till FormA(I)</a></p>"
        "</body></html>"
    )


# --- Admin-sida (GET /admin/funktioner) --------------------------------------
# Samma form och ton som ADMINS_HTML i admins.py: självständig sida, ingen byggkedja,
# hämtar sitt läge från /funktioner och skriver via POST /admin/funktioner.
FUNKTIONER_HTML = r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Slå av och på funktioner — FormA(I)</title>
<style>
  :root { --navy:var(--ink); --teal:var(--accent); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris); }
  * { box-sizing: border-box; }
  body { margin:0; font-family: 'Segoe UI', Roboto, Arial, sans-serif; color:var(--navy); background:#fff; }
  header { padding:20px 28px; border-bottom:1px solid var(--line); display:flex; align-items:center; gap:16px; flex-wrap:wrap; }
  h1 { font-size:20px; margin:0; }
  header a { color:var(--teal); font-size:14px; margin-left:auto; }
  main { padding:20px 28px; max-width:820px; }
  table { width:100%; border-collapse:collapse; }
  th, td { text-align:left; padding:11px 8px; border-bottom:1px solid var(--line); font-size:14px; vertical-align:top; }
  th { color:var(--muted); font-weight:600; }
  td .namn { font-weight:600; }
  td .beskrivning { color:var(--muted); font-size:13px; margin-top:2px; }
  code { background:var(--bg); border-radius:5px; padding:1px 5px; font-size:12px; color:var(--muted); }
  .tag { font-size:12px; font-weight:700; padding:3px 9px; border-radius:999px; background:var(--bg); color:var(--muted); }
  button.vaxel { font:inherit; border:none; border-radius:999px; padding:7px 16px; cursor:pointer;
    background:var(--teal); color:#fff; font-weight:600; min-width:86px; }
  button.vaxel.av { background:var(--tegel); }
  button.vaxel:disabled { background:var(--bris-solid); cursor:not-allowed; }
  .msg { margin:0 0 16px; padding:10px 14px; border-radius:8px; font-size:14px; display:none; }
  .msg.err { display:block; background:var(--tegel-bg); color:var(--tegel); border:1px solid var(--tegel-line); }
  .msg.ok { display:block; background:var(--gran-bg); color:var(--gran); border:1px solid var(--gran-line); }
  .muted { color:var(--muted); font-size:13px; }
</style>
</head>
<body>
<header>
  <h1>Slå av och på funktioner</h1>
  <a href="/admin">← Tillbaka till granskning</a>
</header>
<main>
  <div id="msg" class="msg"></div>
  <p class="muted">En avstängd funktion försvinner ur menyerna <b>och</b> svarar
  „avstängd” på sin egen adress — det räcker alltså inte att gissa länken. Ändringen
  gäller direkt vid nästa sidladdning.</p>
  <table>
    <thead><tr><th>Funktion</th><th>Adress</th><th>Läge</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
  <p class="muted">Bygg och Hjälp går inte att stänga: Bygg är startsidan, och Hjälp
  är dit samtyckesgrinden skickar den som ännu inte godkänt villkoren.</p>
</main>
<script>
  function esc(s){ return (s==null?'':String(s)).replace(/[&<>"]/g, function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];}); }
  function showMsg(text, kind){ var m=document.getElementById('msg'); m.textContent=text; m.className='msg '+kind; }
  async function load(){
    try{
      var r=await fetch('/funktioner');
      if(r.status===403){ document.body.innerHTML='<main style="padding:40px 28px"><h1>Åtkomst nekad</h1><p>Du är inte administratör.</p></main>'; return; }
      var d=await r.json();
      render(d.funktioner||[]);
    }catch(e){ showMsg('Kunde inte hämta funktionerna: '+e, 'err'); }
  }
  function render(items){
    document.getElementById('rows').innerHTML = items.map(function(f){
      var adress = f.sidvag ? '<code>'+esc(f.sidvag)+'</code>' : '<span class="muted">i startsidan</span>';
      var knapp = f.alltid_pa
        ? '<span class="tag">alltid på</span>'
        : '<button class="vaxel'+(f.pa?'':' av')+'" onclick="vaxla(\'' + esc(f.id) + '\','+(f.pa?'false':'true')+')">'+(f.pa?'På':'Av')+'</button>';
      return '<tr><td><div class="namn">'+esc(f.namn)+'</div><div class="beskrivning">'+esc(f.beskrivning)+'</div></td>'+
             '<td>'+adress+'</td><td>'+knapp+'</td></tr>';
    }).join('');
  }
  async function vaxla(id, pa){
    try{
      var r=await fetch('/admin/funktioner',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({id:id, pa:pa})});
      var d=await r.json();
      if(!r.ok || d.ok===false){ showMsg(d.reason || d.detail || ('Fel '+r.status), 'err'); return; }
      showMsg(pa ? 'Slog på funktionen.' : 'Stängde av funktionen.', 'ok');
      load();
    }catch(e){ showMsg('Något gick fel: '+e, 'err'); }
  }
  load();
</script>
</body>
</html>"""
