"""Utbildningsinnehåll: två spår (byggare, granskare), indelade i kapitel.

Upplägget (v3):
  Kap 1  Vad FormA(I) är — och vad det INTE är (kan/kan inte)
  Kap 2  Så fungerar AI:n — LLM, hallucinationer, bias, prompt-injektion
  Kap 3  Trafikljuset 🟢🟡🔴 — och dataklassningen som styr modellvalet
  Kap 4  Vad du FÅR och INTE FÅR göra — regler, sekretess, hemligheter
  Kap 5  De nio säkerhetsanordningarna som arbetar automatiskt
  Kap 6  Ditt ansvar i praktiken — märkning, ägarskap, incidenter, checklista
  Test   Kunskapstest (quiz.py) — måste klaras för att låsa upp FormA(I)

Kapitlen visas ett i taget (?k=N) så att progressen blir verklig i stället för en
enda lång sida med en kryssruta i botten. Illustrationer: graphics.py +
graphics_extra.py.
"""
from __future__ import annotations

from . import graphics as G
from . import graphics_extra as GX
from . import quiz
from .config import settings
from .store import TRAINING_VALID_DAYS, TRAINING_VERSION


def _m(t, svg, b):
    return {"t": t, "svg": svg, "b": b}


def _ch(nr, titel, ingress, moduler):
    return {"nr": nr, "titel": titel, "ingress": ingress, "moduler": moduler}


# ============================ BYGGARSPÅRET ===================================

_K1 = _ch(
    1, "Vad FormA(I) är — och vad det inte är",
    "Innan du bygger: vad verktyget faktiskt är, och var gränserna går.",
    [
        _m("Välkommen — vad är FormA(I)?", G.FLOW,
           "FormA(I) är organisationens egen <b>byggmiljö för AI-appar</b>. Du beskriver i vanlig "
           "text vad du behöver — AI:n bygger appen åt dig, och den körs på organisationens egen "
           "server bakom inloggning. Du behöver inte kunna programmera.<br><br>"
           "Ledordet är <b>sätt människan först</b>. Den här utbildningen tar cirka "
           "20 minuter och avslutas med ett kort kunskapstest. Först när du klarat testet "
           "får du tillgång till FormA(I) — det är alltså inte en formalitet, utan själva "
           "nyckeln."),

        _m("Vad du kan göra — och vad FormA(I) inte kan", GX.LIMITS,
           "<b>Det här kan du göra:</b> bygga små appar och verktyg, låta en app svara "
           "utifrån dina egna dokument (Word, PDF, Excel, CSV — även inskannade papper), "
           "skapa bilder och texter, spara data per app, transkribera möten och få kod "
           "granskad.<br><br>"
           "<b>Det här kan FormA(I) inte:</b><br>"
           "• <b>Inga kopplingar till verksamhetssystem</b> — det finns ingen färdig väg "
           "in i HR-, ekonomi-, skol- eller vårdsystem.<br>"
           "• <b>Ersätter inte upphandlade system</b> — bygg komplement, inte substitut.<br>"
           "• <b>Fattar inga myndighetsbeslut</b> — en människa beslutar, alltid.<br>"
           "• <b>Garanterar inte korrekta svar</b> — se kapitel 2.<br>"
           "• <b>Ingen SLA</b> — plattformen underhålls löpande men lovar inte drift "
           "dygnet runt. Bygg inget som en verksamhet blir helt beroende av utan att "
           "prata med plattformsteamet först.<br>"
           "• <b>Inte för skyddade personuppgifter</b> eller sekretessbelagd information."),

        _m("Steg för steg: så bygger du", G.BUILD,
           "Att bygga är som att chatta:<br><br>"
           "<b>1. Skriv vad du vill ha</b> — t.ex. <i>”Gör en app där man bokar "
           "konferensrum och ser lediga tider”</i>.<br>"
           "<b>2. Förhandsgranska</b> — appen visas bredvid medan den byggs.<br>"
           "<b>3. Justera</b> — be om ändringar i samma chatt: <i>”Lägg till ett fält för "
           "antal personer”</i>.<br>"
           "<b>4. Spara och publicera</b> — appen körs på servern och kan användas.<br><br>"
           "Tips: börja enkelt och bygg vidare i små steg. Ett stort önskemål på en gång "
           "blir nästan alltid sämre än fem små."),

        _m("Funktioner du har till hands", G.FUNCTIONS,
           "• <b>Bygg i klarspråk</b> — beskriv i chatten.<br>"
           "• <b>Förhandsvisning</b> — se appen direkt medan den byggs.<br>"
           "• <b>Mallar</b> — färdiga startpunkter med rätt inställningar ifyllda.<br>"
           "• <b>Skapa bilder</b> — be om en bild mitt i bygget; den märks automatiskt "
           "som AI-genererad.<br>"
           "• <b>Egna dokument</b> — ladda upp underlag och låt appen svara utifrån dem.<br>"
           "• <b>Läs PDF:er</b> — även inskannade pappersdokument tolkas.<br>"
           "• <b>Spara &amp; använd</b> — appen körs på servern, inte bara som "
           "förhandsvisning.<br>"
           "• <b>Dela</b> — till en kollegas e-post; en admin godkänner delningen.<br>"
           "• <b>Två lägen</b> — <i>Säkert</i> (avskärmat, för interna verktyg och "
           "persondata) och <i>Skapa</i> (öppet, med kartor/video från en kurerad lista — "
           "men bara för appar UTAN personuppgifter)."),
    ])

_K2 = _ch(
    2, "Så fungerar AI:n — och när den har fel",
    "Om du förstår hur modellen tänker förstår du också när du inte ska lita på den.",
    [
        _m("Vad är AI?", G.AI_INTRO,
           "AI (artificiell intelligens) är program som löser uppgifter som brukar kräva "
           "mänskligt tänkande — förstå text, sammanfatta, översätta, föreslå.<br><br>"
           "Viktigt: AI <b>”förstår” inte som en människa</b>. Den känner igen mönster i "
           "enorma mängder data och gör kvalificerade gissningar."),

        _m("Vad är en språkmodell (LLM)?", G.AI_INTRO,
           "Motorn bakom FormA(I) är en <b>språkmodell</b> (LLM, <i>Large Language "
           "Model</i>). Den har tränats på enorma mängder text och fungerar i grunden som "
           "en mycket avancerad autokomplettering: den <b>förutsäger nästa ord</b>, om och "
           "om igen, tills svaret är färdigt.<br><br>"
           "Tre följder av det, som är värda att verkligen ta in:<br>"
           "• Den <b>slår inte upp sanningen</b> i en databas — den genererar det mest "
           "sannolika svaret.<br>"
           "• Den har en <b>kunskapsgräns</b>: träningen tog slut vid ett datum. Den vet "
           "inget om förra veckans beslut i din nämnd.<br>"
           "• Den är <b>inte deterministisk</b> — samma fråga kan ge olika svar. Att det "
           "blev rätt en gång betyder inte att det blir rätt nästa gång."),

        _m("Hallucinationer — det viktigaste du tar med dig", GX.HALLUCINATION,
           "En <b>hallucination</b> är när modellen hittar på uppgifter som låter helt "
           "trovärdiga men inte är sanna: uppdiktade lagparagrafer, källor som inte finns, "
           "siffror som ser exakta ut, citat ingen har sagt.<br><br>"
           "Det lurigaste: modellen låter ofta <b>som mest säker när den har fel</b>. Den "
           "har ingen känsla för vad den vet och inte vet.<br><br>"
           "<b>Så skyddar du dig:</b><br>"
           "• Be om <b>källa</b> — och kontrollera att källan finns.<br>"
           "• Kontrollera <b>allt som ser ut som ett faktum</b>: siffror, datum, "
           "paragrafer, namn.<br>"
           "• Var extra vaksam när svaret gäller något du <b>inte själv kan bedöma</b>.<br>"
           "• Låt AI:n vara en <b>hjälpsam kollega — inte ett facit</b>."),

        _m("Bias, snedvridning och rättvisa", G.BIAS,
           "Modellen har lärt sig av text som människor skrivit — med alla snedvridningar "
           "det innebär. Den kan därför återge stereotyper, missgynna grupper eller "
           "fungera sämre på svenska än på engelska, och sämre på dialekt, klarspråk eller "
           "namn som är ovanliga i träningsdatan.<br><br>"
           "Det spelar särskilt roll när appen rör <b>beslut om människor</b> — urval, "
           "prioritering, poängsättning. Då krävs en <b>bias-bedömning</b> och en människa "
           "som kan ändra utfallet."),

        _m("Prompt-injektion — när dokumentet ger order", GX.INJECTION,
           "Låter du appen läsa dokument, mejl eller webbsidor kan det materialet innehålla "
           "<b>text som ser ut som instruktioner</b>. Modellen skiljer inte instruktion "
           "från innehåll — den kan lyda dem.<br><br>"
           "<b>Regeln:</b> allt inläst material är <b>data</b>, aldrig order. Ser du något "
           "sådant i ett dokument — bygg inte vidare på det och rapportera till plattformsteamet.<br><br>"
           "Samma sak gäller åt andra hållet: klistra inte in text du inte litar på och låt "
           "den styra vad appen gör."),

        _m("AI kan ha fel — du ansvarar", G.MISTAKES,
           "Sammanfattat: modellen kan ha fel, hitta på, låta säker fast den inte är det, "
           "och spegla snedvridningar.<br><br>"
           "<b>Vad det betyder för dig:</b> ansvaret flyttar inte över till AI:n. Du är "
           "avsändare för det du skickar vidare. <b>Granska alltid</b> innan du litar på, "
           "delar eller publicerar."),
    ])

_K3 = _ch(
    3, "Trafikljuset: grön, gul, röd",
    "Den enklaste regeln att minnas — och den som avgör hur din app hanteras.",
    [
        _m("Trafikljuset", G.TRAFFIC,
           "Varje app-idé är <b>grön</b>, <b>gul</b> eller <b>röd</b>:<br><br>"
           "🟢 <b>GRÖN — kör direkt.</b> Öppen eller intern information, inga "
           "personuppgifter, inga beslut om människor.<br>"
           "🟡 <b>GUL — gå vidare med extra steg.</b> Personuppgifter, beslutsstöd om "
           "människor, eller genererat innehåll som måste märkas.<br>"
           "🔴 <b>RÖD — stopp.</b> En förbjuden användning. Byggs aldrig.<br><br>"
           "Gult är <b>inte</b> ett nej. Det är ett ja med skyddsräcken."),

        _m("Hur vet jag vilken färg?", G.DECISION,
           "Ställ tre frågor, i den här ordningen:<br><br>"
           "<b>1.</b> Är det en <b>förbjuden användning</b> (röd linje)? → 🔴 <b>RÖD</b>, "
           "stopp.<br>"
           "<b>2.</b> Hanterar appen <b>personuppgifter</b>, fattar/stödjer den <b>beslut "
           "om människor</b>, eller <b>genererar</b> den innehåll? → 🟡 <b>GUL</b>.<br>"
           "<b>3.</b> Annars → 🟢 <b>GRÖN</b>.<br><br>"
           "Är du osäker? Då är den gul och en granskare får titta. "
           "<b>Säkrast vinner alltid.</b>"),

        _m("🟢 Den gröna appen", G.FLOW,
           "Låg risk — kör på. Appen använder bara öppen eller intern information och "
           "fattar inga beslut om människor.<br><br>"
           "<b>Exempel:</b> boka mötesrum, en FAQ om interna rutiner, en kalkylator, en "
           "textmall, en checklista, en visualisering av öppna data.<br><br>"
           "Både lokala och EU-molnmodeller får användas. <b>Tänk ändå på:</b> skapar "
           "appen text eller bild — märk det som AI-genererat."),

        _m("🟡 Den gula appen — och dataklassningen", G.DATACLASS,
           "Gult utlöses av minst ett av:<br>"
           "• <b>personuppgifter</b> (namn, personnummer, e-post, adress …)<br>"
           "• <b>beslutsstöd om människor</b> (urval, prioritering, poäng)<br>"
           "• <b>genererat innehåll</b> som måste märkas<br><br>"
           "Då gäller: <b>endast den lokala modellen</b> på organisationens server, appen "
           "<b>flaggas för granskning</b>, och vid beslut om människor görs en "
           "<b>bias-bedömning</b>.<br><br>"
           "<b>Du klassar aldrig data själv</b> — en automatisk klassning läser din "
           "beskrivning och dina bifogade filer och sätter klassen. Därför måste du "
           "<b>beskriva appen ärligt</b>: skriver du otydligt klassas den fel."),

        _m("🔴 Den röda appen — röda linjer", G.REDLINES,
           "Vissa användningar är <b>förbjudna</b> enligt EU:s AI-förordning (art. 5) och "
           "organisationens egna röda linjer. De byggs aldrig, och plattformen blockerar dem.<br><br>"
           "<b>Exempel:</b> social poängsättning av invånare, biometrisk massövervakning, "
           "känsloavläsning på arbetsplatser eller i utbildning, profilering av barn, "
           "eller helautomatiska myndighetsbeslut utan en människa i loopen.<br><br>"
           "Ligger din idé nära en röd linje — testa den tidigt, så får du direkt besked. "
           "Och känn igen dem själv: blockeringen är ett skyddsnät, inte ett alibi."),
    ])

_K4 = _ch(
    4, "Vad du får och inte får göra",
    "Konkreta regler. Läs den här sidan en extra gång.",
    [
        _m("Kort version: får och får inte", GX.DODONT,
           "<b>Du FÅR:</b> bygga och testa fritt, använda interna underlag och rutiner, "
           "använda avidentifierad eller påhittad testdata, dela appen med kollegor (en "
           "admin godkänner), be om ändringar hur många gånger du vill, och fråga plattformsteamet när "
           "du är osäker.<br><br>"
           "<b>Du FÅR INTE:</b> klistra in lösenord eller API-nycklar, använda "
           "sekretessbelagd information, ladda in skyddade personuppgifter, publicera "
           "AI-text utan att granska den, låta appen självständigt besluta om människor, "
           "eller bygga något som ligger på en röd linje."),

        _m("Personuppgifter — vad som gäller", G.DATACLASS,
           "En <b>personuppgift</b> är allt som kan kopplas till en levande person: namn, "
           "personnummer, e-post, telefonnummer, adress, foto, IP-adress — även en "
           "kombination som pekar ut någon.<br><br>"
           "<b>Så här arbetar du:</b><br>"
           "• Använd hellre <b>påhittad eller avidentifierad</b> data när du bygger och "
           "testar.<br>"
           "• Ta bara in de uppgifter appen <b>faktiskt behöver</b> (uppgiftsminimering).<br>"
           "• Ska appen hantera riktiga personuppgifter i drift behövs en <b>rättslig "
           "grund</b> och ett godkännande — stäm av med din verksamhet och plattformsteamet innan "
           "publicering.<br>"
           "• <b>Aldrig</b>: skyddad identitet, sekretessmarkerade uppgifter, eller "
           "särskilt känsliga uppgifter (hälsa, etnicitet, religion, sexualliv, "
           "fackmedlemskap, brott) utan uttryckligt beslut.<br><br>"
           "Personuppgiftsansvaret ligger på din <b>förvaltning/nämnd</b> — inte på "
           "FormA(I) och inte på plattformsteamet."),

        _m("Sekretess, hemligheter och offentlighet", GX.LEGAL,
           "<b>Sekretess:</b> sekretessbelagd information hör inte hemma i FormA(I). Är du "
           "osäker på om något är sekretessbelagt — utgå från att det är det, och fråga.<br><br>"
           "<b>Hemligheter:</b> lösenord, API-nycklar och tokens ska <b>aldrig</b> klistras "
           "in i en prompt. Allt du skriver blir underlag till modellen och hamnar i "
           "loggar och i appens kod. En inklistrad nyckel ska betraktas som läckt.<br><br>"
           "<b>Offentlighet:</b> du arbetar i ett kommunalt system. Det du skriver och det "
           "appen sparar loggas och kan omfattas av <b>offentlighetsprincipen</b>. Skriv "
           "inget du inte skulle kunna stå för i en utlämnandebegäran.<br><br>"
           "<b>Diarieföring:</b> FormA(I) är inte ett diarium eller arkiv. Behöver något "
           "bevaras formellt — lägg det i rätt system."),

        _m("Upphovsrätt, bilder och röster", G.TRANSPARENCY,
           "• Ladda inte in material du inte har rätt att använda (köpta rapporter, "
           "kursmaterial, andras bilder).<br>"
           "• Be inte om bilder som efterliknar <b>namngivna personer</b>, kända "
           "varumärken eller en identifierbar konstnärs stil.<br>"
           "• Skapa inte röst- eller videoimitationer av verkliga personer.<br>"
           "• AI-genererade bilder är sällan lämpliga för att illustrera <b>verkliga "
           "händelser eller verkliga människor</b> i kommunal kommunikation — de kan "
           "uppfattas som dokumentation.<br><br>"
           "Använder du AI-bilder externt: märk dem, och stäm av med kommunikation."),

        _m("Tillgänglighet och miljö", GX.LEGAL,
           "<b>Tillgänglighet:</b> offentliga digitala tjänster ska följa "
           "tillgänglighetskraven (DOS-lagen, WCAG). Ska din app användas av invånare "
           "eller av många kollegor — be AI:n om tillgänglig markup, tydliga kontraster "
           "och tangentbordsnavigering, och låt plattformens tillgänglighetsgranskning "
           "titta på appen.<br><br>"
           "<b>Miljö och kostnad:</b> varje AI-anrop kostar pengar och energi. Bygg i små "
           "steg, undvik att köra om samma sak i onödan, och välj den mindre modellen när "
           "den räcker. Plattformen mäter både kostnad och energiåtgång."),
    ])

# --- de nio säkerhetsanordningarna -------------------------------------------
_NINE_ROWS = [
    ("1", "🚪 Grinden",
     "inloggning och delningsgodkännande",
     "Hela FormA(I) ligger bakom inloggning med kommunkontot (Entra-SSO). Vem du är "
     "avgörs av inloggningen — du kan inte utge dig för att vara någon annan. Vill du "
     "dela din app med en kollega godkänner en administratör delningen först. "
     "Utomstående kan inte snubbla in."),
    ("2", "🏷️ Klassaren",
     "automatisk dataklassning",
     "En automatisk klassning läser din beskrivning <i>och dina bifogade filer</i>. "
     "Nämns personuppgifter — namn, personnummer, hälsa — klassas appen om automatiskt "
     "som känslig. Du behöver inte bedöma känslighet själv. (Men beskriv ärligt: "
     "klassaren kan bara utgå från det du skriver.)"),
    ("3", "🛑 Stoppskylten",
     "röda linjer blockeras",
     "Beskrivningen kontrolleras mot organisationens röda linjer och AI-förordningens förbjudna "
     "användningar. En förbjuden idé blockeras — du kan inte råka bygga något som bryter "
     "mot reglerna."),
    ("4", "🔀 Kanalväljaren",
     "känsligt byggs bara lokalt",
     "Klassas appen som känslig byter plattformen automatiskt till den <b>lokala "
     "modellen</b> på organisationens egen server. Känsligt innehåll skickas aldrig till en "
     "molnmodell — och du kan inte välja bort det skyddet."),
    ("5", "🕶️ Maskeraren",
     "personuppgiftsmaskering mot molnet",
     "För de fall en molnmodell används finns ett extra lager (Presidio) på isolerat nät "
     "som kan maska personnummer, e-post och liknande innan något skickas. Bälte och "
     "hängslen — inte en ersättning för att du tänker efter."),
    ("6", "🔎 Kodgranskaren",
     "säkerhetsscan av genererad kod",
     "Innan en app publiceras läser en automatisk säkerhetsscan igenom koden och letar "
     "efter risker: hårdkodade lösenord, insmugglad körbar kod, försök att skicka data "
     "till okända adresser. Träffar ger ett spårbart utlåtande som en människa måste "
     "titta på."),
    ("7", "📦 Karantänen",
     "isolerat bygge och eget datalager",
     "Bygget sker i en avskärmad byggmiljö med eget nätverk — en app som byggs kan inte "
     "påverka andra appar eller servern. Varje app får dessutom sitt <b>eget isolerade "
     "datalager</b>: din app kan inte läsa en annan apps data."),
    ("8", "🔇 Munkorgen",
     "apparna kan inte ringa hem",
     "Färdiga appar serveras med en säkerhetspolicy (CSP) som låser fast vad de får "
     "ansluta till. I säkert läge: ingenting utanför organisationens egen server. I öppet läge "
     "bara en kurerad lista av betrodda tjänster som en dataskydds-admin styr. En app "
     "kan inte i smyg skicka information vidare."),
    ("9", "📖 Loggboken",
     "spårbarhet, register och vakter",
     "Varje app får en byggdagbok (<b>project.md</b>), en <b>namngiven ägare</b> och en "
     "plats i organisationens <b>AI-register</b> med sin risknivå. Anrop och fel loggas, en "
     "budgetvakt larmar om AI-kostnaden närmar sig gränsen, en integritetsvakt söker "
     "regelbundet efter känsliga uppgifter som hamnat fel, och gallringsregler rensar "
     "material som inte ska sparas. Det finns alltid svar på <i>vad är den här appen, "
     "vem byggde den, hur känslig är den?</i>"),
]


def _nine_html(rows) -> str:
    return "".join(
        f'<div class="guard"><div class="gnum">{n}</div><div><b>{titel}</b> '
        f'<span class="gsub">— {sub}</span><div class="gtext">{text}</div></div></div>'
        for n, titel, sub, text in rows
    )


_K5 = _ch(
    5, "De nio säkerhetsanordningarna",
    "Nio skydd som är påslagna hela tiden. Du behöver inte göra något för att de "
    "ska fungera — men du behöver veta att de finns, och var de INTE räcker.",
    [
        _m("Översikt: nio skydd som alltid arbetar", GX.NINE,
           "FormA(I) är byggt så att det ska vara <b>svårt att göra fel</b>. Nio "
           "automatiska anordningar arbetar i bakgrunden varje gång du bygger:<br><br>"
           "<b>1. Grinden</b> · <b>2. Klassaren</b> · <b>3. Stoppskylten</b> · "
           "<b>4. Kanalväljaren</b> · <b>5. Maskeraren</b> · <b>6. Kodgranskaren</b> · "
           "<b>7. Karantänen</b> · <b>8. Munkorgen</b> · <b>9. Loggboken</b><br><br>"
           "På nästa sida får varje anordning en mening om vad den gör."),

        _m("Anordning 1–5: vem kommer in, och vart data får gå", None,
           _nine_html(_NINE_ROWS[:5])),

        _m("Anordning 6–9: koden, appen och spåren", None,
           _nine_html(_NINE_ROWS[5:])),

        _m("Vad skydden INTE gör", G.SECURITY,
           "Det här är det viktigaste i hela kapitlet. Skydden är starka, men de kan "
           "inte:<br><br>"
           "• <b>Läsa dina tankar.</b> Beskriver du appen otydligt klassas den fel — "
           "klassaren utgår från din text.<br>"
           "• <b>Avgöra om ett faktum är sant.</b> Ingen av de nio anordningarna hindrar "
           "en hallucination från att nå en användare. Det gör bara du.<br>"
           "• <b>Bedöma om appen är en bra idé</b> för verksamheten, eller om ni har "
           "rättslig grund för uppgifterna.<br>"
           "• <b>Skydda mot att du själv klistrar in något som inte hör hemma där</b> — "
           "ett lösenord, ett utdrag ur en sekretessbelagd handling.<br><br>"
           "Plattformen tar det tekniska. Bedömningen är din."),
    ])

_K6 = _ch(
    6, "Ditt ansvar i praktiken",
    "Från färdig app till publicerad, granskad och avvecklad.",
    [
        _m("Transparens — märk AI-innehåll", G.TRANSPARENCY,
           "Den som använder din app ska alltid förstå när något är skapat av AI.<br><br>"
           "• <b>Bilder</b> som genereras i FormA(I) märks <b>automatiskt</b>.<br>"
           "• <b>Text</b> som AI:n skapar: visa en tydlig upplysning i appen.<br>"
           "• Är bara en del AI-genererad: märk den delen, inte hela sidan.<br>"
           "• Pratar användaren med en <b>chatt</b>: säg att det är AI, inte en människa.<br><br>"
           "Det här är lagnära (AI-förordningen art. 50) — men också bara ärligt."),

        _m("Innan du publicerar — granskning och registret", G.REGISTER,
           "När du vill publicera går appen genom en <b>deploy-grind</b>:<br><br>"
           "• din <b>project.md</b> (kort beskrivning, skapas automatiskt) måste vara "
           "ifylld,<br>"
           "• förbjudna användningar stoppas,<br>"
           "• säkerhetsscanen måste ha gått,<br>"
           "• gula appar flaggas för en <b>granskare (plattformsteamet)</b>.<br><br>"
           "Varje app får en <b>namngiven ägare</b> och hamnar i <b>AI-registret</b> — "
           "organisationens samlade översikt över alla appar, risknivå och status."),

        _m("Ägarskap och livscykel", GX.LIFECYCLE,
           "<b>Ägare:</b> varje app ska ha en namngiven ägare — normalt du eller din chef. "
           "Ägaren svarar för att appen fortsätter göra rätt, och för ja/nej-beslut om "
           "den. Ju högre risk, desto högre upp i organisationen bör ägarskapet ligga.<br><br>"
           "<b>Livscykel:</b> en app är inte färdig för alltid. Byter rutinen form, byter "
           "du jobb, eller slutar appen användas — <b>avveckla den</b>. Data som inte "
           "behövs ska gallras. En bortglömd app med gammal data är en risk, inte en "
           "tillgång."),

        _m("När något går fel", G.SECURITY,
           "<b>Fel i appen eller plattformen:</b> använd felanmälnings-knappen. Felet "
           "loggas och AI-felfixaren försöker föreslå en rättning.<br><br>"
           "<b>Fel svar från AI:n som fått följder:</b> rätta det som gått ut, och berätta "
           "för plattformsteamet — vi behöver veta var modellen brister.<br><br>"
           "<b>Personuppgifter som hamnat fel</b> (visats för fel personer, skickats "
           "vidare, laddats upp av misstag): det är en <b>personuppgiftsincident</b>. "
           "Anmäl <b>direkt</b> enligt organisationens rutin och kontakta dataskyddsombudet — "
           "organisationen har 72 timmar på sig att rapportera till IMY. <b>Radera inte spår</b>; "
           "de behövs för utredningen.<br><br>"
           "<b>Misstänkt prompt-injektion eller något som verkar ha kringgått skydden:</b> "
           "stoppa, dokumentera vad du såg, kontakta plattformsteamet. Bygg inte vidare."),

        _m("Checklista innan du trycker publicera", G.CHECK,
           "✅ Jag vet vilken färg appen har (grön/gul/röd).<br>"
           "✅ Appen gör det jag tänkt och dataklassen stämmer med verkligheten.<br>"
           "✅ Jag har <b>granskat</b> AI-innehållet — inga okontrollerade fakta, siffror "
           "eller paragrafer.<br>"
           "✅ AI-genererat innehåll är märkt.<br>"
           "✅ Inga hemligheter, ingen sekretess, inga skyddade personuppgifter.<br>"
           "✅ Är appen gul: skickad till granskning (och bias-bedömd vid beslut om "
           "människor).<br>"
           "✅ Appen har en namngiven ägare och jag vet när den ska avvecklas.<br>"
           "✅ Ska den användas brett: tillgängligheten är rimlig.<br><br>"
           "Känns något oklart? Kontakta plattformsteamet — det är det vi finns till för."),

        _m("Sista sidan: nu kommer testet", GX.TEST,
           "Nu följer ett <b>kunskapstest</b>. Det är inte till för att sätta dit dig — "
           "frågorna handlar om exakt det du just läst, och du får förklaringar på allt "
           "efteråt.<br><br>"
           "<b>Så funkar det:</b> du behöver ha minst "
           f"<b>{int(quiz.PASS_RATIO * 100)} %</b> rätt, och alla frågor märkta "
           "<b>viktig</b> måste vara rätt. Blir något fel får du se vilket, läsa "
           "förklaringen och göra om testet — hur många gånger du vill.<br><br>"
           "När du klarat testet <b>låses FormA(I) upp automatiskt</b>."),
    ])

_BYGGARE = [_K1, _K2, _K3, _K4, _K5, _K6]

# ============================ GRANSKARSPÅRET =================================

_G1 = _ch(
    1, "Rollen och trafikljuset ur din vy",
    "Vad du gör, och var du ska titta.",
    [
        _m("Granskarrollen och tre försvarslinjer", G.DEFENSE,
           "Som granskare är du en av organisationens <b>tre försvarslinjer</b>: ägaren äger "
           "appen, du (compliance/plattformsteamet) granskar, och revisionen följer upp.<br><br>"
           "Din uppgift: bedöma flaggade appar sakligt och dokumentera beslutet. Du "
           "godkänner, återremitterar eller avslår — alltid med en kommentar.<br><br>"
           "Förutsättning: du har gått byggarspåret och känner igen 🟢🟡🔴, de nio "
           "säkerhetsanordningarna och deras gränser."),

        _m("Trafikljuset ur din vy", G.TRAFFIC,
           "🟢 <b>Grön:</b> normalt inget att göra; stickprov räcker.<br>"
           "🟡 <b>Gul:</b> här ligger ditt fokus — personuppgifter, beslutsstöd, "
           "genererat innehåll. Kontrollera dataklass, märkning och ev. "
           "bias-bedömning.<br>"
           "🔴 <b>Röd:</b> ska redan vara stoppad av plattformen. Om något rött slunkit "
           "igenom — eskalera direkt, och rapportera att blockeringen missade."),

        _m("Bedöma gula appar — klass och flaggor", G.DATACLASS,
           "Plattformen klassar data automatiskt och skapar <b>granskningsflaggor</b>. "
           "För en gul app, kontrollera:<br><br>"
           "• Är dataklassen rimlig för vad appen <b>faktiskt</b> gör — inte bara för hur "
           "den beskrivits?<br>"
           "• Hanteras känsligt material bara lokalt?<br>"
           "• Finns rättslig grund för personuppgifterna, och är de minimerade?<br>"
           "• Är AI-innehåll märkt (transparens)?<br>"
           "• Finns en bias-bedömning om appen rör beslut om människor?<br>"
           "• Finns en namngiven ägare?<br><br>"
           "Sätt risknivå efter <b>påverkan på människor</b> — inte bara efter "
           "datakänslighet."),
    ])

_G2 = _ch(
    2, "Bias, röda linjer och beslut",
    "Det svåraste i rollen — och det som måste dokumenteras.",
    [
        _m("Bias och rättvisa — checklistan", G.BIAS,
           "För appar som fattar eller stödjer beslut om människor ska en "
           "<b>bias-bedömning</b> finnas:<br><br>"
           "• Vilka <b>grupper</b> kan påverkas (ålder, kön, etnicitet, "
           "funktionsnedsättning, socioekonomi, språk)?<br>"
           "• Vilken <b>data</b> ligger under?<br>"
           "• Vilka <b>snedvridningar</b> kan uppstå och vem missgynnas?<br>"
           "• Hur <b>testas</b> rättvisa, och vad händer vid utfall över tröskel?<br>"
           "• Hur säkras <b>mänsklig kontroll</b> och möjlighet att överklaga?"),

        _m("Röda linjer och eskalering", G.REDLINES,
           "Röda linjer (AI-förordningen art. 5 + organisationens egna) ska aldrig byggas. "
           "Plattformen blockerar, men din blick är sista skyddet.<br><br>"
           "Känner du igen en förbjuden användning — eller något nära gränsen — "
           "<b>stoppa och eskalera</b>. Vid tveksamhet: hellre en fråga för mycket. "
           "Dokumentera alltid skälet."),

        _m("Namngiven ägare och AI-registret", G.REGISTER,
           "Varje app ska ha en <b>namngiven ägare</b> — ju högre risk, desto högre upp i "
           "organisationen. Ägaren äger ja/nej-beslutet och livscykeln.<br><br>"
           "I <b>AI-registret</b> ser du alla appar med ägare, risknivå, status, öppna "
           "granskningar och energiåtgång. Använd det för översikt — och för att fånga "
           "appar som saknar ägare, bedömning eller som borde avvecklas."),

        _m("Beslut och dokumentation", G.CHECK,
           "Ditt beslut är ett av tre:<br><br>"
           "• <b>Godkänn</b> — appen uppfyller kraven.<br>"
           "• <b>Återremittera</b> — komplettera (t.ex. saknad märkning eller "
           "bias-bedömning).<br>"
           "• <b>Avslå</b> — appen bör inte byggas.<br><br>"
           "Skriv alltid en <b>kommentar</b> som motiverar beslutet. Det ger spårbarhet "
           "och hjälper byggaren att göra rätt nästa gång.<br><br>"
           "Sedan följer ett kort kunskapstest."),
    ])

_GRANSKARE = [_G1, _G2]

TRACKS: dict[str, dict] = {
    "byggare": {
        "namn": "Byggare",
        "ingress": "För dig som bygger appar i FormA(I). Krävs för att få tillgång.",
        "kapitel": _BYGGARE,
    },
    "granskare": {
        "namn": "Granskare",
        "ingress": "För dig som granskar och godkänner appar (plattformsteamet/ansvarig). Bygger på "
                   "byggarspåret.",
        "kapitel": _GRANSKARE,
    },
}


def track_ids() -> list[str]:
    return list(TRACKS.keys())


def chapters(track_id: str) -> list[dict]:
    return TRACKS[track_id]["kapitel"]


def chapter_count(track_id: str) -> int:
    return len(chapters(track_id))


def module_count(track_id: str) -> int:
    return sum(len(k["moduler"]) for k in chapters(track_id))


# ================================= HTML ======================================

_STYLE = """
:root{--navy:#1B2A38;--teal:#0E9594;--muted:#5E7080;--line:#E4EDF3;--bg:#F2F7FA;
--green:#1E8E5A;--yellow:#E0A100;--red:#B23A48;}
*{box-sizing:border-box;}
body{margin:0;font-family:'Segoe UI',Roboto,Arial,sans-serif;color:var(--navy);background:#fff;line-height:1.5;}
header{padding:22px 28px;border-bottom:1px solid var(--line);}
h1{font-size:23px;margin:0;} .sub{color:var(--muted);margin-top:4px;}
main{padding:24px 28px;max-width:820px;margin:0 auto;}
.progress{height:8px;background:var(--bg);border-radius:99px;overflow:hidden;margin:10px 0 4px;}
.progress>div{height:100%;background:var(--teal);}
.module{border:1px solid var(--line);border-radius:14px;padding:8px 22px 20px;margin-bottom:22px;}
.module .fig{background:var(--bg);border-radius:12px;padding:14px;margin:14px 0 16px;}
.module .fig svg{width:100%;height:auto;display:block;}
.module h3{font-size:18px;margin:14px 0 8px;}
.module p,.module .body{margin:0;color:#33414c;font-size:15.5px;}
.lights{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0;}
.light{flex:1;min-width:150px;border-radius:12px;padding:12px 14px;color:#fff;font-size:14px;}
.g{background:var(--green);} .y{background:var(--yellow);} .r{background:var(--red);}
.card{border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin-bottom:16px;}
.card h3{margin:0 0 6px;font-size:17px;}
.done{display:inline-block;background:var(--green);color:#fff;font-size:12px;font-weight:700;padding:3px 9px;border-radius:999px;}
.todo{display:inline-block;background:var(--bg);color:var(--muted);font-size:12px;font-weight:700;padding:3px 9px;border-radius:999px;}
a.btn,button{font:inherit;border:none;border-radius:8px;padding:11px 18px;cursor:pointer;background:var(--teal);color:#fff;text-decoration:none;display:inline-block;font-weight:600;}
a.btn.secondary{background:var(--bg);color:var(--navy);}
label.ack{display:flex;gap:10px;align-items:flex-start;margin:16px 0;font-size:15px;color:#33414c;}
.note{background:var(--bg);border-radius:10px;padding:14px 16px;color:var(--muted);font-size:14.5px;}
.count{color:var(--muted);font-size:14px;}
.chapnav{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:26px 0 8px;}
.chapnav .spacer{flex:1;}
.kapmeta{color:var(--muted);font-size:13.5px;letter-spacing:.06em;text-transform:uppercase;font-weight:700;}
.guard{display:flex;gap:14px;align-items:flex-start;padding:14px 0;border-bottom:1px solid var(--line);}
.guard:last-child{border-bottom:none;}
.gnum{flex:0 0 34px;height:34px;border-radius:99px;background:var(--teal);color:#fff;font-weight:700;
display:flex;align-items:center;justify-content:center;font-size:15px;}
.gsub{color:var(--muted);font-size:14px;}
.gtext{margin-top:5px;color:#33414c;font-size:15px;}
.q{border:1px solid var(--line);border-radius:14px;padding:16px 20px;margin-bottom:16px;}
.q>.qh{font-weight:700;font-size:16px;margin-bottom:10px;}
.q label{display:flex;gap:10px;align-items:flex-start;padding:7px 0;font-size:15.5px;color:#33414c;cursor:pointer;}
.tag{display:inline-block;background:var(--yellow);color:#fff;font-size:11px;font-weight:700;
padding:2px 8px;border-radius:999px;margin-left:8px;vertical-align:2px;letter-spacing:.04em;}
.q.fel{border-color:var(--red);border-width:2px;}
.q.ratt{border-color:var(--green);}
.fb{margin-top:10px;padding:11px 14px;border-radius:10px;background:var(--bg);font-size:14.5px;color:#33414c;}
.score{font-size:19px;font-weight:700;margin:0 0 8px;}
"""


def _page(titel: str, header: str, body: str) -> str:
    return (
        '<!DOCTYPE html><html lang="sv"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{titel}</title><style>{_STYLE}</style></head><body>"
        f"{header}<main>{body}</main></body></html>"
    )


def home_html(user: str, completed: list[str]) -> str:
    cards = []
    for tid, t in TRACKS.items():
        is_done = tid in completed
        badge = ('<span class="done">Avklarad</span>' if is_done
                 else '<span class="todo">Ej påbörjad</span>')
        cta = (f'<a class="btn secondary" href="/utbildning/{tid}">Repetera</a>' if is_done
               else f'<a class="btn" href="/utbildning/{tid}">Påbörja '
                    f'({chapter_count(tid)} kapitel)</a>')
        cards.append(
            f'<div class="card"><h3>{t["namn"]} {badge}</h3>'
            f'<p class="count">{t["ingress"]}<br>{chapter_count(tid)} kapitel · '
            f'{module_count(tid)} avsnitt · {len(quiz.questions(tid))} testfrågor</p>'
            f'<div style="margin-top:12px">{cta}</div></div>'
        )
    req = settings.required_track
    access = req in completed
    giltighet = (f" Avklarandet gäller i {TRAINING_VALID_DAYS // 30} månader."
                 if TRAINING_VALID_DAYS else "")
    banner = (
        '<div class="note">✅ Du har avklarat den utbildning som krävs och har tillgång '
        f'till FormA(I). <a href="{settings.forma_url}">Gå till FormA(I)</a>.{giltighet}</div>'
        if access else
        '<div class="note">🔒 FormA(I) är låst tills du avklarat '
        f'<b>{TRACKS[req]["namn"]}-spåret</b> — läs kapitlen och klara kunskapstestet på '
        'slutet. Räkna med cirka 20 minuter.</div>'
    )
    who = f'<div class="sub">Inloggad som {user}</div>' if user else ''
    teaser = ('<div class="module"><div class="fig">' + G.TRAFFIC + "</div>"
              "<h3>Grunden: varje AI-app är grön, gul eller röd</h3>"
              '<div class="lights"><div class="light g">🟢 GRÖN — kör direkt</div>'
              '<div class="light y">🟡 GUL — extra steg</div>'
              '<div class="light r">🔴 RÖD — stopp</div></div></div>')
    return _page(
        "FormA(I) — Utbildning",
        f"<header><h1>FormA(I) — Utbildning</h1>{who}</header>",
        f"{banner}{teaser}<h2>Utbildningsspår</h2>{''.join(cards)}",
    )


def chapter_html(track_id: str, k: int, user: str, already: bool) -> str:
    """Ett kapitel i taget. `k` är 1-baserat och antas redan vara klampat."""
    t = TRACKS[track_id]
    kap = chapters(track_id)
    ch = kap[k - 1]
    total = len(kap)

    blocks = []
    for i, mod in enumerate(ch["moduler"]):
        fig = f'<div class="fig">{mod["svg"]}</div>' if mod.get("svg") else ""
        blocks.append(
            f'<div class="module">{fig}<h3>{k}.{i + 1} {mod["t"]}</h3>'
            f'<div class="body">{mod["b"]}</div></div>'
        )

    prev_btn = (f'<a class="btn secondary" href="/utbildning/{track_id}?k={k - 1}">← Föregående</a>' if k > 1
                else '<a class="btn secondary" href="/">← Till startsidan</a>')
    next_btn = (f'<a class="btn" href="/utbildning/{track_id}?k={k + 1}">Nästa kapitel →</a>' if k < total
                else f'<a class="btn" href="/utbildning/{track_id}/test">Till kunskapstestet →</a>')
    pct = int(k / total * 100)
    done_note = ('<div class="note">Du har redan avklarat detta spår. Du kan repetera '
                 'fritt — och göra om testet om du vill.</div>') if already else ""

    header = (
        f'<header><h1>{t["namn"]}-spåret</h1>'
        f'<div class="sub">{t["ingress"]}</div>'
        f'<div class="progress"><div style="width:{pct}%"></div></div>'
        f'<div class="sub">Kapitel {k} av {total}</div></header>'
    )
    body = (
        f'{done_note}<div class="kapmeta">Kapitel {k} av {total}</div>'
        f'<h2 style="margin:6px 0 4px">{ch["titel"]}</h2>'
        f'<p class="count" style="margin:0 0 20px">{ch["ingress"]}</p>'
        f'{"".join(blocks)}'
        f'<div class="chapnav">{prev_btn}<span class="spacer"></span>{next_btn}</div>'
        f'<p class="sub">Version {TRAINING_VERSION}</p>'
    )
    return _page(f'{ch["titel"]} — {t["namn"]}-spåret', header, body)


def quiz_html(track_id: str, user: str, questions, already: bool) -> str:
    t = TRACKS[track_id]
    total = len(questions)
    kravs = quiz.required_correct(track_id)

    qs = []
    for n, q in enumerate(questions, start=1):
        tag = '<span class="tag">VIKTIG</span>' if q.kritisk else ""
        alts = "".join(
            f'<label><input type="radio" name="q_{q.id}" value="{i}" required> '
            f"<span>{opt}</span></label>"
            for i, opt in enumerate(q.options)
        )
        qs.append(f'<div class="q"><div class="qh">{n}. {q.fraga}{tag}</div>{alts}</div>')

    header = (
        f'<header><h1>Kunskapstest — {t["namn"]}</h1>'
        f'<div class="sub">{total} frågor · minst {kravs} rätt · alla '
        f'<b>VIKTIG</b>-frågor måste vara rätt</div></header>'
    )
    already_note = ('<div class="note">Du har redan avklarat spåret. Ett nytt försök '
                    'skriver över ditt tidigare resultat.</div>') if already else ""
    body = (
        f'{already_note}<div class="module"><div class="fig">{GX.TEST}</div>'
        "<h3>Innan du börjar</h3><div class=\"body\">Alla frågor handlar om det du läst i "
        "kapitlen. Blir något fel får du se vilket och varför, och kan göra om testet — "
        "hur många gånger du vill. Rätta svar visas aldrig i förväg.</div></div>"
        f'<form method="post" action="/test">'
        f'<input type="hidden" name="track" value="{track_id}">'
        f"{''.join(qs)}"
        '<label class="ack"><input type="checkbox" name="ack" required>'
        "<span>Jag har läst utbildningen och åtar mig att följa reglerna: jag granskar "
        "det AI:n skapar, jag märker AI-innehåll, jag hanterar inte hemligheter, "
        "sekretess eller skyddade personuppgifter i FormA(I), och jag frågar plattformsteamet när jag "
        "är osäker.</span></label>"
        '<div class="chapnav"><button type="submit">Rätta mitt test</button>'
        '<span class="spacer"></span>'
        f'<a class="btn secondary" href="/utbildning/{track_id}?k=1">'
        "Läs om kapitlen</a></div></form>"
    )
    return _page(f'Kunskapstest — {t["namn"]}', header, body)


def result_html(track_id: str, res: dict, grants_access: bool) -> str:
    t = TRACKS[track_id]
    godkand = res["godkand"]

    detaljer = []
    for n, d in enumerate(res["detaljer"], start=1):
        cls = "ratt" if d["ok"] else "fel"
        mark = "✅" if d["ok"] else "❌"
        tag = '<span class="tag">VIKTIG</span>' if d["kritisk"] else ""
        valt = d["valt"] or "<i>inget svar</i>"
        rad = (f"<b>Ditt svar:</b> {valt}" if d["ok"] else
               f"<b>Ditt svar:</b> {valt}<br><b>Rätt svar:</b> {d['ratt_svar']}")
        detaljer.append(
            f'<div class="q {cls}"><div class="qh">{mark} {n}. {d["fraga"]}{tag}</div>'
            f'<div class="fb">{rad}<br><br>{d["forklaring"]}</div></div>'
        )

    if godkand:
        rubrik = f'✅ Godkänt — {t["namn"]}-spåret avklarat'
        topp = (f'<div class="fig" style="background:var(--bg);border-radius:12px;'
                f'padding:14px">{G.GATE}</div>'
                f'<p class="score">{res["ratt"]} av {res["total"]} rätt — godkänt.</p>'
                '<div class="note">Din avklaring är registrerad.</div>')
        cta = (f'<p>FormA(I) är nu upplåst för dig.</p>'
               f'<a class="btn" href="{settings.forma_url}">Gå till FormA(I)</a>'
               if grants_access else
               '<a class="btn secondary" href="/">Tillbaka till utbildningen</a>')
    else:
        rubrik = "Inte godkänt än"
        krit = res["kritiska_fel"]
        varfor = (f'Du hade {res["ratt"]} av {res["total"]} rätt (minst '
                  f'{res["kravs"]} krävs).')
        if krit:
            varfor += (f' Dessutom blev {len(krit)} <b>VIKTIG</b>-fråga'
                       f'{"or" if len(krit) > 1 else ""} fel — de måste alla vara rätt.')
        topp = (f'<p class="score">{res["ratt"]} av {res["total"]} rätt.</p>'
                f'<div class="note">{varfor} Läs igenom förklaringarna nedan och gör om '
                "testet — det finns ingen gräns för antal försök.</div>")
        cta = (f'<a class="btn" href="/utbildning/{track_id}/test">Gör om testet</a> '
               f'<a class="btn secondary" href="/utbildning/{track_id}?k=1">'
               "Läs om kapitlen</a>")

    header = f"<header><h1>{rubrik}</h1></header>"
    body = (f"{topp}<div style='margin:18px 0 26px'>{cta}</div>"
            f"<h2>Genomgång av dina svar</h2>{''.join(detaljer)}"
            f"<div class='chapnav'>{cta}</div>")
    return _page(rubrik, header, body)
