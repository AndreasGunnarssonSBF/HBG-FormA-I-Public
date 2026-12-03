"""Trafikljus för en apps dataklass — och, viktigare, VARFÖR den blev den klassen.

Beställarbeslut 2026-09-09: varje app ska visa grön/gul/röd i Mina appar och i det
fulla appregistret, med en förklarande text.

Mappningen följer PILOTGUIDEN sedan 2026-11-12 ("Vibecoding-plattformens pilotguide",
samma skala som utbildningens kapitel 3):

    öppen         → grön   (öppen eller intern information utan personuppgifter)
    intern        → grön
    personuppgift → gul    (efter bedömning: DPIA, informationssäkerhet, godkännande)
    känslig       → röd    (får inte hanteras i piloten)

Förut (2026-09-09) var intern gul och personuppgift röd. Då visades en vanlig
kontaktlista som RÖD i Mina appar, medan utbildningen lär ut att röd betyder "stopp,
byggs inte". Samma färg fick inte betyda två saker. Ändra den här tabellen och
KLASS_FARG i forma-ui/src/lib/api.ts tillsammans.

Färgen säger vad guiden kräver av uppgifterna, inte vilken modell som byggde appen:
intern information är grön men byggs fortfarande med den lokala modellen (beslut
2026-08-31). Därför står miljön i ett eget märke bredvid.

⚠️ Blanda inte ihop det här ljuset med `apps_overview._risknivå()`. Det finns redan
ett trafikljus i registret, men det beskriver **driftstatus** (är appen byggd,
klassad, granskad?). Det här beskriver **vad appen hanterar för slags uppgifter**.
En app kan vara grön i drift och röd i data — den är byggd, publicerad och utan
anmärkningar, och hanterar personnummer. Två frågor, två ljus.

**Varför-texten räknas fram, den lagras inte.** `auto_classify()` producerar en
rationale vid byggtillfället ("Signaler om personuppgifter (namn, e-post) → …"),
men den skrivs aldrig till project.md — bara klassen gör det. Att räkna om den ur
appens syfte har två fördelar: ingen migrering av gamla appar, och texten följer
med när nyckelordslistan ändras. Priset är att en app vars klass en
dataskyddsadmin ÄNDRAT manuellt får en automatik-motivering som inte stämmer —
därför jämför vi alltid med den automatiska klassen och säger ifrån när de skiljer sig.
"""
from __future__ import annotations

from .classification import auto_classify

# klass -> (färg, etikett, vad det innebär i klarspråk)
KLASSER: dict[str, tuple[str, str, str]] = {
    "öppen": (
        "grön",
        "Öppen information",
        "Får spridas fritt. Appen kan byggas och köras med molnmodell.",
    ),
    "intern": (
        "grön",
        "Intern information",
        "Information inom organisationen utan personuppgifter. Byggs med organisationens egen AI "
        "på organisationens egen server i Sverige — inget innehåll skickas till en molntjänst.",
    ),
    "personuppgift": (
        "gul",
        "Personuppgifter",
        "Appen hanterar uppgifter om enskilda personer och byggs i den säkra miljön, "
        "med lokal modell och aldrig moln. Testa fritt med fiktiv data. Innan riktiga "
        "personuppgifter används krävs rättslig grund, DPIA, informationssäkerhets"
        "bedömning och godkännande.",
    ),
    "känslig": (
        "röd",
        "Känsliga personuppgifter",
        "Hälsa, etnicitet, facklig tillhörighet, brott, sekretess eller liknande. "
        "Sådana uppgifter får inte hanteras i FormA(I) under piloten, inte ens efter "
        "en DPIA. Använd bara fiktiv data.",
    ),
}

OKAND = (
    "grå",
    "Ej klassad",
    "Klassningen har inte satts än. Tills den är satt behandlas appen som "
    "intern — endast lokal modell.",
)


def farg(klass: str | None) -> str:
    """Bara färgen. Okänd/tom klass ger 'grå' — inte grön. Ett osatt värde är
    inte ett godkännande."""
    return KLASSER.get((klass or "").strip().lower(), OKAND)[0]


def bedom(klass: str | None, syfte: str | None = None) -> dict:
    """Färg, etikett, innebörd och motivering för en apps dataklass.

    `syfte` är appens beskrivning ur project.md. Utan den kan vi bara säga VAD
    klassen är, inte varför — och då säger vi det, i stället för att hitta på.
    """
    nyckel = (klass or "").strip().lower()
    f, etikett, innebord = KLASSER.get(nyckel, OKAND)

    ut = {
        "klass": nyckel or "ej klassad",
        "farg": f,
        "etikett": etikett,
        "innebord": innebord,
        "motivering": "",
        "signaler": [],
        "overstyrd": False,
    }

    text = (syfte or "").strip()
    if not text:
        ut["motivering"] = (
            "Appens beskrivning saknas i project.md, så det går inte att visa vilka "
            "ord som styrde klassningen."
        )
        return ut

    auto = auto_classify(text)
    ut["signaler"] = sorted(
        {ord_ for lista in auto.signals.values() for ord_ in (lista or [])}
    )

    # Flagga BARA när automatiken är strängare än den satta klassen. Att den
    # föreslår 'intern' för en app som står som 'öppen' är inte en överstyrning —
    # 'intern' är standardklassen när inga signaler hittas, så nästan varje öppen
    # app hade annars fått en varning som betyder ingenting. Det som är värt att
    # säga ifrån om är motsatsen: beskrivningen innehåller signaler som skulle ha
    # gett en HÅRDARE klass än den som står.
    hittade_signaler = bool(auto.signals.get("personal") or auto.signals.get("sensitive"))
    if nyckel and hittade_signaler and _strang(auto.klass.value) > _strang(nyckel):
        ut["overstyrd"] = True
        ut["motivering"] = (
            f"Klassen är satt till '{nyckel}', men beskrivningen innehåller signaler "
            f"som normalt ger '{auto.klass.value}': {auto.rationale} "
            "Antingen har någon klassat om appen manuellt, eller så har beskrivningen "
            "ändrats efter klassningen. Värt en titt."
        )
        return ut

    ut["motivering"] = auto.rationale
    if nyckel and auto.klass.value != nyckel:
        ut["motivering"] += (
            f" (Klassen i project.md är '{nyckel}' — automatiken landar på "
            f"'{auto.klass.value}' när inga signaler hittas.)"
        )
    return ut


# Stränghet: högre tal = hårdare skydd. Används bara för att avgöra om
# automatiken är strängare än den satta klassen, aldrig för att sätta en klass.
_STRANGHET = {"öppen": 0, "intern": 1, "personuppgift": 2, "känslig": 3}


def _strang(klass: str | None) -> int:
    return _STRANGHET.get((klass or "").strip().lower(), 1)
