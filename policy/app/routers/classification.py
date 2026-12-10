"""Klassnings-endpoints (F-11/F-12): policy, beslut, guard-model, auto-klassning,
serverside-enforcement, samt DS-Admin-sidan för att redigera reglerna.

OBS ordning: de specifika GET-routerna (/status, /config) MÅSTE ligga före
param-routen /classification/{project_id}, annars fångar den t.ex. /config."""
from __future__ import annotations

from fastapi import APIRouter, Header
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from .. import classification, project_md, redlines, reviews
from .._common import _FORBIDDEN_HTML, _current_user, _require_data_admin
from ..classification_admin import CLASSIFICATION_HTML
from ..config import settings
from ..dataadmins import is_data_admin

router = APIRouter()


@router.get("/classification/policy")
async def classification_policy() -> dict:
    """Returnera gällande klassning -> modell-regler (F-12)."""
    return classification.load_policy()


class ClassReq(BaseModel):
    klass: str | None = None


@router.post("/classification/decide")
async def classification_decide(body: ClassReq) -> dict:
    """Vilka modeller tillåts för en given dataklass?"""
    d = classification.decide_model(body.klass)
    return {
        "klass": d.klass.value if d.klass else None,
        "allowed_models": d.allowed_models,
        "default_model": d.default_model,
        "reason": d.reason,
    }


def hoj_appens_klass(project_id: str, text: str) -> str | None:
    """Höj appens SPARADE klass när en byggprompt innehåller faktiska personuppgifter
    eller känsliga uppgifter (kodgenomgången 2026-11-21, K-2). Sänker aldrig.

    Varför: ett bygge klassar bara den NYA frågan. En prompt med personuppgifter tvingades
    lokalt — men appens klass i project.md förblev 'öppen'/'intern', och NÄSTA ändring
    ("gör knappen blå") fick gå till molnet med historiken, och med appens kod där den
    lokala modellen kan ha byggt in uppgifterna. Nu blir klassen kvar.

    Bara HÅRDA träffar (samma regel som iterationsklass): ämnesord som "personuppgifter"
    i en app OM dataskydd höjer ingenting — annars kommer felet från 2026-09-25 tillbaka.
    Publiceringen (classify-app) sänker aldrig en personuppgift/känslig-klass (golvet
    2026-11-02), så höjningen står sig. Returnerar den nya klassen, eller None.

    BARA INTERNA ANROP (endpointen anropar bara utan identitetsheader): /classification nås också
    utifrån av inloggade, och en höjning gör en publik app icke-publik. Utifrån sätter
    Traefik alltid X-Auth-Request-Email (sso-headers); app-sandbox anropar utan den.
    """
    if not project_id:
        return None
    harda = classification.harda_traffar(text or "")
    if not harda:
        return None
    ny = (classification.DataClass.SENSITIVE if any(h.startswith("känsligt") for h in harda)
          else classification.DataClass.PERSONAL)
    try:
        project_md.ensure_project_md(project_id)
        content = project_md.read_project_md(project_id) or ""
        nu = classification.extract_classification(content)
        hojd = classification.strangast(ny, nu)
        if not content or hojd is None or hojd == nu:
            return None
        project_md.write_project_md(project_id, classification.set_classification(content, hojd))
    except Exception as e:  # noqa: BLE001 — modellvalet nedan är redan lokalt; logga och gå vidare
        print(f"[classification] kunde inte höja klassen för {project_id}: {type(e).__name__}", flush=True)
        return None
    print(f"[classification] {project_id}: klassen höjd {nu.value if nu else '-'} → {hojd.value} "
          f"({', '.join(harda)[:120]})", flush=True)
    return hojd.value


class GuardReq(BaseModel):
    description: str = ""
    requested_model: str = ""
    requested_class: str | None = None   # Skapa öppen lane: användarens opt-in ("öppen")
    etiketter: list = []                 # Purview-etiketter på bilagorna (ett golv när aktiverat)
    project_id: str = ""                 # K-2: appen vars klass höjs vid faktiska uppgifter


@router.post("/classification/guard-model")
async def guard_model(body: GuardReq,
                      x_auth_request_email: str | None = Header(default=None)) -> dict:
    """A1 steg 2 backstop (M2M, ingen auth — internt nät). Klassar byggbeskrivningen och
    tvingar ner modellen till klassens förvalda modell så snart den begärda inte är tillåten
    för klassen. Skriver inget. requested_class ("öppen") = användarens lane-val; hedras BARA
    om inga person-/känslig-signaler finns (auto_classify bouncar annars tillbaka). Svaret bär
    'klass' så anroparen kan välja öppen-lane-prompt.

    Grinden gäller ALLA klasser, inte bara personuppgift/känslig: klassning.yaml begränsar även
    'intern' (ingen frontier — USA-infra), och den regeln verkställdes tidigare inte här utan
    bara i UI:t. En begärd modell som inte står i klassens tillåtna_modeller byts därför alltid
    ned till klassens förvalda modell (fail-closed).
    """
    klass = classification.auto_classify(body.description or "", body.requested_class).klass
    # Etiketten är ett golv: None så länge etiketterna inte är aktiverade (fas 1).
    etikett_klass, _ = classification.etikettklass(body.etiketter)
    klass = classification.strangast(klass, etikett_klass) or klass
    hojd = (None if x_auth_request_email   # utifrån → aldrig skrivande (se hoj_appens_klass)
            else hoj_appens_klass(body.project_id, body.description or ""))
    requested = (body.requested_model or "").strip()
    decision = classification.decide_model(klass)
    if requested and requested in decision.allowed_models:
        return {"klass": klass.value if klass else None,
                "effective_model": requested, "changed": False,
                "allowed_models": decision.allowed_models,
                "etikett_klass": etikett_klass.value if etikett_klass else None,
                "app_klass_hojd": hojd}
    safe = decision.default_model
    return {"klass": klass.value if klass else None, "effective_model": safe,
            "changed": requested != safe, "allowed_models": decision.allowed_models,
            "reason": decision.reason,
            "etikett_klass": etikett_klass.value if etikett_klass else None,
            "app_klass_hojd": hojd}


class IterationReq(BaseModel):
    app_klass: str | None = None     # appens klass ur project.md
    text: str = ""                   # ENDAST den nya ändringen, inte historiken
    requested_model: str = ""
    etiketter: list = []             # Purview-etiketter på ändringens bilagor
    project_id: str = ""             # K-2: appen vars klass höjs vid faktiska uppgifter


@router.post("/classification/iteration")
async def classification_iteration(body: IterationReq,
                                   x_auth_request_email: str | None = Header(default=None)) -> dict:
    """Vilken modell gäller för en ÄNDRING i en app som redan har en klass?

    Skiljer sig från /classification/guard-model på en punkt som visade sig avgörande i
    drift: ämnesord i ändringen ("personuppgifter", "DPIA") flyttar ingenting. Appens
    egen klass väger tyngre — men bara tills ändringen innehåller något som ser ut som
    FAKTISKA uppgifter (personnummer, e-postadress) eller känsliga uppgifter.

    Varför: en app som ÄR en presentation om dataskydd klassades om vid varje ändring,
    nedgraderades till lokal modell, rymdes inte i dess fönster — och skrevs om av en
    modell som inte kunde se den. Att skriva om personuppgifter är inte att hantera dem.
    """
    besked = classification.iterationsklass(body.app_klass, body.text or "")
    etikett_klass, _ = classification.etikettklass(body.etiketter)
    if etikett_klass:
        hojd = classification.strangast(besked["klass"], etikett_klass)
        if hojd and hojd.value != besked["klass"]:
            besked = {**besked, "klass": hojd.value,
                      "orsak": besked["orsak"] + f" En bilaga har en etikett som kräver {hojd.value}."}
    hojd = (None if x_auth_request_email   # utifrån → aldrig skrivande (se hoj_appens_klass)
            else hoj_appens_klass(body.project_id, body.text or ""))
    beslut = classification.decide_model(besked["klass"])
    begard = (body.requested_model or "").strip()
    effektiv = begard if begard and begard in beslut.allowed_models else beslut.default_model
    return {
        "app_klass_hojd": hojd,
        "etikett_klass": etikett_klass.value if etikett_klass else None,
        "klass": besked["klass"],
        "effective_model": effektiv,
        "changed": bool(begard) and effektiv != begard,
        "allowed_models": beslut.allowed_models,
        "orsak": besked["orsak"],
        "harda_traffar": besked["harda"],
        "amnesord": besked["amnesord"],
    }


class EtiketterReq(BaseModel):
    project_id: str
    etiketter: list = []


@router.post("/classification/etiketter")
async def classification_etiketter(body: EtiketterReq) -> dict:
    """Registrera Purview-etiketterna på ett byggs bilagor (M2M från app-sandbox).

    Fas 1 (etiketter.aktiv = false): raden skrivs i project.md med tillägget "påverkar
    inte klassen ännu" — ingen klass ändras, ingen granskning skapas. Det ger en bild av
    när etiketterna börjar dyka upp och vilka som förekommer, underlag till dataskydds
    beslut om kopplingen. Aktiverat: okända etiketter och etiketter från andra
    organisationer hamnar dessutom på granskningssidan.
    """
    etiketter = classification.rensa_etiketter(body.etiketter)
    if not etiketter:
        return {"ok": True, "antal": 0, "aktiv": classification.etiketter_aktiva()}
    # Underlag till dataskydd: vilka etiketter förekommer? Räknas även när de är avstängda.
    classification.registrera_observation(etiketter)
    aktiv = classification.etiketter_aktiva()
    klass, skal = classification.etikettklass(etiketter)
    project_md.ensure_project_md(body.project_id)
    content = project_md.read_project_md(body.project_id) or ""
    written = False
    if content:
        ny = classification.set_etiketter(content, classification.etikettrader(etiketter, aktiv))
        if aktiv:
            # Golvet ska stå i project.md, så att senare ändringar ärver det via appens
            # klass. Avstängt är klass None och inget höjs.
            ny = classification.hoj_dataklass(ny, klass)
        if ny != content:
            project_md.write_project_md(body.project_id, ny)
            written = True
    review_id = None
    if aktiv and skal:
        rec = reviews.create_review(
            project_id=body.project_id,
            klass=(klass.value if klass else ""),
            kind="etikett",
            rationale="; ".join(skal),
            signals={"etiketter": [e["namn"] or e["id"] for e in etiketter]},
        )
        review_id = rec["id"]
    return {"ok": True, "antal": len(etiketter), "aktiv": aktiv,
            "klass": klass.value if klass else None, "skal": skal,
            "project_md_written": written, "review_id": review_id}


# --- Förhandsvisning i promptrutan ------------------------------------------
#
# Användaren ska se vilken klassning texten får, och varför, INNAN hen trycker
# skicka — inte först efteråt. Klassningen har alltid styrt vad som händer; det
# som saknades var att den syntes i tid för att gå att påverka.
#
# Endpointen är AVSIKTLIGT biverkningsfri: den klassar, men loggar ingen
# röd linje-träff, skapar ingen granskningspost och skriver inte project.md.
# Den anropas medan användaren skriver — hade den haft biverkningar av
# /classification/auto hade varje tangenttryck fyllt granskningskön.
#
# Den räknar inte heller ut något eget: bygg-vägen går via samma auto_classify +
# decide_model som guard-model, chatt-vägen via chatt.valj_modell. Att duplicera
# reglerna här hade gjort förhandsvisningen till en gissning som kan gå isär med
# verkligheten — och en klassningsvisning som ljuger är värre än ingen alls.


class ForhandsReq(BaseModel):
    text: str = ""
    oppet_lage: bool = False             # lane-valet: öppen (Skapa) vs säker
    lage: str = "bygg"                   # "bygg" | "chatt" | "bild"
    historik: list[dict] = []            # chatt: tidigare meddelanden (klassas också, K-1)


def _ar_lokal_modell(modell: str) -> bool:
    """Är modellen den som körs på organisationens egen server?

    Läses ur policyn, aldrig ur modellnamnet: klassen 'känslig' får per definition
    bara den lokala modellen, så dess förval ÄR den lokala. (Namn ljuger — se
    formai-cloud, som trots namnet ligger på OpenAI/USA.)
    """
    return bool(modell) and modell == classification.decide_model(
        classification.DataClass.SENSITIVE).default_model


@router.post("/classification/forhandsvisning")
async def classification_forhandsvisning(body: ForhandsReq) -> dict:
    """Vad kommer den här texten att klassas som, och vilken AI svarar då?

    Biverkningsfri — se modulkommentaren ovan. Tom text ger `klass: null` så att
    gränssnittet kan låta bli att visa något alls innan man börjat skriva.
    """
    text = (body.text or "").strip()
    if not text:
        return {"klass": None}

    # Röda linjer först: en förbjuden användning ska synas innan man trycker skicka,
    # inte efter. check() är ren — log_hit() anropas medvetet INTE här.
    rl = redlines.check(text)
    if rl.blocked:
        return {
            "klass": None,
            "blockerad": True,
            "orsak": rl.reason or "Beskrivningen rör en användning som inte är tillåten.",
        }

    if body.lage == "bild":
        # Bildgenerering har INGEN lokal motsvarighet: settings.image_model är en
        # molnmodell, och gateway.py maskar därför PII på vägen ut. Husets regel är
        # att persondata bara får mötas av den lokala modellen — när det inte finns
        # någon lokal väg blir svaret nej, inte "moln ändå". Att i stället tyst
        # nedgradera vore att lova något vi inte kan hålla.
        r = classification.auto_classify(text, None)
        if r.klass in (classification.DataClass.PERSONAL, classification.DataClass.SENSITIVE):
            return {
                "klass": r.klass.value,
                "blockerad": True,
                "orsak": "Bilder skapas alltid av en molnmodell — beskriv därför inga "
                         "personuppgifter. " + (r.rationale or ""),
            }
        return {
            "klass": r.klass.value if r.klass else None,
            "modell": settings.image_model,
            "lokal": False,
            "tvingad": False,
            "orsak": r.rationale,
            "blockerad": False,
        }

    if body.lage == "chatt":
        # Exakt samma funktion som svarar i drift → förhandsvisningen kan inte gå isär.
        from .. import chatt
        val = chatt.valj_modell(text, bool(body.oppet_lage), body.historik)
        return {
            "klass": val["klass"],
            "modell": val["modell"],
            "lokal": _ar_lokal_modell(val["modell"]),
            "tvingad": bool(val["tvingad_lokal"]),
            "orsak": val["orsak"],
            "blockerad": False,
        }

    # Bygg: samma väg som guard-model. Lane-valet "öppen" hedras bara om
    # auto_classify inte hittar person-/känslig-signaler — annars bouncar den tillbaka.
    onskad_klass = "öppen" if body.oppet_lage else None
    r = classification.auto_classify(text, onskad_klass)
    d = classification.decide_model(r.klass)
    tvingad = bool(body.oppet_lage) and r.klass != classification.DataClass.OPEN
    # Testdata (2026-11-06): kan "Bygg med testdata" flytta bygget till öppna läget? Bara om
    # klassen beror på ORD — inga faktiska uppgifter, inga tabeller med signalord. Annars hjälper
    # det inte, och då ska knappen inte lova något.
    _ord, _f, testdata, beskr = classification._ordunderlag(text)
    hjalper = False
    if r.klass in (classification.DataClass.PERSONAL, classification.DataClass.SENSITIVE) and not testdata:
        hjalper = classification.auto_classify(
            beskr.rstrip() + " " + classification.TESTDATA_MENING + text[len(beskr):],
            onskad_klass).klass not in (classification.DataClass.PERSONAL, classification.DataClass.SENSITIVE)
    return {
        "klass": r.klass.value if r.klass else None,
        "modell": d.default_model,
        "lokal": _ar_lokal_modell(d.default_model),
        "tvingad": tvingad,
        "orsak": r.rationale,
        "blockerad": False,
        "faktiska": r.signals.get("faktiska", []),
        "testdata": testdata,
        "testdata_hjalper": hjalper,
        "testdata_mening": classification.TESTDATA_MENING,
    }


# DS-Admin-routes med SPECIFIKA paths måste registreras FÖRE param-routen
# /classification/{project_id} nedan, annars fångar den t.ex. /classification/config.
@router.get("/classification/status")
async def classification_status(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Identitet + DS-Admin-flagga (för att visa länken i bolt-headern)."""
    user = _current_user(cf_access_authenticated_user_email, x_auth_request_email)
    return {"user": user, "is_data_admin": is_data_admin(user)}


@router.get("/classification/config")
async def classification_config_get(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return classification.effective_policy()


@router.get("/classification/etiketter/observerade")
async def classification_etiketter_observerade(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    """Vilka Purview-etiketter har dykt upp på bilagor? Underlag för kopplingen (DS-Admin)."""
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return {"etiketter": classification.observerade_etiketter()}


@router.get("/classification/{project_id}")
async def classification_for_project(project_id: str) -> dict:
    """Läs projektets project.md och avgör tillåtna modeller utifrån dess klassning."""
    content = project_md.read_project_md(project_id)
    if content is None:
        return {"found": False, "reason": "Ingen project.md finns."}
    klass = classification.extract_classification(content)
    d = classification.decide_model(klass)
    return {
        "found": True,
        "klass": d.klass.value if d.klass else None,
        "allowed_models": d.allowed_models,
        "default_model": d.default_model,
        "reason": d.reason,
    }


# --- Auto-klassning + granskning (F-11) --------------------------------------


class AutoReq(BaseModel):
    description: str
    project_id: str | None = None
    template_class: str | None = None
    collects_data: bool | None = None


@router.post("/classification/auto")
async def classification_auto(body: AutoReq) -> dict:
    """AI:n anropar denna med en app-beskrivning. Vi auto-klassar (F-11), flaggar
    för granskning vid behov och skriver klassen till project.md. Användaren
    klassar aldrig manuellt — se Kravspec 3.2.1."""
    # Röda linjer först (Digital Ethics): en förbjuden användning ska aldrig byggas.
    rl = redlines.check(body.description)
    if rl.hits:
        redlines.log_hit(body.project_id, rl, context="auto-classify")
    if rl.blocked:
        return {"blocked_by_redlines": True, "redlines": rl.as_dict(), "reason": rl.reason}
    r = classification.auto_classify(body.description, body.template_class, body.collects_data)
    d = classification.decide_model(r.klass)
    review_id = None
    if r.needs_review:
        rec = reviews.create_review(
            project_id=body.project_id or "(ej kopplat)",
            klass=r.klass.value,
            kind="bekräftelse" if r.needs_confirmation else "klassning",
            rationale=r.rationale,
            signals=r.signals,
        )
        review_id = rec["id"]
    written = False
    if body.project_id:
        content = project_md.read_project_md(body.project_id)
        if content:
            project_md.write_project_md(
                body.project_id, classification.set_classification(content, r.klass)
            )
            written = True
    return {
        **r.as_dict(),
        "allowed_models": d.allowed_models,
        "default_model": d.default_model,
        "review_id": review_id,
        "project_md_written": written,
    }


class ClassifyAppReq(BaseModel):
    project_id: str
    title: str = ""
    description: str = ""
    summary: str = ""        # bolts bygg-summary el. server-genererad → '## Översikt'
    requested_class: str | None = None   # Skapa öppen lane: hedras bara om inga PII-signaler
    # Importerad kod: personfälten som app-sandbox hittade i källkoden (kallsignaler.py).
    kallkod_falt: list[str] = []


# Fälten app-sandbox får rapportera (kallsignaler.KATEGORIER). Allt annat ignoreras, så
# fältet kan inte användas för att skriva in fri text i rationalen.
KALLKOD_FALT = ("personnummer", "namn", "e-post", "telefon", "hemadress", "födelsedatum")


@router.post("/classification/classify-app")
async def classify_app(body: ClassifyAppReq) -> dict:
    """Serverside-enforcement (Option 1): säkra project.md, auto-klassa från
    beskrivningen, skriv Dataklass + skapa ev. granskning. Anropas av app-sandbox
    EFTER publicering (maskin-till-maskin). Skillnad mot /classification/auto:
    ensure_project_md först → funkar även på första publiceringen. Idempotent
    (ersätter Dataklass-raden vid ombygge)."""
    project_md.ensure_project_md(body.project_id, body.title)
    desc = (body.description or "").strip()
    rl = redlines.check(desc)
    if rl.hits:
        redlines.log_hit(body.project_id, rl, context="publish-classify")
    # requested_class ('öppen') hedras bara om inga person-/känslig-signaler (asymmetriska
    # regeln i auto_classify bouncar annars tillbaka till personuppgift/känslig).
    content = project_md.read_project_md(body.project_id) or ""
    # TESTDATA (2026-11-06): en app byggd med "Bygg med testdata" bär raden i project.md. Ett
    # senare bygge skickar bara appens namn — utan raden klassades "Elevfrånvaro" om till
    # personuppgift och nästa ändring gick lokalt. Raden sätts bara av ett bygge vars
    # beskrivning sa testdata; den tas aldrig bort av ett bygge (bara av en människa).
    if classification.ar_testdata(desc):
        if content and not classification.ar_testdata_app(content):
            content = classification.markera_testdata(content)
    elif content and classification.ar_testdata_app(content):
        desc = f"{desc}. {classification.TESTDATA_MENING}"
    r = classification.auto_classify(desc, body.requested_class)
    # KÄLLKODSGOLV (LOGG #227): en importerad app har ingen prompt, bara ett namn. Har koden
    # fält för personuppgifter (namn, e-post, personnummer …) hanterar appen personuppgifter,
    # vad namnet än säger. Golvet hänger inte på signalorden i klassning.yaml: en DS-Admin som
    # tar bort "namn" ur listan ska inte kunna öppna en app med ett namnfält.
    falt = [f for f in dict.fromkeys(body.kallkod_falt or []) if f in KALLKOD_FALT]
    if falt:
        r.signals = {**r.signals, "kallkod": falt}
        hojd = classification.strangast(r.klass, classification.DataClass.PERSONAL)
        if hojd and hojd != r.klass:
            r.rationale += (f" Den importerade källkoden har fält för {', '.join(falt)}, och appen "
                            f"klassas därför minst '{hojd.value}'.")
            r.klass = hojd
            r.needs_review = True
            # Samma som när beskrivningen själv har personsignaler: ett lås, ingen fråga.
            r.needs_confirmation = False
            r.confirmation_question = None
    # ETIKETTGOLV: beskrivningen vet inget om bilagorna. Har en etikett redan höjt appen
    # (raden "… → personuppgift" i project.md) får publiceringen inte sänka den igen.
    # Bara när etiketterna är aktiverade — avstängt ger raderna inget golv.
    if content and classification.etiketter_aktiva():
        golv = classification.etikettgolv_ur_md(content)
        hojd = classification.strangast(r.klass, golv)
        if hojd and hojd != r.klass:
            r.rationale += f" En bilaga har en känslighetsetikett som kräver minst '{hojd.value}'."
            r.klass = hojd
    # KLASSGOLV (2026-11-02): en app klassad personuppgift eller känslig får inte sänkas av
    # ett ombygge. Forma-ui skickar bara appens NAMN som beskrivning, så utan golvet blev en
    # sådan app "öppen" vid nästa bygge om namnet saknade signalord, och nästa ändring fick
    # gå till moln. Att sänka klassen kräver ett mänskligt beslut, aldrig ett bygge.
    nuvarande = classification.extract_classification(content) if content else None
    if nuvarande in (classification.DataClass.PERSONAL, classification.DataClass.SENSITIVE):
        hojd = classification.strangast(r.klass, nuvarande)
        if hojd and hojd != r.klass:
            r.rationale += f" Appen är sedan tidigare klassad '{hojd.value}', och ett bygge sänker inte klassen."
            r.klass = hojd
    written = False
    if content:
        project_md.write_project_md(
            body.project_id, classification.set_classification(content, r.klass))
        written = True
    # '## Översikt' (auto): bolts summary el. server-genererad. Best-effort, rör
    # aldrig Datahantering/Dataklass.
    overview_written = False
    if body.summary and body.summary.strip():
        try:
            overview_written = bool(project_md.upsert_overview(body.project_id, body.summary))
        except Exception:  # noqa: BLE001
            overview_written = False
    # Tom beskrivning -> ingen signal att lita på: flagga för granskning (fail-closed).
    force_review = not desc
    review_id = None
    if r.needs_review or force_review:
        rec = reviews.create_review(
            project_id=body.project_id,
            klass=r.klass.value,
            kind="bekräftelse" if r.needs_confirmation else "klassning",
            rationale=(r.rationale if desc else
                       "Ingen beskrivning vid publicering — klassningen bör granskas manuellt."),
            signals=r.signals,
        )
        review_id = rec["id"]
    return {"ok": True, "project_md_written": written, "overview_written": overview_written,
            "review_id": review_id, **r.as_dict()}


# --- DS-Admin: redigera klassningsreglerna (signalord, modeller, default-klass) ---


class ClassConfigBody(BaseModel):
    standard_klass: str | None = None
    standard_modell: str | None = None
    klasser: dict | None = None
    signaler: dict | None = None
    etiketter: dict | None = None     # Purview-kopplingen (validate_override granskar den)


class PreviewBody(BaseModel):
    description: str = ""


@router.get("/classification", response_class=HTMLResponse)
async def classification_page(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> Response:
    """DS-Admin-sida för klassningsreglerna. Endast DS-Admins/admins."""
    if not is_data_admin(_current_user(cf_access_authenticated_user_email, x_auth_request_email)):
        return HTMLResponse(content=_FORBIDDEN_HTML, status_code=403)
    from ..welcome import with_nav
    return HTMLResponse(content=with_nav(CLASSIFICATION_HTML, "", _current_user(cf_access_authenticated_user_email, x_auth_request_email)))


@router.put("/classification/config")
async def classification_config_put(
    body: ClassConfigBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    data: dict = {}
    for k in ("standard_klass", "standard_modell", "klasser", "signaler", "etiketter"):
        v = getattr(body, k)
        if v is not None:
            data[k] = v
    return classification.save_override(data, _current_user(cf_access_authenticated_user_email, x_auth_request_email))


@router.delete("/classification/config")
async def classification_config_reset(
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return classification.clear_override()


@router.post("/classification/preview")
async def classification_preview_ep(
    body: PreviewBody,
    cf_access_authenticated_user_email: str | None = Header(default=None),
    x_auth_request_email: str | None = Header(default=None),
) -> dict:
    _require_data_admin(cf_access_authenticated_user_email, x_auth_request_email)
    return classification.preview(body.description)
