from . import adresser
"""Publik sida "Bakom kulisserna" — så bygger och driftar vi FormA(I).

Syfte: pilotmedlemmar ska förstå hur mycket arbete som ligger bakom
att hålla en vibe-kod-plattform säker och igång. Visar tekniken rent (vad vi
faktiskt byggt) MEN med en oteknisk förklaring vid varje steg.

Statisk, kurerad sida (manuellt underhållen — se SENAST_UPPDATERAD). SANERAD:
inga IP-adresser, nycklar, SSH-kommandon eller serverinterna detaljer. Speglar
driftsättningsloggen (DRIFTSATTNING_LOGG.md) i klarspråk.

Serveras av policy-tjänsten på /bakom-kulisserna (samma mönster som /welcome).
Länkad i forma-ui:s huvudmeny (Header.tsx) för alla inloggade användare.
"""

SENAST_UPPDATERAD = "9 november 2026"

_STYLE = """
  :root{
    --navy:var(--ink);--teal:var(--accent);--muted:var(--ink-2);--line:var(--line);--bg:var(--bris);
    --amber:var(--ink);--green:var(--gran);--soft:var(--bris);
  }
  *{box-sizing:border-box}
  body{margin:0;font-family:'Segoe UI',Roboto,Arial,sans-serif;color:var(--navy);
       background:#fff;line-height:1.55}
  .wrap{max-width:880px;margin:0 auto;padding:0 22px 80px}
  .hero{background:linear-gradient(160deg,var(--accent) 0%,var(--accent) 140%);color:#fff;
        padding:54px 22px 46px;margin-bottom:8px}
  .hero .inner{max-width:880px;margin:0 auto}
  .brand{font-weight:700;letter-spacing:.5px;opacity:.92;font-size:15px}
  .brand .b{color:var(--ink-3)}
  h1{font-size:34px;line-height:1.15;margin:14px 0 10px}
  .hero p{font-size:18px;max-width:620px;opacity:.95;margin:0}
  .chip{display:inline-block;background:rgba(255,255,255,.15);border:1px solid rgba(255,255,255,.3);
        border-radius:999px;padding:5px 13px;font-size:13px;margin-top:18px}
  h2{font-size:23px;margin:42px 0 6px;padding-top:8px}
  h2 .num{color:var(--teal);font-weight:700;margin-right:8px}
  .sub{color:var(--muted);margin:0 0 18px;font-size:15px}
  .lead{font-size:17px;color:var(--navy);background:var(--bg);border:1px solid var(--line);
        border-radius:12px;padding:18px 20px;margin:22px 0}
  .step{border:1px solid var(--line);border-radius:14px;padding:0;margin:16px 0;overflow:hidden}
  .step .tech{padding:16px 18px 14px}
  .step .tech b{display:block;font-size:16px;margin-bottom:5px}
  .step .tech p{margin:0;color:var(--ink);font-size:15px}
  .step .plain{background:var(--soft);border-top:1px solid var(--line);padding:13px 18px;
        display:flex;gap:10px;align-items:flex-start}
  .step .plain .lbl{color:var(--teal);font-weight:700;font-size:13px;white-space:nowrap;
        text-transform:uppercase;letter-spacing:.4px;padding-top:1px}
  .step .plain p{margin:0;color:var(--ink);font-size:15px}
  .effort{display:flex;flex-wrap:wrap;gap:14px;margin:24px 0}
  .stat{flex:1 1 150px;border:1px solid var(--line);border-radius:12px;padding:16px;text-align:center}
  .stat .big{font-size:30px;font-weight:700;color:var(--teal);line-height:1}
  .stat span{display:block;color:var(--muted);font-size:14px;margin-top:6px}
  .tl{border-left:2px solid var(--line);margin:18px 0 0;padding:0 0 0 22px}
  .tl .day{margin:0 0 22px;position:relative}
  .tl .day::before{content:'';position:absolute;left:-30px;top:4px;width:12px;height:12px;
        border-radius:50%;background:var(--teal);border:3px solid #fff;box-shadow:0 0 0 1px var(--line)}
  .tl .date{font-weight:700;color:var(--navy);font-size:15px}
  .tl .dsub{color:var(--muted);font-size:13px;margin:1px 0 8px}
  .tl ul{margin:0;padding-left:18px;color:var(--ink);font-size:14.5px}
  .tl li{margin:3px 0}
  .note{background:#fff;border:1px dashed var(--line);border-radius:12px;padding:14px 18px;
        color:var(--muted);font-size:14px;margin:26px 0}
  .foot{color:var(--muted);font-size:13px;margin-top:44px;border-top:1px solid var(--line);
        padding-top:16px}
  a{color:var(--teal)}
  @media(max-width:560px){h1{font-size:27px}.hero p{font-size:16px}.step .plain{flex-direction:column;gap:3px}}
"""


def _step(title: str, tech: str, plain: str) -> str:
    return (
        '<div class="step"><div class="tech"><b>' + title + "</b><p>" + tech + "</p></div>"
        '<div class="plain"><span class="lbl">På vanlig svenska</span><p>' + plain + "</p></div></div>"
    )


# --- Teman (heltäckande, varje steg har en oteknisk förklaring) ---------------
_THEMES = [
    ("1", "Egen AI på vår egen server",
     "Vad gör att man kan chatta fram en app?",
     [
         _step(
             "En språkmodell som kör hos oss — inte hos någon annan",
             "På en server med grafikkort (GPU) kör vi en lokal AI-modell via en gateway "
             "(LiteLLM) som dirigerar varje förfrågan. För tyngre appbyggen kan vi också "
             "använda kraftfulla molnmodeller — men alltid genom samma kontrollerade gateway.",
             "AI:n som bygger dina appar bor på en maskin vi själva styr över. Vi vet var "
             "den körs och vad den får och inte får göra — inget skickas i smyg vidare.",
         ),
         _step(
             "Allt på svenska, med organisationens egna regler inbyggda",
             "En systemprompt (modellens 'arbetsbeskrivning') tvingar svenska, rätt teknik och "
             "organisationens säkerhetsregler. Den finns på flera ställen i bygg-kedjan och måste hållas i synk.",
             "Du skriver på vanlig svenska. AI:n är förinställd att bygga på det sätt som passar "
             "kommunen — du behöver inte kunna något om programmering.",
         ),
     ]),
    ("2", "Att bygga en app genom att skriva",
     "Från en mening till en färdig app.",
     [
         _step(
             "Appen växer fram medan du skriver — i realtid",
             "Byggaren strömmar AI:ns svar löpande (SSE) och tolkar filerna den skapar direkt. "
             "Vill du ändra något skickas hela samtalet med, så AI:n minns vad den byggt.",
             "Du ser appen ta form framför ögonen och kan be om ändringar i fler meningar. "
             "Det känns som att prata med en kollega som kodar åt dig.",
         ),
         _step(
             "Färdiga mallar för olika förvaltningar",
             "Ett bibliotek av kod-skelett (enkät, dashboard, dokument-Q&A, kunskapsbank m.fl.) "
             "förinläses så AI:n bygger ovanpå en känd, byggbar grund i stället för från noll.",
             "Behöver du inte börja från ett tomt blad — välj en mall som liknar det du vill ha "
             "och bygg vidare därifrån.",
         ),
         _step(
             "Ladda upp eget underlag — bygg ovanpå din egen data",
             "Du kan bifoga filer (text, CSV, Word, PDF, Excel) direkt i prompten. Texten läses "
             "ut i din webbläsare och följer med som underlag till AI:n, som bygger appen eller "
             "visualiseringen ovanpå din faktiska data. Samma automatiska personuppgifts-klassning "
             "gäller det bifogade innehållet som texten du själv skriver.",
             "Har du t.ex. intervjuresultat eller en lista i en fil? Ladda upp den när du beskriver "
             "appen, så bygger AI:n direkt utifrån din data — du behöver inte skriva av den för hand. "
             "Innehåller filen personuppgifter växlar plattformen automatiskt till det säkra läget.",
         ),
     ]),
    ("3", "Att apparna faktiskt körs — på vår server",
     "En app är inte klar förrän den kör säkert någonstans.",
     [
         _step(
             "Appen byggs och driftas på vår infrastruktur",
             "Efter varje ändring byggs appens kod automatiskt i en isolerad, avskärmad byggmiljö "
             "(eget nätverk, begränsad åtkomst till systemet) till ett UTKAST. Först när du trycker "
             "'Publicera ändringar' blir utkastet den version som andra ser.",
             "Din färdiga app lever hos oss, inte på någon okänd extern tjänst. Du provar dina "
             "ändringar i lugn och ro i utkastet — kollegorna ser den publicerade versionen tills du "
             "är nöjd. Varje version sparas i en historik, så du kan alltid gå tillbaka.",
         ),
         _step(
             "Byggmiljön kan inte komma åt resten av systemet",
             "Byggsteget pratar med Docker genom en kraftigt begränsad proxy och körs på "
             "isolerade nät — en app som byggs kan inte påverka andra appar eller servern.",
             "Även om någon skulle försöka bygga något illasinnat är bygget inlåst i sin egen "
             "bubbla och kan inte ta sig vidare.",
         ),
     ]),
    ("4", "Att det 'bara funkar' — robusthet",
     "Det svåraste är inte att bygga något en gång, utan att det fungerar varje gång.",
     [
         _step(
             "Om ett bygge misslyckas lagar plattformen det själv",
             "En reparationsloop matar tillbaka byggfelen till AI:n ('skriv om bara dessa filer') "
             "och bygger om — flera gånger vid behov. Vanliga fel (saknad startfil, trasig import) "
             "lagas automatiskt innan publicering.",
             "Du behöver inte förstå felmeddelanden. Plattformen försöker fixa problemen åt dig "
             "och säger till om något ändå inte gick.",
         ),
         _step(
             "Den hänger sig inte och fastnar inte i 'Genererar…'",
             "Vakthundar och hjärtslag (heartbeat) i strömmen upptäcker en död anslutning och ger "
             "ett rent felmeddelande med möjlighet att försöka igen, i stället för att frysa. "
             "Sidan laddas också om säkert efter varje uppdatering av plattformen.",
             "Det här är en stor del av jobbet: att verktyget känns pålitligt. Mycket arbete "
             "läggs på att det inte ska hänga sig eller visa en vit ruta.",
         ),
     ]),
    ("5", "Säkerhetskontroll av den genererade koden",
     "Frågan juristerna ställde: hur vet vi att koden är ofarlig?",
     [
         _step(
             "All kod granskas automatiskt innan publicering",
             "En statisk säkerhetsscan läser igenom appens källkod och letar efter risker — "
             "hårdkodade lösenord, insmugglad körbar kod, försök att skicka data till okända "
             "adresser. Träffar ger ett spårbart, granskningsbart utlåtande.",
             "Innan en app blir tillgänglig kontrolleras den automatiskt. Det som ser riskabelt "
             "ut måste granskas av en människa innan det får publiceras.",
         ),
         _step(
             "Förbjudna användningar stoppas",
             "Appens beskrivning kontrolleras mot 'röda linjer' (EU:s AI-regler och organisationens egna "
             "gränser). En förbjuden användning blockerar publicering.",
             "Plattformen säger nej till sådant som inte får byggas — du kan inte råka skapa "
             "något som bryter mot reglerna.",
         ),
     ]),
    ("6", "Skydd för personuppgifter",
     "Det känsligaste får aldrig lämna huset.",
     [
         _step(
             "Appar med personuppgifter byggs bara med den lokala modellen",
             "En automatisk klassning läser appens beskrivning. Nämns personuppgifter (namn, "
             "personnummer, hälsa m.m.) klassas appen om automatiskt och byggs enbart med den "
             "lokala AI:n på vår server — aldrig i molnet.",
             "Du behöver inte själv bedöma känslighet. Beskriver du persondata växlar plattformen "
             "automatiskt till det säkra läget.",
         ),
         _step(
             "Vi byter till en starkare lokal modell så fort en sådan finns (senast augusti 2026)",
             "Eftersom appar med personuppgifter ALLTID byggs på vår egen server vilar deras kvalitet "
             "helt på den lokala modellen. Därför provar vi nya öppna modeller mot hela bygg-kedjan "
             "(skriva kod → bygga → rök-testa en körande app) i stället för att lita på tillverkarnas "
             "egna tabeller. I juni 2026 bytte vi till en kod-specialiserad modell (Codestral) och i "
             "augusti 2026 vidare till en nyare, större öppen modell (Qwen3.8-27B) som klarade alla "
             "test-appar i bygg-kedjan medan den förra bara klarade en av fyra. Vi mätte samtidigt att "
             "den får plats i grafikkortets minne och svarar i samma takt som förra modellen.",
             "Den lokala AI:n bygger nu märkbart bättre appar — så även känsliga appar, som måste "
             "byggas hos oss och aldrig i molnet, blir användbara på riktigt. Och när en bättre öppen "
             "modell dyker upp kan vi byta igen utan att något av din data byter plats.",
         ),
         _step(
             "Extra maskering som skyddsnät mot molnet",
             "För de fall en molnmodell används finns ett guardrail-lager (Presidio) på ett "
             "isolerat nät som kan maska personnummer, e-post och liknande innan något skickas.",
             "Flera lager säkerställer att känsliga uppgifter inte råkar skickas till en extern "
             "tjänst — ett bälte och hängslen.",
         ),
     ]),
    ("7", "Apparna kan inte 'ringa hem'",
     "En färdig app ska inte kunna läcka data.",
     [
         _step(
             "Strikt regel om vad appen får kontakta",
             "Färdiga appar serveras med en säkerhetspolicy (CSP) som låser fast vad de får "
             "ansluta till. I det säkra läget: ingenting utanför vår egen server.",
             "En app du byggt kan inte i smyg skicka information vidare till okända sidor på "
             "internet. Den är instängd till det den ska göra.",
         ),
     ]),
    ("8", "Två lägen: Säkert och Öppet ('Skapa')",
     "Olika behov kräver olika frihet — utan att tappa säkerheten.",
     [
         _step(
             "Plattformen väljer läge utifrån vad du skriver",
             "Säkert läge är avskärmat (för interna verktyg och persondata). Öppet läge ('Skapa') "
             "tillåter inbäddningar från en kurerad lista av betrodda tjänster (kartor, video, "
             "musik) — men bara för appar UTAN personuppgifter. Sedan september väljer du inte "
             "läget själv: klassningen av din text avgör det.",
             "Du ser medan du skriver vilket läge texten hamnar i och varför. Beskriver du "
             "persondata flyttas bygget automatiskt till det säkra läget.",
         ),
         _step(
             "Det farliga öppnas aldrig",
             "Även i öppet läge förblir det mest riskabla låst: appen kan inte köra extern kod och "
             "kan inte skicka data till okända adresser. En dataskydds-admin styr listan av "
             "tillåtna tjänster.",
             "Mer frihet att göra snygga appar — men samma grundskydd mot att data läcker.",
         ),
     ]),
    ("9", "En säker liten databas till varje app",
     "Riktiga appar behöver spara data — på ett tryggt sätt.",
     [
         _step(
             "Varje app får sitt eget, isolerade datalager",
             "Inbyggda funktioner låter appar spara strukturerad data, ladda upp filer och läsa "
             "den redan inloggade användarens identitet — allt på vår egen infrastruktur, "
             "isolerat per app.",
             "Appar kan komma ihåg saker mellan besök (t.ex. en lista eller en uppladdad fil) "
             "utan att du behöver sätta upp någon databas själv — och utan att data hamnar utanför.",
         ),
     ]),
    ("10", "Vem som ser vad",
     "Du bestämmer vem appen är till för.",
     [
         _step(
             "Inloggning, delning och godkännande",
             adresser.fyll("Hela plattformen ligger bakom inloggning med organisationens konto (Entra ID, @[[MEJLDOMAN]]). "
             "Appens ägare kan begära att dela den med en kollegas e-postadress; en administratör "
             "godkänner innan delningen aktiveras. Vem som är ägare avgörs av inloggningen — bara "
             "ägaren (eller en admin) kan begära delning."),
             "Bara du och de du väljer kommer åt din app. Du delar med en kollega, en admin nickar, "
             "och då — men först då — får hen tillgång. Ingen utomstående kan snubbla in.",
         ),
     ]),
    ("11", "Spårbarhet och styrning",
     "Allt som byggs ska gå att följa upp.",
     [
         _step(
             "AI-register, byggdagbok och loggar",
             "Varje app får en byggdagbok (project.md) med syfte och datahantering, hamnar i "
             "organisationens AI-register med sin känslighetsnivå, och fel loggas så de snabbt kan rättas.",
             "Det finns alltid svar på 'vad är den här appen, vem byggde den och hur känslig är "
             "den?' — viktigt för en offentlig verksamhet.",
         ),
     ]),
    ("12", "Ett eget gränssnitt — och drift dygnet runt",
     "Plattformen är byggd, bytt ut och underhålls kontinuerligt.",
     [
         _step(
             "Vi bytte ut motorn under huven",
             "Vi började med ett befintligt open source-verktyg, men byggde sedan ett eget "
             "gränssnitt (forma-ui) anpassat för organisationen — med mörkt läge, tillgänglighet och "
             "organisationens profil — och flyttade över till det.",
             "Verktyget du använder är skräddarsytt för Exempelby, inte en generisk produkt.",
         ),
         _step(
             "Servern, uppdateringar och kostnadskontroll sköts löpande",
             "Plattformen körs som ett tiotal samverkande tjänster (Docker) på en server i "
             "Sverige/EU, bakom en säker tunnel. Varje förbättring byggs, testas och driftsätts — "
             "och en budgetvakt larmar om AI-kostnaden närmar sig en gräns.",
             "Bakom en enkel ruta att skriva i ligger ständig drift: uppdateringar, övervakning "
             "och felsökning — ofta flera gånger om dagen.",
         ),
     ]),
    ("13", "En knapp för att anmäla fel — som AI:n själv försöker laga",
     "Om något krånglar ska det vara enkelt att säga till — och snabbt att laga.",
     [
         _step(
             "Du beskriver problemet, en AI-agent försöker laga det",
             "En separat felanmälningssida (bakom inloggning) låter dig beskriva ett problem och "
             "bifoga en skärmbild. En AI-agent arbetar sedan på en ISOLERAD kopia av plattformens "
             "kod, försöker rätta felet och kör automatiska tester på resultatet innan något går vidare.",
             "Stöter du på ett fel behöver du inte kunna beskriva det tekniskt. Du berättar vad som "
             "hände, och en AI försöker laga själva plattformen — inte bara din app.",
         ),
         _step(
             "En människa godkänner alltid innan en fix går live",
             "Endast om AI:ns lagning klarar testgrinden förbereds den som ett granskningsbart "
             "förslag som en människa läser igenom och godkänner innan det driftsätts. Automatisk "
             "driftsättning är avstängd som standard.",
             "AI:n får föreslå en lösning, men aldrig ändra den skarpa plattformen på egen hand. "
             "En människa säger alltid ja först.",
         ),
     ]),
    ("14", "Full koll på AI-kostnaden",
     "Molnmodeller kostar pengar — så vi följer varenda krona.",
     [
         _step(
             "Vi ser i klartext vad AI:n kostar och hur nära budgettaket vi är",
             "En kostnadsöversikt (för administratörer) visar den samlade AI-kostnaden och hur mycket "
             "av budgeten som förbrukats, uppdelat på de olika modellerna. Lokala byggen på vår egen "
             "server är gratis och räknas inte mot molnbudgeten.",
             "Molnmodeller kostar per användning. Vi följer kostnaden löpande så att den aldrig "
             "skenar iväg — och det mesta som byggs lokalt är helt gratis.",
         ),
         _step(
             "Varje del har sin egen budget — en gräns stoppar bara sig själv",
             "De olika funktionerna använder var sin budgetbegränsade tillgång till AI:n, med egen "
             "loggning. Slår en del i taket stoppas just den, utan att påverka övriga. Kostnaden "
             "läses av utan att någon känslig huvudnyckel behöver lämna sin plats.",
             "Om en funktion skulle använda ovanligt mycket AI stoppas just den — resten fungerar "
             "vidare, och vi ser direkt var det hände.",
         ),
     ]),
    ("15", "Färdiga verktyg — du behöver inte bygga en app",
     "Bildskaparen och de två transkriberingssidorna. Sedan 2 november öppnas de per grupp.",
     [
         _step(
             "Bildskaparen — beskriv en bild i text",
             "Sidan <a href=\"/bild\">Bildskaparen</a> skickar din beskrivning genom samma "
             "kontrollerade gateway som allt annat, till en molnbaserad bildmodell med inbyggd "
             "innehållssäkerhet. Varje färdig bild märks som AI-genererad: en synlig etikett i "
             "nedre kanten OCH information inbäddad i själva bildfilen.",
             "Skriv vad du vill se, få en bild. Den är märkt som AI-skapad — både så att man ser "
             "det på bilden och så att märkningen följer med filen. OBS: detta är den enda "
             "funktionen som använder en modell utanför kommunen, så beskriv aldrig något som "
             "innehåller personuppgifter eller känsligt material.",
         ),
         _step(
             "Transkribering — ladda upp en ljud- eller videofil",
             "Sidan <a href=\"/transkribering\">Transkribering</a> skickar filen till organisationens "
             "EGEN tal-till-text på servern (KB-Whisper, tränad på svenska). Ingen ljuddata går "
             "till någon extern leverantör och ingen ljudfil sparas hos oss. Word-, ODT-, PDF- "
             "och textfiler har inget tal att känna igen — de läses i stället ut lokalt.",
             "Har du en mötesinspelning? Ladda upp den och få texten. Allt sker på organisationens "
             "server. Modellen skriver inte ut vem som säger vad, och den hör fel ibland — "
             "läs alltid igenom texten innan du använder den.",
         ),
         _step(
             "Transkript — spela in mötet direkt i webbläsaren",
             "Sidan <a href=\"/transkript\">FormA(I) — Transkript</a> spelar in mikrofonen "
             "och/eller mötesljudet (du delar Teams-fönstret med ljud) och skickar inspelningen "
             "i korta avsnitt till tal-till-texten under mötet — så växer texten medan mötet "
             "pågår i stället för att en stor fil ska hanteras på slutet. En knapp skriver "
             "mötesanteckningar med den LOKALA språkmodellen, eftersom mötestext kan innehålla "
             "personuppgifter.",
             "Du slipper leta efter en inspelningsfil: starta sidan när mötet börjar och texten "
             "kommer löpande. Berätta för deltagarna att mötet transkriberas. Att bjuda in "
             "FormA(I) som en egen deltagare i Teams kräver behörigheter från IT och är inte "
             "igång än.",
         ),
     ]),
]


# --- Tidslinje (kompakt, hela resan, sanerad) ---------------------------------
_TIMELINE: list = []  # Er egen tidslinje: ("datum", "rubrik", ["stycke", …]) – nyast sist.


def _themes_html() -> str:
    out = []
    for num, title, sub, steps in _THEMES:
        # id:t används av den guidade rundturen (rundtur.js) för att spotlighta avsnittet.
        out.append('<div class="temarubrik" id="tema-' + num + '">')
        out.append('<h2><span class="num">' + num + ".</span>" + title + "</h2>")
        out.append('<p class="sub">' + sub + "</p></div>")
        out.extend(steps)
    return "\n".join(out)


def _timeline_html() -> str:
    out = ['<div class="tl">']
    for date, title, items in _TIMELINE:
        out.append('<div class="day"><div class="date">' + date + "</div>"
                   '<div class="dsub">' + title + "</div><ul>")
        out.extend("<li>" + i + "</li>" for i in items)
        out.append("</ul></div>")
    out.append("</div>")
    return "\n".join(out)


BEHIND_HTML = (
    "<!DOCTYPE html>\n<html lang=\"sv\"><head><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
    "<title>Bakom kulisserna — FormA(I)</title><style>" + _STYLE + adresser.fyll("</style></head>\n"
    "<body>"
    '<div class="hero"><div class="inner">'
    '<div class="brand">( Form&#923;<span class="b">(I)</span> ) · [[ORG_NAMN]]</div>'
    "<h1>Bakom kulisserna</h1>"
    "<p>Så bygger och driftar vi FormA(I) — och vad som faktiskt krävs för att hålla en "
    "AI-byggplattform säker och igång.</p>"
    '<div class="chip">En titt i maskinrummet · uppdaterad ') + SENAST_UPPDATERAD + "</div>"
    '<p><button id="rundtur-start" hidden>Visa mig skyddsräckena</button></p>'
    "</div></div>"
    '<div class="wrap">'
    '<div class="lead">Med FormA(I) skriver du en mening och får en färdig app. Det ser enkelt '
    "ut — och det ska det göra. Men bakom den enkla rutan ligger en hel plattform av säkerhet, "
    "drift och felsökning. Den här sidan visar, steg för steg, vad vi byggt och varför — på "
    "vanlig svenska. Syftet är att du som testar plattformen ska förstå hur mycket arbete som "
    "ligger bakom att det känns enkelt och tryggt.</div>"
    + _themes_html() +
    '<h2><span class="num">★</span>Hur mycket jobb är det egentligen?</h2>'
    '<p class="sub">En plattform som denna byggs inte en gång — den underhålls varje dag. '
    'Siffrorna nedan är räknade (inte uppskattade) den ' + SENAST_UPPDATERAD + '.</p>'
    '<div class="effort">'
    
    
    '<div class="stat"><div class="big">18</div><span>samverkande tjänster i drift</span></div>'
    '<div class="stat"><div class="big">9</div><span>säkerhetslager</span></div>'
    "</div>"
    '<p class="sub">De nio säkerhetslagren: inloggning med organisationens konto (SSO) · samtyckes'
    'grind · automatisk klassning som styr vilken AI som får användas · maskering av person'
    'uppgifter före molnanrop · isolerat byggsteg · appar som inte kan ringa hem · automatisk '
    'kodgranskning · sårbarhetsskanning av appens beroenden · integritetsvakt som larmar om '
    'plattformen ändras.</p>'
    + _timeline_html() +
    adresser.fyll('<div class="note">Det här är en levande sida. Plattformen utvecklas hela tiden, och listan '
    "fylls på i takt med att nya funktioner och förbättringar driftsätts.</div>"
    '<div class="foot">FormA(I) — [[ORG_GENITIV]] interna AI-byggverkstad · '
    "Sidan uppdaterad ") + SENAST_UPPDATERAD + ". Frågor om dataskydd och säkerhet besvaras av "
    "teamet bakom plattformen.</div>"
    "</div>"
    # Guidad rundtur: motorn ligger hos forma-ui (samma domän), texten i /tours.json.
    "<script>window.RUNDTUR = { id: 'skyddsracken', mal: ['', '#tema-1', '#tema-5', '#tema-6', "
    "'#tema-7', '#tema-8', '#tema-9', '#tema-10', '#tema-11', ''] };</script>"
    '<script defer src="/rundtur.js"></script>'
    "</body></html>"
)
