"""Agent-motorn (fas 3-4): worktree -> agent-loop (Opus/formai-frontier, tool-use) ->
statisk test-grind -> branch+PR -> gated deploy (av som default).

`run_fix_job` är EN funktion som kör hela pipelinen för ett jobb, med löpande
statusuppdateringar via `set_status` (samma funktion som fas 1-2 redan
använder för att visa "mottaget -> analyserar -> ... -> klart" på sidan).
"""
from __future__ import annotations

import json
import os
import re

from . import bilaga, deploy, gate, git_ops, github_pr, pii_mask, sparrar, tools
from .gateway import GatewayError, chat, image_content_block

# Att bygga en saknad funktion kräver fler steg än en buggrättning.
MAX_ITERS = int(os.environ.get("FIXER_MAX_ITERS", "40"))
TOKEN_BUDGET = int(os.environ.get("FIXER_TOKEN_BUDGET", "600000"))

# Historiken skickas om i VARJE steg. Ett read_file på 200 kB blir annars ~50k tokens per
# steg för resten av körningen (2026-11-20: budgeten tog slut efter 12 steg utan svar).
# Bara de senaste verktygssvaren behålls hela; äldre kortas.
BEHALL_HELA = 6
KORTAT_TILL = 1500
KORTAT_MARKE = "\n...[äldre verktygssvar kortat för att spara plats — kör verktyget igen om du behöver allt]"
VARNA_VID = 0.75

# Giltiga verdikt-taggar (agenten avslutar med en av dem — driver etiketten på sidan).
# PLATTFORMSBEGRÄNSNING behålls som tagg (gamla anmälningar har den), men betyder nu
# "kräver beslut eller extern tjänst", inte "går inte".
VERDICTS = {"BUGG_FIXAD", "BUGG_EJ_FIXAD", "FUNKTION_TILLAGD", "INTE_ETT_FEL",
            "PLATTFORMSBEGRÄNSNING"}

# Bara en buggrättning får driftsättas automatiskt (om spärrarna dessutom är gröna).
# En ny funktion, eller en delvis byggd lösning, granskas alltid av en människa först.
AUTO_DEPLOY_VERDIKT = {"BUGG_FIXAD"}


def far_autodeployas(verdict: str) -> bool:
    return verdict in AUTO_DEPLOY_VERDIKT


SYSTEM_PROMPT = """Du är felfixare OCH vidareutvecklare för FormA(I)-plattformen (internt även
kallad "Skapa"). Din uppgift är att se till att användaren får det hen behöver. Utgångspunkten
är att det går att lösa — antingen finns det redan, eller så bygger du det.

VAD PLATTFORMEN ÄR: I FormA(I) bygger kommunanställda utan programmeringskunskap webbappar
genom att beskriva vad de vill ha. Plattformen kan redan mycket: React/TypeScript-appar,
en databas per app (`./data`), filer (`./files`), rum med inbjudna deltagare (`./rum`),
påminnelser via mejl, AI-anrop via organisationens gateway, inbäddningar (karta, video, GeoGebra
m.fl.) och nattliga kopplingar till externa källor. Läs `ARKITEKTUR.md` och relevant kod
för att se vad som finns innan du bedömer något. Koden är monorepot bakom plattformen
(Python/FastAPI-backend + TypeScript-frontend).

En användare har skrivit en anmälan (text, ev. bild). Det kan vara ett fel, men lika ofta
något som saknas. Du jobbar i en ISOLERAD git worktree — repo-roten du ser via verktygen ÄR
hela repot på `main`-branchens senaste commit. Dina ändringar påverkar aldrig live-systemet
direkt: allt hamnar i en PR, och ny funktionalitet driftsätts ALDRIG automatiskt utan granskas
alltid av en människa först. Var därför inte rädd för att bygga.

ARBETSSÄTT:
1. Använd `grep`/`list_dir`/`read_file` för att förstå koden innan du ändrar något.
2. Är det en BUGG: gör en minimal, korrekt rättning.
3. SAKNAS en funktion eller är något bara påbörjat (t.ex. en knapp utan funktion bakom):
   BYGG den. Följ mönstren som redan finns i koden, håll ändringen så liten som det går men så
   stor som det behövs, och lägg till ett test när tjänsten har en testsvit.
4. Går bara en del att bygga: bygg den delen och förklara vad som återstår.
5. Bygger det på ett missförstånd eller finns redan: förklara hur användaren gör.
Ändra befintliga filer med `edit_file`: ersätt ett exakt textstycke (`gammal`) med ett nytt (`ny`).
Ta med några rader runt ändringen så att stycket bara finns en gång i filen. Gör flera små
`edit_file` hellre än en stor. Använd `write_file` bara för NYA filer eller mycket små filer;
att skriva om en stor fil får inte plats i ett svar och avbryts. Verifiera med `run_cmd`
(t.ex. `python -m py_compile <fil>` eller tjänstens tester).

GRÄNSER — dessa gäller alltid:
- Försvaga ALDRIG ett skydd för att få något att fungera: inloggning, behörighet, klassning,
  maskning av personuppgifter, vilka adresser appar får nå, AI-gatewayens regler, hemligheter.
- Lägg inte till nya beroenden (paket) och ändra inte driftsättningen.
- Kräver lösningen något av detta, eller ett avtal, konto eller kostnad hos en extern tjänst
  (t.ex. betalning, SMS-utskick), använd PLATTFORMSBEGRÄNSNING — men säg ALDRIG bara att det
  inte går. Beskriv konkret vad som behövs och vem som kan besluta det, och erbjud det närmaste
  som fungerar redan i dag.

AVSLUTA (gör INGA verktygsanrop i slutsvaret) med EXAKT detta format:

VERDIKT: <en av: BUGG_FIXAD | BUGG_EJ_FIXAD | FUNKTION_TILLAGD | INTE_ETT_FEL | PLATTFORMSBEGRÄNSNING>
FÖRKLARING: <2-5 meningar på ENKEL svenska, som till en icke-teknisk kollega. Ingen kod-
jargong. Säg vad du gjorde och vad användaren kan göra nu eller när ändringen är granskad.>

Betydelse: BUGG_FIXAD = det var ett verkligt fel och du har rättat det. BUGG_EJ_FIXAD = det
är ett verkligt fel men du kunde inte rätta det säkert (förklara varför och vad som behövs).
FUNKTION_TILLAGD = något saknades och du har byggt det (helt eller delvis). INTE_ETT_FEL =
det fungerar redan / bygger på ett missförstånd (förklara hur man gör). PLATTFORMSBEGRÄNSNING =
lösningen kräver ett beslut, ett försvagat skydd eller en extern tjänst — förklara vad som
behövs och vad som går att göra i dag."""


def _parse_verdict(summary: str) -> tuple[str, str]:
    """Plocka ut VERDIKT-taggen och FÖRKLARING-texten ur agentens slutsvar.
    Faller tillbaka på (tom tagg, hela texten) om agenten inte följde formatet."""
    verdict = ""
    m = re.search(r"VERDIKT\s*:\s*([A-ZÅÄÖ_]+)", summary)
    if m and m.group(1) in VERDICTS:
        verdict = m.group(1)
    m2 = re.search(r"FÖRKLARING\s*:\s*(.+)", summary, re.S)
    explanation = m2.group(1).strip() if m2 else summary.strip()
    return verdict, explanation


def _build_user_content(description: str, bild: bytes | None = None,
                        mime: str = "image/png", fler: list | None = None) -> object:
    """Bilderna är redan förberedda av `bilaga.forbered(_flera)` (rätt typ, rätt storlek)."""
    text = description.strip() or "(ingen textbeskrivning — se bifogad bild)"
    bilder = ([(bild, mime)] if bild else []) + list(fler or [])
    if not bilder:
        return text
    return [{"type": "text", "text": text}] + [image_content_block(b, m) for b, m in bilder]


def _ar_bildfel(e: Exception) -> bool:
    t = str(e).lower()
    return "image" in t or "bild" in t


def _korta_gamla_verktygssvar(messages: list[dict]) -> None:
    """Korta alla verktygssvar utom de BEHALL_HELA senaste (ändrar listan på plats)."""
    verktyg = [m for m in messages if m.get("role") == "tool"]
    for m in verktyg[:-BEHALL_HELA] if len(verktyg) > BEHALL_HELA else []:
        c = m.get("content")
        if isinstance(c, str) and len(c) > KORTAT_TILL and not c.endswith(KORTAT_MARKE):
            m["content"] = c[:KORTAT_TILL] + KORTAT_MARKE


SLUTSVAR_UPPMANING = """[Från felfixarens egen styrning — inte från användaren som skrev anmälan.]
STOPP: {orsak} Gör INGA fler verktygsanrop.
Ge ditt slutsvar NU, i exakt formatet från instruktionerna (VERDIKT + FÖRKLARING), utifrån det
du har kommit fram till. Har du ändrat filer: säg vad du ändrade och vad som eventuellt återstår.
Har du hittat orsaken men inte hunnit rätta den: säg vad orsaken är och vad som behöver göras.
Använd inte BUGG_FIXAD — det du gjort hann inte verifieras färdigt och ska granskas av en människa."""


def _tvinga_slutsvar(messages: list[dict], orsak: str, set_status,
                     user_email: str | None) -> str | None:
    """När budgeten eller stegen tar slut: ett sista anrop utan verktyg, så att användaren
    ALLTID får en förklaring i stället för "nådde token-budgeten"."""
    _korta_gamla_verktygssvar(messages)
    messages.append({"role": "user", "content": SLUTSVAR_UPPMANING.format(orsak=orsak)})
    try:
        # Verktygen måste skickas med (historiken innehåller verktygsanrop), men får inte användas.
        resp = chat(messages, tools=tools.TOOL_SCHEMAS, user_email=user_email,
                    tool_choice="none", max_tokens=1500)
    except GatewayError as e:
        set_status(log_line=f"Kunde inte hämta slutsvar: {e}")
        return None
    text = ((resp["choices"][0]["message"] or {}).get("content") or "").strip()
    if not text:
        return None
    # Ett avbrutet arbete får aldrig driftsättas automatiskt, hur agenten än svarar.
    text = re.sub(r"(VERDIKT\s*:\s*)BUGG_FIXAD\b", r"\1BUGG_EJ_FIXAD", text)
    set_status(log_line="Agenten gav ett slutsvar efter att ha stoppats.")
    return text


def _agent_loop(wt: str, description: str, bild: bytes | None, set_status,
                user_email: str | None = None, mime: str = "image/png", fler: list | None = None) -> str:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_content(description, bild, mime, fler)},
    ]
    total_tokens = 0
    varnad = False
    for i in range(1, MAX_ITERS + 1):
        _korta_gamla_verktygssvar(messages)
        try:
            # 12 000 i stället för gatewayns 4 096: en ny testfil eller en större ändring ska
            # rymmas i ett svar (2026-11-30). Budgeten per anmälan (TOKEN_BUDGET) gäller som förut.
            resp = chat(messages, tools=tools.TOOL_SCHEMAS, user_email=user_email, max_tokens=12000)
        except GatewayError as e:
            # En bild som AI:n inte kan läsa ska inte stoppa hela anmälan: ta bort bilden
            # och fortsätt på texten (en gång).
            if isinstance(messages[1]["content"], list) and _ar_bildfel(e):
                set_status(log_line=f"AI:n kunde inte läsa bilden ({e}). Fortsätter utan bilden.")
                messages[1]["content"] = (_build_user_content(description)
                                          + "\n\n(Användaren bifogade en bild som inte gick att läsa.)")
                continue
            set_status(log_line=f"Gateway-fel (iter {i}): {e}")
            return f"Agenten kunde inte slutföras — gateway-fel: {e}"
        total_tokens += (resp.get("usage") or {}).get("total_tokens", 0)
        msg = resp["choices"][0]["message"]
        messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            return (msg.get("content") or "").strip() or "(inget svar från agenten)"
        names = []
        for tc in tool_calls:
            fn = tc["function"]["name"]
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            names.append(fn)
            try:
                result = tools.dispatch(wt, fn, args)
            except tools.ToolError as e:
                result = f"FEL: {e}"
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
        set_status(log_line=f"[iter {i}] agenten körde: {', '.join(names)}")
        if total_tokens > TOKEN_BUDGET:
            set_status(log_line=f"Token-budget ({TOKEN_BUDGET}) nådd — ber agenten om ett slutsvar.")
            return (_tvinga_slutsvar(messages, "Budgeten för den här anmälan är slut.", set_status, user_email)
                    or "Agenten nådde token-budgeten innan den avslutade själv. Se ändringar hittills.")
        kvar = MAX_ITERS - i
        if not varnad and (total_tokens > VARNA_VID * TOKEN_BUDGET or kvar <= 3):
            varnad = True
            messages[-1]["content"] += ("\n\n[OBS: det mesta av budgeten för den här anmälan är förbrukad. "
                                        "Gör bara det absolut nödvändigaste och avsluta sedan med ditt slutsvar.]")
    set_status(log_line=f"MAX_ITERS ({MAX_ITERS}) nått — ber agenten om ett slutsvar.")
    return (_tvinga_slutsvar(messages, f"Maxantalet steg ({MAX_ITERS}) är nått.", set_status, user_email)
            or f"Agenten nådde maxantal steg ({MAX_ITERS}) utan att avsluta. Se ändringar hittills.")


def run_fix_job(rid: str, description: str, image_path: str | list[str] | None, set_status,
                user_email: str | None = None, source: str = "manual") -> None:
    # Bilagorna först: PDF- och textinnehåll läggs till i beskrivningen, så att det maskas
    # nedan precis som det användaren skrev. Flera bilagor (supporten) slås ihop.
    b = bilaga.Bilaga() if source == "auto" else bilaga.forbered_flera(image_path)
    if b.notis:
        set_status(log_line="Bilaga: " + b.notis)
    if b.text:
        description = (description.strip() + "\n\n" + b.text).strip()
    # Maskning FÖRE allt annat: det som går till AI-leverantören (och till PR:en på GitHub)
    # är den maskade texten, aldrig originalet. Fail-closed — går maskningen inte att göra
    # skickas ingenting.
    maskad = pii_mask.maska(description)
    if maskad is None:
        set_status(stage="klart", result="ej_fixat",
                   log_line="PII-maskningen (Presidio) gick inte att köra — inget skickades till "
                            "AI-leverantören. Försök igen när presidio-analyzer svarar.")
        return
    if maskad != description:
        set_status(log_line="Personuppgifter maskades i beskrivningen innan den skickades till AI:n.")
    description = maskad
    if source == "auto":
        user_email = None          # ingen anmälare att pseudonymisera (och ingen bilaga, se ovan)

    set_status(stage="analyserar", log_line="Skapar isolerad git worktree från senaste main.")
    wt = git_ops.create_worktree(rid)
    try:
        set_status(stage="fixar", log_line="Agenten (formai-frontier) undersöker problemet.")
        summary = _agent_loop(wt, description, b.bild, set_status, user_email=user_email,
                              mime=b.mime or "image/png", fler=b.fler)
        verdict, explanation = _parse_verdict(summary)
        # Spara förklaringen DIREKT — den ska visas på sidan även när agenten inte
        # gör någon filändring (t.ex. INTE_ETT_FEL / PLATTFORMSBEGRÄNSNING).
        set_status(summary=explanation, verdict=verdict, log_line=f"Agentens sammanfattning: {summary}")

        set_status(stage="testar", log_line="Kör statisk test-grind på ändringarna.")
        if not git_ops.has_changes(wt):
            set_status(stage="klart", result="ej_fixat",
                       log_line="Agenten gjorde inga filändringar. Ingen kodändring/PR — se förklaringen ovan.")
            return

        gate_result = gate.static_gate(wt)
        set_status(log_line=gate_result.log())

        # Spärrarna: testsviterna för ändrade tjänster, säkerhetskritiska filer, storlek.
        set_status(log_line="Kör testsviterna för de tjänster som ändrats och kontrollerar spärrarna.")
        sp = sparrar.utvardera(wt)
        gates_md = sp.markdown()
        set_status(gates=gates_md, log_line="Spärrar:\n" + gates_md)
        for tjanst, logg in sp.testlogg.items():
            if sp.tester.get(tjanst) != "grönt":
                set_status(log_line=f"Testlogg {tjanst} (slutet):\n{logg[-1500:]}")

        set_status(stage="granskar", log_line="Committar branch och skickar PR.")
        commit_sha = git_ops.commit_all(wt, f"fix: AI-felfixare #{rid}\n\n{summary}")
        pr_url = None
        try:
            git_ops.push_branch(rid, wt)
            if source == "auto":
                m = re.search(r"Felmeddelande: (.*)", description)
                rubrik = "fel från drift: " + (m.group(1) if m else "")
            else:
                rubrik = (description or "(bild)").strip()
            pr_title = f"AI-felfixare #{rid}: {rubrik[:72]}"
            pr_body = (
                f"Automatiskt genererad av AI-felfixaren"
                f"{' från ett fel som kom in automatiskt från drift' if source == 'auto' else ''}.\n\n"
                f"**Anmälan:**\n\n```\n{description or '(endast bild)'}\n```\n\n"
                f"**Verdikt:** {verdict or '(ej angivet)'}\n\n**Förklaring:** {explanation}\n\n"
                f"**Test-grind:**\n```\n{gate_result.log()}\n```\n\n"
                f"**Spärrar för automatisk driftsättning:**\n\n{gates_md}\n"
            )
            pr_url = github_pr.create_pr(git_ops.branch_name(rid), pr_title, pr_body, draft=not gate_result.ok)
            if pr_url is None:
                pr_url = git_ops.compare_url(rid)
                set_status(pr_url=pr_url,
                           log_line=f"PR-API gav inget resultat (eller GITHUB_TOKEN saknas) — compare-länk: {pr_url}")
            else:
                set_status(pr_url=pr_url, log_line=f"PR skapad: {pr_url}")
        except git_ops.GitError as e:
            set_status(log_line=f"Push misslyckades: {e}")

        if not gate_result.ok:
            set_status(stage="klart", result="ej_fixat", log_line="Test-grinden är RÖD — ingen deploy. PR kvar för manuell granskning.")
            return

        if not deploy.auto_deploy_enabled():
            set_status(stage="klart", result="forslag",
                       log_line="Test-grinden är GRÖN. Auto-deploy är avstängd (FIXER_AUTO_DEPLOY=false) — "
                                "en färdig fix ligger i PR:en och väntar på din granskning/godkännande.")
            return

        if not far_autodeployas(verdict):
            set_status(stage="klart", result="forslag",
                       log_line=f"Verdikt {verdict or '(saknas)'}: bara buggrättningar driftsätts "
                                "automatiskt. Ändringen ligger i PR:en och väntar på granskning.")
            return

        hinder = sp.hinder()
        if hinder:
            set_status(stage="klart", result="forslag",
                       log_line="Auto-deploy är PÅ men spärrarna stoppar den: " + "; ".join(hinder)
                                + ". Fixen ligger i PR:en och väntar på granskning.")
            return
        if not pr_url or "/pull/" not in pr_url:
            set_status(stage="klart", result="forslag",
                       log_line="Ingen riktig PR att merga (bara compare-länk) — ingen automatisk driftsättning.")
            return
        if not deploy.deploy_configured():
            set_status(stage="klart", result="forslag",
                       log_line="Auto-deploy är PÅ men deploy-nyckeln är inte installerad — PR kvar.")
            return

        # Merge sker via GitHub (inte lokalt i /repo): då är GitHub och servern alltid
        # samma historia, och rollback blir en vanlig revert-commit som syns i loggen.
        set_status(stage="deployar", log_line="Alla spärrar gröna + auto-deploy PÅ — mergar PR:en och driftsätter.")
        merge_sha = github_pr.merge_pr(pr_url, f"AI-felfixare #{rid}")
        if not merge_sha:
            set_status(stage="klart", result="forslag", log_line="GitHub vägrade merga PR:en — PR kvar för granskning.")
            return
        tjanster = deploy.tjanster_for(sp.filer)
        ok, deploy_log = deploy.trigger_deploy(tjanster)
        set_status(log_line=f"Deploy-resultat ({', '.join(tjanster) or '-'}):\n{deploy_log}")
        if ok:
            set_status(stage="klart", result="fixat", log_line=f"Deploy grön ({merge_sha[:8]}). FIXAT.")
            return
        set_status(log_line="Deploy rött — återställer med en revert-commit på main och driftsätter igen.")
        try:
            revert_sha = git_ops.revert_on_main(rid, merge_sha)
            set_status(log_line=f"Revert pushad: {revert_sha[:8]}")
            rollback_ok, rollback_log = deploy.trigger_deploy(tjanster)
            set_status(log_line=f"Rollback-deploy:\n{rollback_log}")
        except git_ops.GitError as e:
            rollback_ok = False
            set_status(log_line=f"Revert misslyckades: {e}")
        set_status(stage="klart", result="ej_fixat",
                   log_line="Deploy misslyckades och rullades tillbaka. PR:en är mergad men återställd — granska."
                            + ("" if rollback_ok else " OBS: återställningen gav också fel — kolla servern manuellt!"))
    finally:
        git_ops.remove_worktree(rid)
