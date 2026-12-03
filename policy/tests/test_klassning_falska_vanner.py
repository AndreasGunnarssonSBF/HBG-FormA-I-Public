

# ---- 2026-09-10: "hälsa" som hälsning, inte hälsotillstånd -------------------
# Uppmätt: "En app som hälsar användaren välkommen" klassades KÄNSLIG (GDPR art. 9) —
# det hårdaste låset — för att "hälsar" innehåller "hälsa". En välkomsthälsning är
# inte en journal. Testerna nedan låser BÅDA riktningarna: hälsningen ska släppas,
# och riktig hälsodata ska fortsätta fällas.

def test_halsning_ar_inte_halsodata():
    from app.classification import auto_classify

    for text in (
        "En app som hälsar användaren välkommen och visar dagens datum.",
        "En sida med en hälsning från kommunalrådet.",
        "Ett verktyg som skriver en hälsningsfras till nya medarbetare.",
    ):
        res = auto_classify(text)
        assert res.klass.value != "känslig", f"{text!r} klassades som känslig"


def test_riktig_halsodata_falls_fortfarande():
    from app.classification import auto_classify

    for text in (
        "Ett verktyg för att följa upp elevers hälsa i skolan.",
        "En app som visar patientens diagnos.",
        "Ett register över vård och behandling.",
    ):
        res = auto_classify(text)
        assert res.klass.value == "känslig", f"{text!r} slapp igenom som {res.klass.value}"


# ---- 2026-09-10: negationer ---------------------------------------------------
# Pilotanvandarna ar tillsagda att INTE mata in personuppgifter, sa de skriver det.
# "Ett formular for att ansoka om bygglov, utan personuppgifter" klassades som
# personuppgift. Negationen ar LOKAL: den upphaver bara ordet direkt efter sig.

def test_negation_upphaver_signalordet_efter_sig():
    from app.classification import auto_classify

    for text in (
        "Ett formulär för att ansöka om bygglov, utan personuppgifter.",
        "En sida som visar statistik, inga namn eller adresser.",
        "Ett verktyg som innehåller inte personnummer.",
        "En app som samlar inte in kontaktuppgifter.",
    ):
        res = auto_classify(text)
        assert res.klass.value not in ("personuppgift", "känslig"), \
            f"{text!r} klassades som {res.klass.value}"


def test_negationen_slapper_INTE_ett_signalord_nagon_annanstans():
    """Den farliga riktningen. Ett 'utan' i en bisats får inte öppna hela texten."""
    from app.classification import auto_classify

    for text in (
        "Ett register över elever utan vårdnadshavare.",
        "En lista utan sortering som visar personnummer.",
        "En app utan inloggning som lagrar patientens diagnos.",
    ):
        res = auto_classify(text)
        assert res.klass.value in ("personuppgift", "känslig"), \
            f"{text!r} slapp igenom som {res.klass.value}"


# ---- 2026-11-22: "ska inte samla in namn eller andra personuppgifter" ----------
# Uppmätt i drift: en lekplatsapp vars beskrivning slutade med just den meningen byggdes
# som personuppgift på den lokala modellen. Utan meningen blev den öppen.

def test_negation_med_modalverb_och_eller_uppräkning():
    from app.classification import auto_classify

    for text in (
        "En app där invånare anmäler trasig utrustning på organisationens lekplatser. Man väljer "
        "lekplats i en lista eller på en karta, beskriver felet och kan bifoga ett foto. "
        "Appen ska inte samla in namn eller andra personuppgifter.",
        "Appen ska inte samla in namn eller andra personuppgifter.",
        "Appen sparar inte namn eller e-post.",
        "Verktyget ska aldrig lagra personnummer.",
        "Formuläret ska inte fråga efter namn, eller adress eller telefonnummer.",
        "Appen hanterar inte personuppgifter.",
    ):
        res = auto_classify(text)
        assert res.klass.value not in ("personuppgift", "känslig"), \
            f"{text!r} klassades som {res.klass.value}"


def test_utvidgad_negation_slapper_INTE_fel_hall():
    """Den farliga riktningen för 2026-11-22-utvidgningen."""
    from app.classification import auto_classify

    for text in (
        # "inte bara … utan även" är ingen negation
        "Appen sparar inte bara namn utan även personnummer.",
        "Formuläret ska inte bara samla in namn utan också adress.",
        # negationen gäller ett led, signalordet står i en annan sats
        "Appen ska inte samla in namn men ska spara personnummer.",
        "Appen sparar inte bilder. Den lagrar elevernas personnummer.",
        # "och" bär inte negationen vidare
        "Ett register utan vårdnadshavare och med elevernas personnummer.",
        # känsliga uppgifter fälls som förut
        "Appen ska inte spara namn men visar patientens diagnos.",
    ):
        res = auto_classify(text)
        assert res.klass.value in ("personuppgift", "känslig"), \
            f"{text!r} slapp igenom som {res.klass.value}"


# ---- 2026-09-10: e-post som KANAL, inte som uppgift ---------------------------
# En app som skulle skicka "notisutskick via e-post (SMTP)" om konferenser klassades som
# personuppgift och tvingades till lokal modell. Att skicka nagot VIA e-post sager
# ingenting om vilka uppgifter appen hanterar.

def test_epost_som_kanal_faller_inte_appen():
    from app.classification import auto_classify

    for text in (
        "Systemet ska generera ett anonymiserat notisutskick via e-post (SMTP).",
        "Appen rapporterar tillbaka per e-post när den hittat ett event.",
        "Ett e-postutskick varje måndag med veckans konferenser.",
        "Skicka mejl när ett nytt event dyker upp.",
    ):
        res = auto_classify(text)
        assert res.klass.value not in ("personuppgift", "känslig"), \
            f"{text!r} klassades som {res.klass.value}"


def test_epost_som_UPPGIFT_faller_fortfarande():
    """Den farliga riktningen. En e-postADRESS ar en personuppgift aven om ordet
    'e-post' star i samma mening som ett utskick."""
    from app.classification import auto_classify

    for text in (
        "En lista med e-postadresser till alla deltagare.",
        "Vi sparar e-post och telefonnummer för varje anmälan.",
        "Ett register med namn och e-post.",
        "Importera e-postadresser från en fil.",
    ):
        res = auto_classify(text)
        assert res.klass.value in ("personuppgift", "känslig"), \
            f"{text!r} slapp igenom som {res.klass.value}"


# ---- 2026-10-15: adress som PLATS, inte som uppgift om någon -------------------
# En användares karta över Lime-felanmälningar ("Justerbara adresspunkter") klassades som
# personuppgift på ordet "adress" ensamt, hamnade i säkert läge och fick inga kartplattor.
# Beslut: adresser som platser är allmänna. Hemadresser kopplade till personer
# ska fortsätta fällas — och det är den riktningen som är dyr att få fel.

def test_adress_som_plats_faller_inte_appen():
    from app.classification import auto_classify

    for text in (
        "En karta över ärenden på adresser i city.",
        "Karta över ärenden på adresser i city",
        "Justerbara adresspunkter för Lime-ärenden.",
        "Visa felanmälningar på adressen med en färgad punkt.",
        "Felanmälan på adress Drottninggatan 1 visas som en plupp.",
        "Visa alla adresser på kartan med ortofoto i bakgrunden.",
        "En sida som listar besöksadress och öppettider för organisationens bibliotek.",
        "Klistra in en webbadress så hämtar appen sidans rubrik.",
        "Sök fram en gatuadress och zooma kartan dit.",
        "Belägenhetsadresser från Lantmäteriet som lager i kartan.",
    ):
        res = auto_classify(text)
        assert res.klass.value not in ("personuppgift", "känslig"), \
            f"{text!r} klassades som {res.klass.value} ({res.signals})"


def test_karta_over_arenden_blir_oppen():
    """Klart-kriteriet: en ny app i Skapa ska landa i öppen, inte bara 'inte personuppgift'."""
    from app.classification import auto_classify

    res = auto_classify("karta över ärenden på adresser i city")
    assert res.klass.value == "öppen", res.rationale
    assert res.signals["personal"] == []


def test_adress_som_PERSONUPPGIFT_faller_fortfarande():
    """Den farliga riktningen. En persons adress är en personuppgift, också när texten
    råkar innehålla en platsfras."""
    from app.classification import auto_classify

    for text in (
        "Ett register med elevernas hemadresser.",
        "register med elevernas hemadresser",
        "Ett register med hemadresser.",
        "Visa hemadresser på kartan.",
        "Hemadressen på kartan uppdateras varje natt.",
        "Hämta folkbokföringsadress för varje sökande.",
        "Spara adresser till alla som anmäler sig.",
        "Ett formulär där man fyller i namn och adress.",
        "Lista över personer på adressen.",
        "Visa vilka som bor på adressen.",
        "Barnen som bor på adresserna i området.",
        "Visa invånarnas adresser på kartan.",
        "Antal hushåll på adressen och deras storlek.",
        "Användarnas adresser på kartan.",
        "Besökarnas gatuadresser i en lista.",
        "Visa ip-adressen för varje besökande dator.",
        "Spara deras postadress.",
    ):
        res = auto_classify(text)
        assert res.klass.value in ("personuppgift", "känslig"), \
            f"{text!r} slapp igenom som {res.klass.value}"


def test_platsfrasen_ater_inte_upp_hemadress():
    """Undantagsfraserna börjar med blanksteg, så "hemadresser på kartan" inte tappar
    'adresser' och lämnar ett ofarligt 'hem' kvar."""
    from app.classification import detect_signals

    assert "adress" in detect_signals("Visa hemadresser på kartan.")["personal"]
    assert "adress" in detect_signals("folkbokföringsadresser på adresspunkter")["personal"]
