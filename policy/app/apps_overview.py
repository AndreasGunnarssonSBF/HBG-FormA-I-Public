"""Appöversikt (F-40/F-43) — EN sida för alla byggda appar i FormA(I).

Slår ihop två källor:
  • app-sandbox-registret (körstatus active/archived, titel, ägare, senast sedd)
  • policy-registret/project.md (dataklass, öppna granskningar, röda linjer)

…och räknar fram en Grön/Gul/Röd-status per app samt länkar till appens
project.md. Hanterar även delning (F-43): ägaren lägger till en e-postadress;
en admin godkänner (admins godkänns direkt). Allt går via policy så att vi kan
identifiera användaren (Cloudflare Access) och hålla app-sandbox-nyckeln
serverside.
"""
from __future__ import annotations

import os
import re
from datetime import date

import httpx

from . import classification, klassfarg, project_md, registry
from .config import settings


# --- app-sandbox-klient (admin-nyckel serverside) ---------------------------

def _safe(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name or "")


def _headers(user_email: str | None = None) -> dict:
    h = {"X-Admin-Key": settings.app_sandbox_master_key}
    if user_email:
        h["X-Auth-Request-Email"] = user_email
    return h


async def _get(path: str) -> dict:
    url = settings.app_sandbox_url.rstrip("/") + path
    async with httpx.AsyncClient(timeout=settings.request_timeout) as c:
        r = await c.get(url, headers=_headers())
        r.raise_for_status()
        return r.json()


async def _post(path: str, json_body: dict | None, user_email: str | None = None) -> tuple[int, dict]:
    url = settings.app_sandbox_url.rstrip("/") + path
    async with httpx.AsyncClient(timeout=settings.request_timeout) as c:
        r = await c.post(url, json=json_body, headers=_headers(user_email))
        try:
            data = r.json()
        except Exception:  # noqa: BLE001
            data = {}
        return r.status_code, data


async def _delete(path: str, user_email: str | None = None) -> tuple[int, dict]:
    url = settings.app_sandbox_url.rstrip("/") + path
    async with httpx.AsyncClient(timeout=settings.request_timeout) as c:
        r = await c.delete(url, headers=_headers(user_email))
        try:
            data = r.json()
        except Exception:  # noqa: BLE001
            data = {}
        return r.status_code, data


async def app_lista() -> list[dict]:
    """Rå applista ur app-sandbox (project_id, title, last_seen, owner_email, visibility).

    Utan behörighetsfiltrering och utan `ensure_project_md` — den här används av
    livscykelvakten, som ska se ALLA appar och inte skapa filer på vägen."""
    try:
        return (await _get("/apps")).get("apps", [])
    except Exception:  # noqa: BLE001
        return []


async def byggare_map() -> dict[str, str]:
    """project_id -> e-posten för den som BYGGDE appen (app-sandbox `owner_email`).

    Registret ärver den som ägare när ingen pekats ut. Fel här får aldrig fälla
    registret: svarar inte app-sandbox visas registret utan ärvda ägare, precis
    som före den här funktionen.
    """
    try:
        apps = (await _get("/apps")).get("apps", [])
    except Exception:  # noqa: BLE001
        return {}
    ut: dict[str, str] = {}
    for a in apps:
        pid, mail = a.get("project_id"), (a.get("owner_email") or "").strip()
        if pid and mail:
            ut[pid] = mail
    return ut


# --- status (Grön/Gul/Röd) ---------------------------------------------------

def _dist_index_exists(project_id: str) -> bool:
    p = os.path.join(settings.projects_dir, _safe(project_id), "dist", "index.html")
    return os.path.isfile(p)


def _status_color(app: dict, reg_entry: dict | None, has_index: bool) -> tuple[str, str]:
    """Returnerar (färg, motivering). Färg ∈ {grön, gul, röd}."""
    run_status = (app.get("status") or "").lower()
    if run_status == "archived":
        return "röd", "Arkiverad (vilande) — öppnas automatiskt vid nästa besök."
    if not has_index:
        return "röd", "Saknar färdigt bygge (ingen index.html) — kör bygget klart och publicera."
    # Automatisk kodgranskning (app-sandbox): HÖG-risk i koden → röd (kräver mänsklig granskning).
    cr = str(app.get("codereview") or "").upper()
    if cr == "AVVISAD":
        return "röd", "Automatisk kodgranskning: HÖG-risk-mönster i koden — kräver granskning innan publik drift."

    reasons: list[str] = []
    if cr == "ANMÄRKNING":
        reasons.append("kodgranskning: anmärkning")
    if reg_entry is None:
        reasons.append("saknar project.md")
    else:
        if reg_entry.get("risknivå") in (None, "ej klassad"):
            reasons.append("saknar dataklassning")
        if (reg_entry.get("oppna_granskningar") or 0) > 0:
            reasons.append("öppna granskningar")
        if (reg_entry.get("roda_linjer_traffar") or 0) > 0:
            return "röd", "Röda linjer-träff — kräver åtgärd innan publik drift."
    if reasons:
        return "gul", "Körs, men behöver kompletteras: " + ", ".join(reasons) + "."
    return "grön", "Publicerad, klassad och utan öppna anmärkningar."


async def list_overview(user_email: str, is_admin: bool) -> list[dict]:
    """Lista appar (admins ser alla, övriga sina egna + delade till dem) med
    sammanslagen status och project.md-info. Säkrar att en project.md finns."""
    data = await _get("/apps")
    apps = data.get("apps", [])
    mail = (user_email or "").strip().lower()

    out: list[dict] = []
    for a in apps:
        pid = a.get("project_id")
        if not pid:
            continue
        owner = (a.get("owner_email") or "").strip().lower()

        # Behörighet: admin ser allt; annars ägare eller godkänd delning.
        if not is_admin:
            allowed = (owner and mail == owner)
            if not allowed:
                shares = await _shares_for(pid)
                allowed = any(
                    s.get("email", "").lower() == mail and s.get("status") == "approved"
                    for s in shares
                )
            if not allowed:
                continue

        # Säkra en project.md (skapas tom-mall första gången).
        title = a.get("title") or pid
        project_md.ensure_project_md(pid, title)
        reg_entry = registry.get_entry(pid, owner)

        has_index = _dist_index_exists(pid)
        color, why = _status_color(a, reg_entry, has_index)

        out.append({
            "project_id": pid,
            "title": title,
            "owner_email": owner or None,
            "status": a.get("status"),
            "last_seen": a.get("last_seen"),
            "created_at": a.get("created_at"),
            "url": f"/app/{pid}/",
            "project_md_url": f"/appar/{pid}/project.md",
            "risknivå": (reg_entry or {}).get("risknivå", "ej klassad"),
            # Dataklassens EGET trafikljus (beställarbeslut 2026-09-09). Skilt från
            # `color` ovan, som beskriver driftstatus: en app kan vara grön i drift
            # och röd i data. Motiveringen räknas fram ur syftet, se klassfarg.py.
            **{
                f"klass_{k}": v
                for k, v in klassfarg.bedom(
                    (reg_entry or {}).get("risknivå"), (reg_entry or {}).get("syfte")
                ).items()
            },
            "oppna_granskningar": (reg_entry or {}).get("oppna_granskningar", 0),
            "color": color,
            "status_text": why,
            # F-45: syns i listan så att ägaren ser om appen är intern eller publik,
            # utan att behöva gissa av att länken fungerar.
            "visibility": a.get("visibility") or "intern",
            "publish_status": a.get("publish_status"),
            "is_owner": bool(owner) and mail == owner,
            "can_share": is_admin or (bool(owner) and mail == owner),
            "can_delete": is_admin or (bool(owner) and mail == owner),
            # Systemägarskapet: vem som ANSVARAR, till skillnad från owner_email
            # som säger vem som byggde. Är den ärvd står ingen utpekad ännu.
            "systemagare": (reg_entry or {}).get("agare"),
            "systemagare_utpekad": bool((reg_entry or {}).get("agare_utpekad")),
        })
    out.sort(key=lambda e: (e.get("last_seen") or ""), reverse=True)
    return out


async def _shares_for(project_id: str) -> list[dict]:
    try:
        d = await _get(f"/app/{project_id}/shares")
        return d.get("shares", [])
    except Exception:  # noqa: BLE001
        return []


async def list_shares(project_id: str) -> list[dict]:
    return await _shares_for(project_id)


async def is_owner_or_admin(project_id: str, requester: str, is_admin: bool) -> bool:
    """⚠️ Ägarkollen MÅSTE göras här i policy — app-sandbox kan inte göra den åt oss.

    `_headers()` skickar alltid master-nyckeln, och app-sandbox tolkar nyckeln som
    admin. Dess egna ägarkontroller hoppas därför över för ALLT som kommer via policy.
    Utan den här funktionen kunde vem som helst som var inloggad begära delning av,
    lista delningarna för, eller återkalla en delning på någon annans app.

    Läser /apps direkt i stället för list_overview(): den senare anropar
    `ensure_project_md` och SKAPAR filer på disk — en behörighetskontroll ska inte
    ha biverkningar."""
    if is_admin:
        return True
    mail = (requester or "").strip().lower()
    if not mail:
        return False
    try:
        apps = (await _get("/apps")).get("apps", [])
    except Exception:  # noqa: BLE001
        return False  # fail-closed: kan vi inte verifiera ägarskap, neka
    app = next((a for a in apps if a.get("project_id") == project_id), None)
    owner = (app or {}).get("owner_email") or ""
    return bool(owner) and owner.strip().lower() == mail


# Klasser där systemägaren ALLTID måste vara utpekad innan appen lämnar byggarens
# egna händer — där är frågan "vem svarar när det larmar?" inte teoretisk.
KLASSER_SOM_KRAVER_UTPEKAD = ("personuppgift", "känslig")


async def sakra_systemagare(project_id: str, requester: str, is_admin: bool,
                            *, publik: bool = False) -> str | None:
    """Ser till att appen har en utpekad systemägare innan den delas eller publiceras.
    Returnerar ett felmeddelande om den inte får lämna byggaren än, annars None.

    Varför inte bara neka och be någon fylla i ett fält: det vanligaste fallet är att
    den som delar ÄR byggaren, och då finns svaret redan. Då skrivs hen in som
    systemägare i stället för att mötas av en spärr — kravet uppfylls utan att någon
    blir stoppad. Spärren slår bara till där ingen byggare är känd (äldre appar), och
    det är precis de fall som kräver ett mänskligt beslut.
    """
    bmap = await byggare_map()
    byggare = (bmap.get(project_id) or "").strip()
    entry = registry.get_entry(project_id, byggare)
    if entry is not None and entry.get("agare_utpekad"):
        return None

    if entry is not None:
        kraver = (publik
                  or entry.get("risknivå") in KLASSER_SOM_KRAVER_UTPEKAD
                  # Andra delningen och framåt: appen är inte längre en persons verktyg.
                  or len(await _shares_for(project_id)) >= 1)
        if not kraver:
            return None

    mail = (requester or "").strip().lower()
    if byggare and (is_admin or mail == byggare.lower()):
        registry.set_meta(project_id, owner=byggare)
        return None
    return ("Appen har ingen utpekad systemägare och den som byggde den är okänd. "
            "En administratör måste peka ut en systemägare i AI-registret "
            "(Admin → AI-register → Ändra ägare) innan appen kan delas vidare.")


async def add_share(project_id: str, email: str, requester: str, is_admin: bool) -> dict:
    """Dela appen till en e-postadress. Admins godkänns direkt; övriga ägares
    begäran blir 'pending' tills en admin godkänner."""
    email = (email or "").strip().lower()
    if not email or "@" not in email:
        return {"ok": False, "error": "Ogiltig e-postadress."}
    if (fel := await sakra_systemagare(project_id, requester, is_admin)):
        return {"ok": False, "error": fel}
    # Begär delning (admin-nyckel => app-sandbox tillåter oavsett ägarkoll).
    st, data = await _post(f"/app/{project_id}/share", {"email": email}, requester)
    if st >= 400:
        return {"ok": False, "error": data.get("detail") or f"app-sandbox svarade {st}"}
    share = data.get("share") or {}
    # Admins godkänner direkt så att åtkomsten gäller omedelbart.
    if is_admin and share.get("id"):
        st2, data2 = await _post(f"/shares/{share['id']}/approve", None, requester)
        if st2 < 400:
            return {"ok": True, "share": data2.get("share", share), "approved": True}
    return {"ok": True, "share": share, "approved": share.get("status") == "approved",
            "info": None if is_admin else "Väntar på admin-godkännande."}


# ---- F-45: publicera öppet (ägaren begär, admin godkänner) ------------------
#
# Samma mönster som delning ovan, av samma skäl. Skillnaden: delning öppnar appen
# för EN namngiven person, publicering öppnar den för hela internet. Därför
# godkänner en admin ALDRIG sin egen begäran automatiskt här — till skillnad från
# add_share, där admins delning verkställs direkt.

async def request_publish(project_id: str, requester: str, is_admin: bool = False,
                          niva: str = "publik", manader: int = 12) -> dict:
    """Ägaren (eller admin) begär en högre åtkomstnivå för en period (2026-10-13):
    'organisationen' (alla med stadskonto) eller 'publik' (utan inloggning), 3/6/12 månader.
    Ändrar ingen åtkomst — en admin godkänner."""
    # Hela organisationen och publikt öppnar appen för många fler än ägaren valt ut. Där är en
    # utpekad systemägare ett krav oavsett klass — annars finns ingen att fråga den
    # dag något händer.
    if (fel := await sakra_systemagare(project_id, requester, is_admin, publik=True)):
        return {"ok": False, "error": fel}
    st, data = await _post(f"/app/{project_id}/publish", {"niva": niva, "manader": int(manader)}, requester)
    if st >= 400:
        return {"ok": False, "error": data.get("detail") or f"app-sandbox svarade {st}"}
    return {"ok": True, "app": data.get("app"), "info": "Väntar på admin-godkännande."}


async def decide_publish(project_id: str, approve: bool, decider: str,
                         bekrafta_oppen: bool = False) -> dict:
    """Admin godkänner/avslår. Avslag används också för att ÅTERKALLA en publicering.

    Klassen skrivs EFTER app-sandbox svar: stoppas godkännandet där (t.ex. av kodgranskningen)
    har inget ändrats. Misslyckas skrivningen förblir appen stängd, eftersom publik kräver
    öppen klass."""
    st, data = await _post(f"/app/{project_id}/publish/decide",
                           {"approve": bool(approve), "bekrafta_oppen": bool(bekrafta_oppen)}, decider)
    if st >= 400:
        return {"ok": False, "error": data.get("detail") or f"app-sandbox svarade {st}"}
    if data.get("klass_ska_bekraftas"):
        if not bekrafta_klass_oppen(project_id, decider):
            return {"ok": False, "error": "Godkännandet sparades, men dataklassen gick inte att ändra. "
                                          "Appen är stängd tills det är löst."}
        data["publik"], data["niva"] = True, "publik"
    return {"ok": True, "app": data.get("app"), "publik": bool(data.get("publik")),
            "niva": data.get("niva"), "atkomst_till": data.get("atkomst_till")}


def bekrafta_klass_oppen(project_id: str, av: str) -> bool:
    """Sätt öppen klass efter en admins intygande, och skriv namnet i appens project.md.
    Personuppgift och känslig ändras aldrig här, oavsett vem som frågar."""
    innehall = project_md.read_project_md(project_id)
    if innehall is None:
        project_md.ensure_project_md(project_id, project_id)
        innehall = project_md.read_project_md(project_id) or ""
    nu = classification.extract_classification(innehall)
    if nu in (classification.DataClass.PERSONAL, classification.DataClass.SENSITIVE):
        return False
    try:
        project_md.write_project_md(project_id, classification.set_classification(
            innehall, classification.DataClass.OPEN).rstrip() +
            f"\n- {date.today().isoformat()}: dataklass öppen, bekräftad av {av} vid publicering\n")
    except OSError:
        return False
    return True


async def sank_atkomst(project_id: str, niva: str, requester: str) -> dict:
    """Ägaren/admin sänker nivån direkt (publik → organisationen → intern). Inget godkännande."""
    st, data = await _post(f"/app/{project_id}/atkomst/sank", {"niva": niva}, requester)
    if st >= 400:
        return {"ok": False, "error": data.get("detail") or f"app-sandbox svarade {st}"}
    return {"ok": True, "app": data.get("app"), "niva": data.get("niva")}


async def list_publish_requests(status: str | None = "pending") -> list[dict]:
    try:
        d = await _get(f"/publish/requests?status={status or ''}")
        return d.get("requests", [])
    except Exception:  # noqa: BLE001
        return []


async def revoke_share(project_id: str, email: str, requester: str) -> dict:
    from urllib.parse import quote

    st, data = await _delete(
        f"/app/{project_id}/share?email={quote((email or '').strip().lower())}", requester
    )
    if st >= 400:
        return {"ok": False, "error": data.get("detail") or f"app-sandbox svarade {st}"}
    return {"ok": True, **data}


async def delete_app(project_id: str, requester: str, is_admin: bool) -> dict:
    """Radera en app helt (register + filer). Endast admin eller appens ägare."""
    mail = (requester or "").strip().lower()
    try:
        data = await _get("/apps")
        apps = data.get("apps", [])
    except Exception:  # noqa: BLE001
        apps = []
    app = next((a for a in apps if a.get("project_id") == project_id), None)
    if not app:
        return {"ok": False, "error": "Appen finns inte."}
    owner = (app.get("owner_email") or "").strip().lower()
    if not is_admin and not (owner and mail == owner):
        return {"ok": False, "error": "Endast appens ägare eller admin kan radera appen."}
    st, resp = await _delete(f"/apps/{project_id}", requester)
    if st >= 400:
        return {"ok": False, "error": resp.get("detail") or f"app-sandbox svarade {st}"}
    return {"ok": True, **resp}


# --- HTML-sida ---------------------------------------------------------------

APPAR_HTML = r"""<!DOCTYPE html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mina appar — FormA(I)</title>
<style>
  :root { --gron:var(--gran); --gul:var(--ink); --rod:var(--tegel); --bl:var(--ink); }
  * { box-sizing: border-box; }
  body { font-family: 'Segoe UI', Arial, sans-serif; color: var(--bl);
         max-width: 980px; margin: 0 auto; padding: 24px 20px 64px; background:var(--bris); }
  h1 { font-size: 1.6rem; margin: 0 0 4px; }
  .sub { color:var(--ink-2); margin: 0 0 24px; }
  .nav a { color:var(--ink-2); text-decoration:none; margin-right:14px; font-size:.92rem; }
  .card { background:#fff; border:1px solid var(--line); border-radius:12px; padding:16px 18px;
          margin-bottom:14px; box-shadow:0 1px 2px rgba(0,0,0,.03); }
  .row { display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
  .dot { width:14px; height:14px; border-radius:50%; flex:0 0 auto; }
  .dot.gron{background:var(--gron);} .dot.gul{background:var(--gul);} .dot.rod{background:var(--rod);}
  /* Dataklassens trafikljus — egen skala, egen rad. Färgen är organisationens: grön Pålsjö,
     gul Sommar med Vintersund som text (gult kan aldrig bära text), röd tegel. */
  .klass { display:inline-flex; align-items:center; gap:6px; font-size:.78rem; font-weight:600;
           padding:3px 10px; border-radius:999px; border:1px solid; }
  .klass .kdot { width:9px; height:9px; border-radius:50%; flex:0 0 auto; }
  .klass.gron { background:var(--gran-bg); border-color:var(--gran-line); color:var(--gran); }
  .klass.gron .kdot { background:var(--gran); }
  .klass.gul  { background:var(--sommar-bg); border-color:var(--sommar-line); color:var(--ink); }
  .klass.gul .kdot { background:var(--sommar-dot); }
  .klass.rod  { background:var(--tegel-bg); border-color:var(--tegel-line); color:var(--tegel); }
  .klass.rod .kdot { background:var(--tegel); }
  .klass.gra  { background:var(--surface-2); border-color:var(--line-2); color:var(--ink-2); }
  .klass.gra .kdot { background:var(--ink-3); }
  .klassvarfor { color:var(--ink-2); font-size:.83rem; margin:6px 0 0; line-height:1.5; }
  .klassvarfor.flagga { color:var(--tegel); font-weight:500; }
  .title { font-weight:600; font-size:1.05rem; }
  .meta { color:var(--ink-2); font-size:.82rem; }
  .why { color:var(--ink-2); font-size:.85rem; margin:6px 0 0; }
  .links a { color:var(--ink-2); text-decoration:none; font-size:.88rem; margin-right:14px; }
  .links a:hover { text-decoration:underline; }
  .pill { font-size:.72rem; padding:2px 8px; border-radius:999px; background:var(--bris); color:var(--ink-2); }
  .share { margin-top:12px; border-top:1px solid var(--line); padding-top:10px; }
  .share input { padding:7px 10px; border:1px solid var(--line); border-radius:8px; font-size:.88rem; min-width:230px; }
  .share button { padding:7px 12px; border:0; border-radius:8px; background:var(--accent); color:#fff; cursor:pointer; font-size:.85rem; }
  .share button.sec { background:var(--bris); color:var(--ink-2); }
  .chips { margin-top:8px; display:flex; gap:8px; flex-wrap:wrap; }
  .chip { background:var(--bris); border-radius:999px; padding:4px 10px; font-size:.8rem; display:flex; gap:8px; align-items:center; }
  .chip.pending { background:var(--sommar-bg); }
  .chip b { font-weight:600; }
  .chip .x { cursor:pointer; color:var(--tegel); font-weight:700; }
  .empty { color:var(--ink-2); padding:30px; text-align:center; }
  .legend { font-size:.82rem; color:var(--ink-2); margin: 4px 0 14px; }
  .legend span { margin-right:16px; }
  .count { color:var(--ink-2); font-size:.85rem; margin: 0 0 14px; }
  .idtag { font-family: ui-monospace, 'Cascadia Code', Consolas, monospace; font-size:.74rem; color:var(--ink-3); }
  .actions { margin-top:12px; display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
  .btn { padding:6px 12px; border-radius:8px; border:1px solid var(--line); background:#fff; color:var(--ink-2);
         cursor:pointer; font-size:.85rem; text-decoration:none; display:inline-flex; align-items:center; gap:6px; }
  .btn:hover { background:var(--bris); }
  .btn.ghost { color:var(--ink-2); }
  .btn.danger { color:var(--tegel); border-color:var(--tegel-line); }
  .btn.danger:hover { background:var(--tegel-bg); }
  .btn:disabled { opacity:.6; cursor:default; }
</style>
</head>
<body>
  <h1 id="pageTitle">Mina appar</h1>
  <p class="sub" id="pageSub">Översikt över dina byggda appar i FormA(I) — status, project.md och delning.</p>
  <div class="nav" style="margin-bottom:14px;">
    <a href="/">← Till byggverkstaden</a>
    <a href="/help">Hjälp</a>
  </div>
  <div class="legend">
    <span><b style="color:var(--gron)">●</b> Grön = klar &amp; klassad</span>
    <span><b style="color:var(--gul)">●</b> Gul = behöver kompletteras</span>
    <span><b style="color:var(--rod)">●</b> Röd = vilande/ej publicerad</span>
  </p>
  <p class="legend">
    <b>Dataklass</b> (chippet) — vad appen hanterar, inte hur den mår i drift:
    <span class="klass gron"><span class="kdot"></span>Öppen</span>
    <span class="klass gul"><span class="kdot"></span>Intern</span>
    <span class="klass rod"><span class="kdot"></span>Personuppgifter / känsligt</span>
  </div>
  <p class="count" id="count"></p>
  <div id="list"><p class="empty">Laddar…</p></div>

<script>
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => (
  { '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;' }[c]));

async function load() {
  const list = document.getElementById('list');
  let data = {};
  try {
    const r = await fetch('/appar/data');
    data = await r.json();
  } catch (e) { list.innerHTML = '<p class="empty">Kunde inte ladda appar.</p>'; return; }
  const apps = data.apps || [];
  if (data.is_admin) {
    document.getElementById('pageTitle').textContent = 'Alla appar';
    document.getElementById('pageSub').textContent = 'Adminöversikt — alla byggda appar i FormA(I) med status, project.md och delning.';
  }
  const count = document.getElementById('count');
  if (count) count.textContent = apps.length ? (apps.length + (apps.length === 1 ? ' app' : ' appar')) : '';
  if (!apps.length) { list.innerHTML = '<p class="empty">Inga appar än. Beskriv en app i byggverkstaden — den byggs automatiskt, och du publicerar den när du är nöjd.</p>'; return; }
  list.innerHTML = '';
  for (const a of apps) {
    const card = document.createElement('div');
    card.className = 'card';
    const shareId = 'share-' + Math.random().toString(36).slice(2);
    card.innerHTML =
      '<div class="row">' +
        '<span class="dot ' + esc(a.color) + '"></span>' +
        '<span class="title">' + esc(a.title) + '</span>' +
        '<span class="klass ' + esc(a.klass_farg) + '" title="' + esc(a.klass_innebord) + '">' +
          '<span class="kdot"></span>' + esc(a.klass_etikett) +
        '</span>' +
      '</div>' +
      '<div class="row" style="margin-top:3px;">' +
        '<span class="idtag">' + esc(a.project_id) + '</span>' +
        '<span class="meta">' + (a.owner_email ? 'Ägare: ' + esc(a.owner_email) : 'Ingen ägare') + '</span>' +
      '</div>' +
      '<p class="why">' + esc(a.status_text) + '</p>' +
      '<p class="klassvarfor' + (a.klass_overstyrd ? ' flagga' : '') + '">' +
        (a.klass_overstyrd ? '⚠ ' : '') + esc(a.klass_motivering) + '</p>' +
      '<div class="actions">' +
        '<a class="btn" href="' + esc(a.url) + '" target="_blank">Öppna app ↗</a>' +
        '<a class="btn ghost" href="' + esc(a.project_md_url) + '" target="_blank">project.md ↗</a>' +
        (a.can_share ? '<button class="btn ghost" data-toggle="1">Dela…</button>' : '') +
        (a.can_delete ? '<button class="btn danger" data-del="1">Radera</button>' : '') +
      '</div>' +
      (a.can_share ? '<div class="share" id="' + shareId + '" data-id="' + esc(a.project_id) + '" style="display:none;"></div>' : '');
    list.appendChild(card);
    if (a.can_share) {
      const shareEl = card.querySelector('.share');
      renderShare(shareEl, a.project_id);
      const tgl = card.querySelector('[data-toggle]');
      if (tgl) tgl.onclick = () => { shareEl.style.display = (shareEl.style.display === 'none') ? 'block' : 'none'; };
    }
    if (a.can_delete) {
      const delBtn = card.querySelector('[data-del]');
      if (delBtn) delBtn.onclick = () => deleteApp(a, card, delBtn);
    }
  }
}

async function deleteApp(a, card, btn) {
  if (!confirm('Radera appen "' + a.title + '" permanent?\n\nDetta tar bort appen och dess filer på servern och kan inte ångras.')) return;
  btn.disabled = true; btn.textContent = 'Raderar…';
  try {
    const r = await fetch('/appar/' + encodeURIComponent(a.project_id), { method: 'DELETE' });
    const d = await r.json();
    if (d.ok) { card.remove(); }
    else { alert('Kunde inte radera: ' + (d.error || r.status)); btn.disabled = false; btn.textContent = 'Radera'; }
  } catch (e) { alert('Kunde inte radera.'); btn.disabled = false; btn.textContent = 'Radera'; }
}

async function renderShare(el, pid) {
  el.innerHTML = '<div class="row"><input type="email" placeholder="dela till e-post…"/>' +
    '<button>Dela</button></div><div class="chips">Laddar delningar…</div>';
  const input = el.querySelector('input');
  const btn = el.querySelector('button');
  const chips = el.querySelector('.chips');
  btn.onclick = async () => {
    const email = (input.value || '').trim();
    if (!email) return;
    btn.disabled = true; btn.textContent = 'Delar…';
    try {
      const r = await fetch('/appar/' + encodeURIComponent(pid) + '/share', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email }) });
      const d = await r.json();
      if (!d.ok) alert('Kunde inte dela: ' + (d.error || r.status));
      input.value = '';
    } catch (e) { alert('Kunde inte dela.'); }
    btn.disabled = false; btn.textContent = 'Dela';
    loadShares(chips, pid);
  };
  loadShares(chips, pid);
}

async function loadShares(chips, pid) {
  let shares = [];
  try {
    const r = await fetch('/appar/' + encodeURIComponent(pid) + '/shares');
    shares = (await r.json()).shares || [];
  } catch (e) {}
  if (!shares.length) { chips.innerHTML = '<span class="meta">Inte delad med någon än.</span>'; return; }
  chips.innerHTML = '';
  for (const s of shares) {
    const c = document.createElement('span');
    c.className = 'chip' + (s.status === 'pending' ? ' pending' : '');
    c.innerHTML = '<b>' + esc(s.email) + '</b>' +
      (s.status === 'pending' ? ' <span class="meta">(väntar)</span>' : '') +
      ' <span class="x" title="Ta bort">✕</span>';
    c.querySelector('.x').onclick = async () => {
      if (!confirm('Ta bort delning till ' + s.email + '?')) return;
      await fetch('/appar/' + encodeURIComponent(pid) + '/share?email=' + encodeURIComponent(s.email), { method: 'DELETE' });
      loadShares(chips, pid);
    };
    chips.appendChild(c);
  }
}

load();
</script>
</body>
</html>
"""
