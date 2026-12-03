"""AI-register (Digital Ethics — IKEA-lärdom: ett samlat AI-register).

Formaliserar det som redan loggas i plattformen till ETT samlat, sökbart register
över alla appar som byggs i FormA(I). Registret GENERERAS ur befintliga källor —
det finns inget separat manuellt register att hålla i synk:

  • project.md per projekt (titel, syfte, dataklass/risknivå, datakategorier)
  • granskningsflaggor (reviews.py) — antal och öppna per projekt
  • röda linjer-träffar (redlines.py) — antal blockeringar per projekt
  • en liten overlay-fil (_registry_meta.json) för det som inte ryms i project.md:
    namngiven ÄGARE och STATUS (aktiv/avvecklad). project.md får också innehålla
    'Ägare:'/'Status:'-rader; overlay vinner om båda finns.

Designval (samma anda som reviews.py/consent.py): fil-backat, fail-safe läsning,
atomiskt skrivande. Byt till Postgres i Fas 2 om volym kräver det.

Fältdefinition (jfr Handlingsplan, område AI-register): ägare, syfte, risknivå,
datakategorier, status.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone

from . import classification, project_md, reviews
from .config import settings

VALID_STATUS = ("aktiv", "pausad", "avvecklad")

# Kodgranskningens utfall (app-sandbox/app/codereview.py): GODKÄND | ANMÄRKNING | AVVISAD.
# Saknas filen har appen aldrig granskats → "EJ GRANSKAD".
# REGISTRET VISAR BARA KODKÄNDA APPAR (beslut 2026-08-31): en app med anmärkning,
# avvisad kod eller helt ogranskad kod är inte färdigbedömd och hör inte hemma i det
# register som redovisas utåt. Samma gäller appar med en granskning som VÄNTAR på
# admin-beslut (pending i reviews.py). De göms — inte raderas — och kan tas fram med
# ?include=alla (kryssrutan på sidan), så inget faller mellan stolarna.
KODKAND_VERDICT = "GODKÄND"


# --- overlay-lagring (ägare/status som inte ligger i project.md) -------------

def _meta_path() -> str:
    path = os.path.join(settings.projects_dir, "_registry_meta.json")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return path


def _load_meta() -> dict:
    path = _meta_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 — korrupt fil ska inte fälla tjänsten
        return {}


def _save_meta(data: dict) -> None:
    path = _meta_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def set_meta(project_id: str, owner: str | None = None, status: str | None = None) -> dict:
    """Sätt namngiven ägare och/eller status för ett projekt (overlay).
    Höjer ett ValueError vid ogiltig status."""
    if status is not None and status not in VALID_STATUS:
        raise ValueError(f"status måste vara en av {VALID_STATUS}")
    data = _load_meta()
    rec = data.get(project_id, {})
    if owner is not None:
        rec["owner"] = owner.strip()
    if status is not None:
        rec["status"] = status
    rec["updated_at"] = _now()
    data[project_id] = rec
    _save_meta(data)
    return rec


# --- inläsning av projekt ----------------------------------------------------

def _iter_project_ids() -> list[str]:
    """Alla projekt-id (kataloger) som har en project.md."""
    base = settings.projects_dir
    if not os.path.isdir(base):
        return []
    out = []
    for name in os.listdir(base):
        if name.startswith("_") or name.startswith("."):
            continue
        d = os.path.join(base, name)
        if os.path.isdir(d) and os.path.exists(os.path.join(d, "project.md")):
            out.append(name)
    return sorted(out)


def _title(content: str, fallback: str) -> str:
    m = re.search(r"(?m)^#\s+(.+)$", content)
    return m.group(1).strip() if m else fallback


def _line_value(body: str, label: str) -> str | None:
    """Plocka ut en 'Label: värde'-rad ur ett textblock."""
    m = re.search(rf"(?im)^[ \t>*_-]*{re.escape(label)}\s*[:：]\s*([^\n<]+)$", body or "")
    if not m:
        return None
    val = m.group(1).strip()
    return val or None


def _datakategorier(datahantering: str | None) -> str:
    """Kort sammanfattning av datakategorierna — Datahantering-texten utan
    Dataklass-/Ägare-/Status-rader och utan platshållare."""
    if not datahantering:
        return ""
    keep = []
    for line in datahantering.splitlines():
        s = line.strip()
        if not s or s.startswith("<"):
            continue
        if re.match(r"(?i)^[ \t>*_-]*(dataklass|ägare|agare|status)\s*[:：]", s):
            continue
        keep.append(s)
    return " ".join(keep)[:300]


def _dates_from_changelog(body: str | None) -> tuple[str | None, str | None]:
    if not body:
        return None, None
    dates = sorted(re.findall(r"\d{4}-\d{2}-\d{2}", body))
    return (dates[0] if dates else None, dates[-1] if dates else None)


def _redline_hits(project_id: str) -> int:
    """Antal röda linjer-träffar för projektet. Importeras lat så att registret
    fungerar även om redlines-modulen inte är aktiverad."""
    try:
        from . import redlines  # noqa: PLC0415
        return sum(1 for r in redlines.list_hits() if r.get("project_id") == project_id)
    except Exception:  # noqa: BLE001
        return 0


def _bias_status(content: str, project_id: str | None) -> str:
    """Bias-status för registret (lazy import)."""
    try:
        from . import bias  # noqa: PLC0415
        return bias.status_for(content, project_id)
    except Exception:  # noqa: BLE001
        return "okänt"


def _energy_wh(project_id: str) -> float:
    """Skattad energiåtgång (Wh) för projektet (lazy import)."""
    try:
        from . import sustainability  # noqa: PLC0415
        return sustainability.energy_for(project_id)
    except Exception:  # noqa: BLE001
        return 0.0


def _codereview_verdict(project_id: str) -> str:
    """Utfallet av den automatiska kodgranskningen för en app.

    app-sandbox skriver rapporten till <apps_dir>/_codereviews/<id>.json och den
    volymen är SAMMA som policyns projekt-katalog (projekt-volymen monteras på
    /apps i app-sandbox och /app/projekt här) — vi läser alltså filen direkt i
    stället för att gå över HTTP. Saknas/oläsbar fil → 'EJ GRANSKAD' (fail-safe:
    okänt räknas aldrig som godkänt)."""
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", project_id)
    path = os.path.join(settings.projects_dir, "_codereviews", safe + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("verdict") or "EJ GRANSKAD"
    except (OSError, json.JSONDecodeError):
        return "EJ GRANSKAD"


def build_entry(project_id: str, byggare: str | None = None) -> dict | None:
    content = project_md.read_project_md(project_id)
    if content is None:
        return None
    secs = {k.strip().lower(): v for k, v in project_md._sections(content).items()}
    syfte = (secs.get("syfte") or "").strip()
    if syfte.startswith("<"):
        syfte = ""
    datah = secs.get("datahantering")
    klass = classification.extract_classification(content)

    meta = _load_meta().get(project_id, {})
    # Två skilda saker som tidigare var ett enda fält:
    #   BYGGARE   — vem som skapade appen. Kommer ur app-sandbox `owner_email`, som
    #               sätts ur SSO-identiteten vid registrering. Ändras aldrig.
    #   UTPEKAD   — vem som tagit systemägarskapet. Sätts av admin eller av ägaren
    #               själv, eller står som "Ägare:"-rad i project.md.
    # Ägaren ÄRVS från byggaren när ingen pekats ut. Utan det räknade registret
    # "saknar ägare" trots att plattformen hela tiden vetat vem som byggt appen —
    # ansvaret såg ut att saknas fast det bara var oregistrerat.
    utpekad = meta.get("owner") or _line_value(syfte, "Ägare") or _line_value(datah, "Ägare")
    byggare = (byggare or "").strip() or None
    owner = utpekad or byggare
    status = meta.get("status") or _line_value(datah, "Status") or "aktiv"

    created, _ = _dates_from_changelog(secs.get("ändringslogg") or secs.get("andringslogg"))
    try:
        mtime = datetime.fromtimestamp(
            os.path.getmtime(project_md._project_path(project_id)), tz=timezone.utc
        ).isoformat(timespec="seconds")
    except OSError:
        mtime = None

    rel_reviews = [r for r in reviews.list_reviews() if r.get("project_id") == project_id]
    open_reviews = sum(1 for r in rel_reviews if r.get("status") == "pending")
    verdict = _codereview_verdict(project_id)

    return {
        "project_id": project_id,
        "titel": _title(content, project_id),
        "agare": owner,
        "byggare": byggare,
        # None = ägaren är ärvd från byggaren och ingen har tagit ansvaret aktivt.
        "agare_utpekad": utpekad,
        "agare_kalla": "utpekad" if utpekad else ("byggare" if byggare else None),
        "syfte": syfte[:400],
        "risknivå": klass.value if klass else "ej klassad",
        "datakategorier": _datakategorier(datah),
        "status": status,
        "skapad": created,
        "senast_andrad": mtime,
        "granskningar": len(rel_reviews),
        "oppna_granskningar": open_reviews,
        "roda_linjer_traffar": _redline_hits(project_id),
        "bias_status": _bias_status(content, project_id),
        "energy_wh": _energy_wh(project_id),
        "saknar_agare": owner is None,
        "kodgranskning": verdict,
        # Kodkänd OCH inget granskningsbeslut som väntar → får synas i registret.
        "kodkand": verdict == KODKAND_VERDICT and open_reviews == 0,
    }


def list_entries(
    klass: str | None = None, status: str | None = None, q: str | None = None,
    include: str = "kodkanda", byggare_map: dict[str, str] | None = None,
) -> list[dict]:
    """Registerposter. include='kodkanda' (default) visar bara appar som klarat
    kodgranskningen och inte har ett granskningsbeslut som väntar; include='alla'
    visar även dem (för admin som vill se vad som fattas).

    `byggare_map` (project_id -> e-post) kommer från app-sandbox-registret och
    skickas in av anroparen — registret självt ska inte göra nätanrop. Utelämnas
    den fungerar allt som förut, bara utan ärvd ägare."""
    bmap = byggare_map or {}
    entries = [e for pid in _iter_project_ids() if (e := build_entry(pid, bmap.get(pid)))]
    if include != "alla":
        entries = [e for e in entries if e["kodkand"]]
    if klass:
        entries = [e for e in entries if e["risknivå"] == klass]
    if status:
        entries = [e for e in entries if e["status"] == status]
    if q:
        ql = q.lower()
        entries = [
            e for e in entries
            if ql in (e["titel"] + " " + e["syfte"] + " " + (e["agare"] or "")
                      + " " + (e.get("byggare") or "")).lower()
        ]
    return sorted(entries, key=lambda e: (e["senast_andrad"] or ""), reverse=True)


def get_entry(project_id: str, byggare: str | None = None) -> dict | None:
    return build_entry(project_id, byggare)


def counts(include: str = "kodkanda", byggare_map: dict[str, str] | None = None) -> dict:
    entries = list_entries(include=include, byggare_map=byggare_map)
    by_klass: dict[str, int] = {}
    for e in entries:
        by_klass[e["risknivå"]] = by_klass.get(e["risknivå"], 0) + 1
    # Hur många som SILAS BORT i standardvyn — så att admin ser att de finns.
    alla = list_entries(include="alla", byggare_map=byggare_map)
    dolda = [e for e in alla if not e["kodkand"]]
    return {
        "total": len(entries),
        "dolda": len(dolda),
        "dolda_ej_kodkand": sum(1 for e in dolda if e["kodgranskning"] != KODKAND_VERDICT),
        "dolda_vantar_beslut": sum(
            1 for e in dolda
            if e["kodgranskning"] == KODKAND_VERDICT and e["oppna_granskningar"] > 0
        ),
        "saknar_agare": sum(1 for e in entries if e["saknar_agare"]),
        # Ägaren är ärvd från byggaren men ingen har tagit systemägarskapet aktivt.
        # Det är inte ett fel — men det är den lista som ska bli kortare över tid.
        "endast_byggare": sum(1 for e in entries if e.get("agare_kalla") == "byggare"),
        "oppna_granskningar": sum(e["oppna_granskningar"] for e in entries),
        "roda_linjer_traffar": sum(e["roda_linjer_traffar"] for e in entries),
        "saknar_bias_bedomning": sum(1 for e in entries if e.get("bias_status") == "saknas"),
        "total_energy_wh": round(sum(e.get("energy_wh", 0.0) for e in entries), 3),
        "per_risknivå": by_klass,
    }


def to_csv(entries: list[dict]) -> str:
    cols = [
        "project_id", "titel", "agare", "byggare", "agare_kalla", "risknivå", "status",
        "datakategorier", "skapad", "senast_andrad",
        "granskningar", "oppna_granskningar", "roda_linjer_traffar",
        "bias_status", "energy_wh", "kodgranskning",
    ]
    lines = [";".join(cols)]
    for e in entries:
        row = []
        for c in cols:
            v = "" if e.get(c) is None else str(e.get(c))
            v = v.replace('"', '""')
            row.append(f'"{v}"' if (";" in v or "\n" in v) else v)
        lines.append(";".join(row))
    return "\n".join(lines)


# --- HTML-vy (samma stil som admin-sidan) ------------------------------------

REGISTER_HTML = r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI-register — FormA(I)</title>
<style>
  :root { --navy:var(--ink); --teal:var(--accent); --muted:var(--ink-2); --line:var(--line); --bg:var(--bris); }
  * { box-sizing:border-box; }
  body { margin:0; font-family:'Segoe UI',Roboto,Arial,sans-serif; color:var(--navy); background:#fff; }
  header { padding:20px 28px; border-bottom:1px solid var(--line); }
  h1 { font-size:20px; margin:0 0 4px; }
  .counts { color:var(--muted); font-size:14px; }
  .counts b { color:var(--navy); }
  main { padding:20px 28px; }
  .controls { display:flex; gap:10px; align-items:center; margin-bottom:16px; flex-wrap:wrap; }
  .controls input, .controls select { padding:7px 10px; border:1px solid var(--line); border-radius:8px; font:inherit; }
  button { font:inherit; border:none; border-radius:8px; padding:8px 14px; cursor:pointer; background:var(--bg); color:var(--navy); }
  table { border-collapse:collapse; width:100%; font-size:14px; }
  th, td { text-align:left; padding:9px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
  th { color:var(--muted); font-weight:600; }
  .badge { font-size:12px; font-weight:700; padding:3px 9px; border-radius:999px; color:#fff; white-space:nowrap; }
  .b-öppen,.b-intern,.b-ej.klassad { background:var(--teal); }
  .b-personuppgift,.b-känslig { background:var(--tegel); }
  .b-ej { background:var(--bris-solid); }
  .warn { color:var(--tegel); font-weight:700; }
  .pill { font-size:12px; color:var(--muted); border:1px solid var(--line); padding:2px 8px; border-radius:999px; }
  button.agare { margin-top:4px; padding:2px 8px; font-size:12px; border:1px solid var(--line);
                 background:transparent; border-radius:999px; cursor:pointer; color:var(--muted); }
  button.agare:hover { color:inherit; }
  .empty { color:var(--muted); padding:30px 0; }
</style>
</head>
<body>
<header>
  <h1>AI-register</h1>
  <div class="counts" id="counts">Laddar…</div>
</header>
<main>
  <div class="controls">
    <input id="q" placeholder="Sök titel, syfte, ägare" oninput="render()">
    <select id="klass" onchange="render()">
      <option value="">Alla risknivåer</option>
      <option value="öppen">öppen</option><option value="intern">intern</option>
      <option value="personuppgift">personuppgift</option><option value="känslig">känslig</option>
      <option value="ej klassad">ej klassad</option>
    </select>
    <select id="status" onchange="render()">
      <option value="">Alla status</option>
      <option value="aktiv">aktiv</option><option value="pausad">pausad</option>
      <option value="avvecklad">avvecklad</option>
    </select>
    <button onclick="load()">Uppdatera</button>
    <a href="registry.csv" id="csv"><button>Exportera CSV</button></a>
    <label style="font-size:14px"><input type="checkbox" id="alla" onchange="load()">
      Visa ej kodkända / väntande</label>
  </div>
  <div id="list"><div class="empty">Laddar…</div></div>
</main>
<script>
let DATA = [];
function cls(k){ return 'b-' + (k||'').replace(/\s+/g,'.'); }
async function load(){
  // Registret visar bara KODKÄNDA appar. Kryssrutan tar fram de gömda (?include=alla).
  const alla = document.getElementById('alla').checked;
  const inc = alla ? '?include=alla' : '';
  const r = await fetch('registry' + inc); const j = await r.json();
  DATA = j.entries || [];
  const c = j.counts || {};
  document.getElementById('csv').href = 'registry.csv' + inc;
  document.getElementById('counts').innerHTML =
    `<b>${c.total||0}</b> appar · <b>${c.saknar_agare||0}</b> utan ägare · `+
    `<b>${c.endast_byggare||0}</b> med ärvd ägare · `+
    `<b>${c.oppna_granskningar||0}</b> öppna granskningar · <b>${c.roda_linjer_traffar||0}</b> röda linjer-träffar · `+
    `<b>${c.saknar_bias_bedomning||0}</b> utan bias-bedömning · <b>${c.total_energy_wh||0}</b> Wh totalt` +
    (c.dolda ? ` · <span class="warn">${c.dolda} visas inte</span> ` +
               `(${c.dolda_ej_kodkand||0} ej kodkända, ${c.dolda_vantar_beslut||0} väntar på beslut)` : '');
  render();
}
// Systemägarskapet ska gå att flytta utan att någon behöver anropa API:t för hand.
// Tomt svar = ta bort den utpekade ägaren; då ärvs byggaren igen.
async function sattAgare(el){
  const id = el.getAttribute('data-id');
  const nu = el.getAttribute('data-agare') || '';
  const svar = prompt('Systemägare för ' + id + '.\n\nTomt fält = ingen utpekad ägare; då ärvs den som byggde appen.', nu);
  if(svar === null){ return; }
  try{
    const r = await fetch('registry/' + encodeURIComponent(id) + '/meta', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({owner: svar})});
    const j = await r.json().catch(() => ({}));
    if(!r.ok || j.ok === false){ alert('Kunde inte spara ägaren: ' + (j.error || j.detail || ('fel ' + r.status))); return; }
    load();
  }catch(e){ alert('Kunde inte spara ägaren: ' + (e.message||e)); }
}
function render(){
  const q=document.getElementById('q').value.toLowerCase();
  const k=document.getElementById('klass').value, s=document.getElementById('status').value;
  let rows = DATA.filter(e =>
    (!k || e['risknivå']===k) && (!s || e.status===s) &&
    (!q || (e.titel+' '+e.syfte+' '+(e.agare||'')).toLowerCase().includes(q)));
  if(!rows.length){ document.getElementById('list').innerHTML='<div class="empty">Inga appar matchar.</div>'; return; }
  const body = rows.map(e => `<tr>
    <td><b>${esc(e.titel)}</b><div class="pill">${esc(e.project_id)}</div></td>
    <td>${e.agare?esc(e.agare):'<span class="warn">saknas</span>'}
        ${e.agare_kalla==='byggare'?'<div class="pill">ärvd från byggaren</div>':''}
        <div><button class="agare" data-id="${esc(e.project_id)}"
             data-agare="${esc(e.agare_utpekad||'')}" onclick="sattAgare(this)">Ändra ägare…</button></div></td>
    <td><span class="badge ${cls(e['risknivå'])}">${esc(e['risknivå'])}</span></td>
    <td>${esc(e.status)}</td>
    <td>${esc(e.syfte||'')}</td>
    <td>${e.oppna_granskningar?('<span class="warn">'+e.oppna_granskningar+' öppna</span>'):e.granskningar}</td>
    <td>${e.roda_linjer_traffar?('<span class="warn">'+e.roda_linjer_traffar+'</span>'):'0'}</td>
    <td>${e.kodgranskning==='GODKÄND'?'GODKÄND':('<span class="warn">'+esc(e.kodgranskning||'')+'</span>')}</td>
    <td>${e.bias_status==='saknas'?'<span class="warn">saknas</span>':esc(e.bias_status||'')}</td>
    <td>${e.energy_wh||0}</td>
    <td>${esc(e.senast_andrad||'')}</td></tr>`).join('');
  document.getElementById('list').innerHTML =
    `<table><thead><tr><th>App</th><th>Ägare</th><th>Risknivå</th><th>Status</th>
     <th>Syfte</th><th>Granskning</th><th>Röda linjer</th><th>Kodgranskning</th><th>Bias</th>
     <th>Energi (Wh)</th><th>Senast ändrad</th></tr></thead>
     <tbody>${body}</tbody></table>`;
}
function esc(s){ return (s||'').toString().replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
load();
</script>
</body>
</html>"""
