from __future__ import annotations

from datetime import date

from mcp.server.fastmcp import FastMCP

from . import bias, classification, eneo, gateway, intranat, llm_user, match, needs, project_md, redlines, registry, reviews, safety, sharepoint, sustainability, templates, transparency
from .config import settings

mcp = FastMCP("formai-policy")


@mcp.tool()
async def sok_intranat(fraga: str, k: int = 6) -> dict:
    """Sök i intranätet (Exempelby kommuns intranät) och få ett svar med käll-URL:er.

    Använd detta när en medarbetare frågar var något finns eller hur en rutin funkar.
    Svaret grundas ENBART på intranätets sidor och hänvisar till källorna. Körs helt
    lokalt (embeddings + svar på organisationens server)."""
    return intranat.answer(fraga, k=k)


@mcp.tool()
async def synka_intranat() -> dict:
    """Indexera om intranätet från WordPress REST API (full omindexering).

    Körs normalt schemalagt av n8n (t.ex. nattligt). Returnerar hur många sidor och
    chunkar som indexerades. Kräver INTRANET_BASE_URL och att policy-tjänsten når den adressen."""
    return intranat.sync(full=True)


@mcp.tool()
async def sok_sharepoint(fraga: str, k: int = 6) -> dict:
    """Sök i organisationens uppladdade SharePoint-dokument och svara med källor.

    Använd när en agent behöver Exempelby kommuns interna, kurerade dokument (t.ex.
    riktlinjer och rutiner). Svaret grundas ENBART på de uppladdade dokumenten och
    hänvisar till källorna (SharePoint-länk eller filnamn). Körs helt lokalt
    (embeddings + svar på organisationens server).

    OBS: i direktläsningsläget (`SHAREPOINT_LIVE=1`) svarar verktyget ingenting, eftersom
    en MCP-anropare inte bär någon användaridentitet — och utan den kan åtkomsten inte
    behörighetstrimmas mot SharePoint. Använd `/sharepoint` i webbgränssnittet i stället."""
    if sharepoint._live():
        return {
            "ok": False,
            "reason": "SharePoint-sökning via MCP är avstängd i direktläsningsläget "
            "(kräver inloggad användares behörighet). Använd /sharepoint i FormA(I).",
        }
    return sharepoint.answer(fraga, k=k)


@mcp.tool()
async def get_project_md_template(title: str = "Min app") -> str:
    """Hämta en mall för project.md med de obligatoriska rubrikerna."""
    return project_md.PROJECT_MD_TEMPLATE.format(title=title, date=date.today().isoformat())


@mcp.tool()
async def write_project_md(project_id: str, content: str) -> dict:
    """Skriv/uppdatera project.md för ett projekt och validera strukturen."""
    path = project_md.write_project_md(project_id, content)
    v = project_md.validate_structure(content)
    return {
        "saved": True,
        "path": path,
        "structure_ok": v.ok,
        "missing": v.missing_sections,
        "issues": v.issues,
    }


@mcp.tool()
async def list_templates() -> list[dict]:
    """Lista tillgängliga mallar/startpunkter med namn, beskrivning, dataklass
    och en startprompt att bygga vidare på."""
    return [
        {
            "id": t.id,
            "namn": t.namn,
            "beskrivning": t.beskrivning,
            "kategori": t.kategori,
            "ikon": t.ikon,
            "dataklass": t.dataklass,
            "startprompt": t.startprompt,
        }
        for t in templates.list_templates()
    ]


@mcp.tool()
async def create_project_from_template(project_id: str, template_id: str) -> dict:
    """Skapa ett nytt projekt från en mall: skriver en förifylld project.md med
    rätt dataklass och returnerar vilka modeller som därmed tillåts."""
    return templates.instantiate(project_id, template_id)


@mcp.tool()
async def get_allowed_models(klass: str) -> dict:
    """Vilka modeller får användas för en given dataklass
    (öppen/intern/personuppgift/känslig)? Lokal modell är alltid default."""
    d = classification.decide_model(klass)
    return {
        "klass": d.klass.value if d.klass else None,
        "allowed_models": d.allowed_models,
        "default_model": d.default_model,
        "reason": d.reason,
    }


@mcp.tool()
async def set_data_classification(project_id: str, klass: str) -> dict:
    """Sätt projektets dataklass i project.md (Datahantering) och returnera
    vilka modeller som därmed tillåts. Skapar en project.md från mallen om den saknas."""
    content = project_md.read_project_md(project_id)
    if content is None:
        content = project_md.PROJECT_MD_TEMPLATE.format(
            title=project_id, date=date.today().isoformat()
        )
    try:
        updated = classification.set_classification(content, klass)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    project_md.write_project_md(project_id, updated)
    d = classification.decide_model(klass)
    return {
        "ok": True,
        "klass": d.klass.value if d.klass else None,
        "allowed_models": d.allowed_models,
        "default_model": d.default_model,
    }


@mcp.tool()
async def auto_classify(
    description: str,
    project_id: str | None = None,
    template_class: str | None = None,
    collects_data: bool | None = None,
) -> dict:
    """Auto-klassa ett projekt (F-11) utifrån en beskrivning av appen. AI:n (bolt.diy)
    anropar DETTA i stället för att låta användaren välja dataklass manuellt.

    Returnerar föreslagen dataklass, tillåtna modeller, ev. EN klarspråksfråga att
    ställa (`needs_confirmation` + `confirmation_question`), och om ärendet flaggats
    för mänsklig granskning (`review_id` — syns på admin-sidan). Skriver klassen till
    project.md om `project_id` anges (skapar från mallen om den saknas). Regler i
    Kravspec 3.2.1: signaler om personuppgifter/känsligt eskalerar autonomt; vill man
    öppna moln men appen samlar in data ställs en bekräftelsefråga; osäkert → mest
    restriktivt (endast lokal modell)."""
    # Röda linjer först: förbjudna användningar ska aldrig byggas (Digital Ethics).
    rl = redlines.check(description)
    if rl.hits:
        redlines.log_hit(project_id, rl, context="auto-classify")
    if rl.blocked:
        return {"blocked_by_redlines": True, "redlines": rl.as_dict(), "reason": rl.reason}
    r = classification.auto_classify(description, template_class, collects_data)
    d = classification.decide_model(r.klass)
    review_id = None
    if r.needs_review:
        rec = reviews.create_review(
            project_id=project_id or "(ej kopplat)",
            klass=r.klass.value,
            kind="bekräftelse" if r.needs_confirmation else "klassning",
            rationale=r.rationale,
            signals=r.signals,
        )
        review_id = rec["id"]
    written = False
    if project_id:
        content = project_md.read_project_md(project_id)
        if content is None:
            content = project_md.PROJECT_MD_TEMPLATE.format(
                title=project_id, date=date.today().isoformat()
            )
        project_md.write_project_md(
            project_id, classification.set_classification(content, r.klass)
        )
        written = True
    return {
        **r.as_dict(),
        "allowed_models": d.allowed_models,
        "default_model": d.default_model,
        "review_id": review_id,
        "project_md_written": written,
    }


@mcp.tool()
async def check_redlines(description: str, project_id: str | None = None) -> dict:
    """Kontrollera en app-idé mot FormA(I):s röda linjer (förbjudna användningar
    enligt EU AI Act art. 5 + organisationens egna röda linjer). Anropa DETTA tidigt i
    designfasen. Returnerar om idén är blockerad och vilka röda linjer som träffats.
    Träffar loggas för audit. En blockerad idé ska inte byggas vidare."""
    rl = redlines.check(description)
    if rl.hits:
        redlines.log_hit(project_id, rl, context="check")
    return rl.as_dict()


@mcp.tool()
async def list_ai_register(
    klass: str | None = None, status: str | None = None, q: str | None = None
) -> dict:
    """Lista det samlade AI-registret över alla appar i FormA(I) (Digital Ethics:
    samlat AI-register). Genereras ur project.md + granskningar + röda linjer.
    Filtrera på risknivå (klass), status (aktiv/pausad/avvecklad) eller fritext (q)."""
    return {"entries": registry.list_entries(klass, status, q), "counts": registry.counts()}


@mcp.tool()
async def get_ai_register_entry(project_id: str) -> dict:
    """Hämta en enskild registerpost (ägare, syfte, risknivå, datakategorier,
    status, granskningar, röda linjer-träffar) för ett projekt."""
    e = registry.get_entry(project_id)
    return e if e else {"found": False}


@mcp.tool()
async def request_deploy(project_id: str) -> dict:
    """Deploy-grind: släpper bara igenom om project.md är komplett
    (struktur + ev. Eneo-granskning enligt REQUIRE_ENEO_REVIEW)."""
    content = project_md.read_project_md(project_id)
    if content is None:
        return {"allowed": False, "reason": "Ingen project.md finns — skapa den först."}

    v = project_md.validate_structure(content)
    if not v.ok:
        return {"allowed": False, "reason": "project.md är ofullständig", "issues": v.issues}

    # Röda linjer (fail-closed backstop): förbjuden användning stoppar deploy.
    rl = redlines.check(content)
    if rl.hits:
        redlines.log_hit(project_id, rl, context="deploy")
    if rl.blocked:
        return {"allowed": False, "reason": rl.reason, "redlines": rl.as_dict()}

    # Transparens (lagnära): flagga i granskningsflödet om appen genererar
    # AI-innehåll utan beskriven märkning. Blockerar bara om enforce.
    tr = transparency.check_project(content)
    if not tr.ok:
        pid = project_id or "(ej kopplat)"
        if not any(r.get("project_id") == pid and r.get("kind") == "transparens"
                   for r in reviews.list_reviews("pending")):
            klass = classification.extract_classification(content)
            reviews.create_review(
                project_id=pid, klass=klass.value if klass else "ej klassad",
                kind="transparens", rationale=tr.reason,
                signals={"genererande_signaler": tr.signals},
            )

    # Bias (rättvisa): flagga beslutsstödjande app utan bias-bedömning.
    br = bias.check_project(content, project_id)
    if not br.ok:
        pid = project_id or "(ej kopplat)"
        if not any(r.get("project_id") == pid and r.get("kind") == "bias"
                   for r in reviews.list_reviews("pending")):
            klass = classification.extract_classification(content)
            reviews.create_review(
                project_id=pid, klass=klass.value if klass else "ej klassad",
                kind="bias", rationale=br.reason, signals=br.signals,
            )

    review = await eneo.review_project_md(content)
    allowed, reasons = True, []
    if review.reviewed and review.verdict == "fail":
        allowed = False
        reasons.append(f"Eneo underkände: {review.feedback}")
    if settings.require_eneo_review and review.verdict != "pass":
        allowed = False
        reasons.append("Eneo-granskning krävs men gav inte 'pass'.")
    if tr.enforce and not tr.ok:
        allowed = False
        reasons.append(tr.reason)
    if br.enforce and not br.ok:
        allowed = False
        reasons.append(br.reason)

    return {
        "allowed": allowed,
        "structure_ok": True,
        "eneo_reviewed": review.reviewed,
        "eneo_verdict": review.verdict,
        "eneo_feedback": review.feedback,
        "transparency": tr.as_dict(),
        "bias": br.as_dict(),
        "reasons": reasons,
    }


@mcp.tool()
async def get_bias_checklist() -> dict:
    """Hämta checklistan för bias-bedömning. Anropa när du bygger en app som
    fattar/stödjer beslut om människor (urval, prioritering, poängsättning, betyg).
    Besvara frågorna och spara med record_bias_assessment."""
    return {"checklist": bias.checklist()}


@mcp.tool()
async def record_bias_assessment(
    project_id: str, answers: dict, verdict: str = "ok", by: str = ""
) -> dict:
    """Spara en bias-bedömning för ett projekt (svar på checklistan). verdict:
    'ok' eller 'atgard' (kräver åtgärd). Bedömningen syns sedan i AI-registret."""
    return {"ok": True, "assessment": bias.record_assessment(project_id, answers, verdict, by)}


@mcp.tool()
async def get_sustainability_summary(project_id: str) -> dict:
    """Hämta skattad resurs-/energiåtgång (Wh) för ett projekt — för att vägleda
    mot resurssnålare lösningar."""
    return sustainability.summary(project_id)


@mcp.tool()
async def get_transparency_guidance() -> dict:
    """Hämta FormA(I):s transparensstandard + en färdig kodsnutt som byggda appar
    ska inkludera, så att AI-genererat innehåll och bilder märks (AI Act art. 50).
    Anropa detta när du bygger en app som genererar text eller bilder, och lägg
    en 'Transparens:'-rad i project.md som beskriver märkningen."""
    return transparency.guidance()


@mcp.tool()
async def generate_image(prompt: str, size: str = "1024x1024", n: int = 1) -> dict:
    """Skapa en bild från prompten via gatewayen. Kör innehållssäkerhet först."""
    s = await safety.check_image_prompt(prompt)
    if not s.allowed:
        return {"ok": False, "blocked": True, "reason": s.reason}
    try:
        # MCP-vägen har ingen inloggad användare i kedjan → egen bucket i spend-loggen.
        result = await gateway.generate_image(prompt, size=size, n=n, user_email=llm_user.MCP)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    # Transparensmärkning: bilderna märks automatiskt (etikett + metadata).
    marked = transparency.mark_image_payload(result)
    return {
        "ok": True,
        "data": marked.get("data", []),
        "ai_generated": True,
        "disclosure": marked["disclosure"],
        "marked_images": marked["marked_images"],
    }


# --- Behovsregister + matchning (omvärldsbevakning / agentiska flöden) -------


@mcp.tool()
async def list_needs(status: str | None = None, q: str | None = None) -> list[dict]:
    """Lista organisationens behov/utmaningar (behovsregistret) som ett flöde kan matcha
    signaler/utlysningar mot. Filtrera på status (aktiv/parkerad/loest) eller fritext."""
    return needs.list_needs(status, q)


@mcp.tool()
async def add_need(titel: str, beskrivning: str = "", omrade: str = "",
                   agare: str = "", nyckelord: list[str] | None = None) -> dict:
    """Lägg till ett behov i behovsregistret (titel krävs). Används för att föda
    matchningen mot inkommande signaler/utlysningar."""
    return needs.add(titel, beskrivning, omrade, agare, nyckelord)


@mcp.tool()
async def match_against_portfolio(text: str, sources: list[str] | None = None,
                                  top_k: int = 5) -> dict:
    """Matcha en signal (trend/nyhet/utlysning) mot behovsregistret och de byggda
    apparna (portföljen i AI-registret). Returnerar rankade träffar med motivering
    (vilka termer matchade + poäng) — transparent för granskning. Detta är kärn-
    verktyget i omvärldsbevaknings-/utlysningsspåret som n8n anropar."""
    return match.match(text, sources, top_k)


# --- Omvärldsbevakningen (Fas 2) ---------------------------------------------
# BARA LÄSVERKTYG. En MCP-anropare bär ingen användaridentitet, och en bevakning har en
# ägare — att skapa eller ändra bevakningar görs därför i chatten (med bekräftelseknapp)
# eller på skapa.formai.example/bevakning, aldrig här. Taket för snabbrapporten delas av alla
# MCP-anropare (etiketten formai-mcp), eftersom det inte finns någon person att räkna per.


@mcp.tool()
async def omvarld_snabbrapport(amne: str, dagar: int = 30) -> dict:
    """Skriv en kort lägesbild om ett ämne ur färska nyheter (Google News, svenska och
    engelska), med numrerade källor. Öppen data: ämnet får inte innehålla personuppgifter.
    dagar: 7, 14, 30 eller 90. Tak: 6 rapporter per timme för alla MCP-anropare tillsammans."""
    import asyncio

    from . import bevakning_tjanst
    try:
        bevakning_tjanst.krav_tak(llm_user.MCP, "snabbrapport")
        return await asyncio.to_thread(bevakning_tjanst.snabbrapport, amne, dagar)
    except (bevakning_tjanst.Nekad, ValueError, RuntimeError) as e:
        return {"ok": False, "reason": str(e)}


@mcp.tool()
async def omvarld_kallkatalog() -> list[dict]:
    """Lista de kontrollerade källor (RSS) som omvärldsbevakningen kan använda, med ämne."""
    from . import bevakning_tjanst
    return [{"id": k["id"], "namn": k["namn"], "amne": k.get("amne", ""), "url": k["url"]}
            for k in bevakning_tjanst.katalog()]


if __name__ == "__main__":
    # Kör MCP fristående över SSE om du inte monterar det i FastAPI (se main.py).
    mcp.run(transport="sse")
