"""Orkestreringen: ett möte från "joina" till "här är transkriptet".

Ordningen är vald så att inget ljud spelas in innan boten faktiskt är insläppt —
står den kvar i lobbyn har den inte hört något, och då finns det heller inget att
radera efteråt.

Två regler ärvda från webbläsarklienten, av samma skäl där som här:
  • Ett ljudsegment raderas FÖRST när whisper kvitterat texten. Ett nätglapp mot
    whisper får kosta fördröjning, aldrig innehåll.
  • Servern får inte översvämmas: en Chromium i ett Teams-möte tar 1–2 av
    serverns 6 kärnor, så `LYSSNA_MAX_SAMTIDIGA` är 1 tills någon mätt annat.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import time

import httpx

from . import dokument, lagring, ljud, mejl
from .config import settings
from .teams import JoinFel, Motesklient

# Körande sessioner: id -> asyncio.Task. Enda källan till "hur många kör nu".
KORNINGAR: dict[str, asyncio.Task] = {}

MAX_SERVERFEL = 5          # per segment, sedan ges just det segmentet upp
LOOP_SEK = 5


def antal_aktiva() -> int:
    return sum(1 for t in KORNINGAR.values() if not t.done())


# Statusarna som betyder "en korning pagar just nu".
AKTIVA_STATUSAR = ("startar", "vantar_i_lobby", "spelar_in", "stoppar")

FORALDRALOS_FEL = (
    "Mötesboten startades om medan sessionen såg ut att pågå — körningen finns "
    "inte kvar och ingen bot sitter i något möte. Skicka in den på nytt om mötet "
    "fortfarande pågår."
)


def _lever(sid: str) -> bool:
    t = KORNINGAR.get(sid)
    return t is not None and not t.done()


def ar_foraldralos(sess: dict) -> bool:
    """Pastar sessionsfilen att ett mote pagar, utan att nagon korning finns?

    Sessionerna ligger pa disk och overlever processen. KORNINGAR gor det inte.
    Startas containern om mitt i ett mote star filen kvar pa "spelar_in" for
    alltid — och da sager sidan att ett mote pagar och vagrar starta ett nytt.
    """
    return sess.get("status") in AKTIVA_STATUSAR and not _lever(sess.get("id", ""))


def stada_foraldralosa() -> int:
    """Kors vid uppstart: skriv av de moten som dog med forra processen.

    Utan den blir en omstart ett permanent "ett mote pagar" i granssnittet:
    knappen "Hamta hem" satter bara stopp_begard, och ingen korning finns som
    kan lasa flaggan. Rapporterat 2026-09-15 — tva sessioner fran 2026-09-08
    last "Skicka in" hela veckan. Transkriptet behalls: segmenten ligger kvar
    i filen och visas fortfarande for den som agde motet.
    """
    antal = 0
    for sess in lagring.alla():
        if ar_foraldralos(sess):
            lagring.satt_status(sess, "fel", FORALDRALOS_FEL)
            antal += 1
    return antal


def _ensam_klocka(antal: int | None, ensam_sedan: float | None, nu: float) -> float | None:
    """När började boten vara ensam i mötet? None = den är inte ensam (eller vi vet inte).

    Ren funktion, för resten av loopen kräver ett riktigt Teams-möte men den här
    regeln går att prova:
      * `antal is None` — antalet gick inte att läsa → nollställ, vakten vilar.
      * `antal <= 1`    — bara boten kvar → starta klockan, men behåll en redan
                          startad så att tiden faktiskt räknas.
      * annars          — någon är kvar → nollställ.
    """
    if antal is None or antal > 1:
        return None
    return ensam_sedan if ensam_sedan is not None else nu


def _spool(sid: str) -> str:
    return os.path.join(settings.spool_dir, sid)


async def transkribera(fil: str, sprak: str) -> str:
    """En komplett WAV → text via organisationens egen whisper. Inget lämnar formai-net."""
    with open(fil, "rb") as f:
        data = f.read()
    form = {"model": settings.whisper_modell, "response_format": "json"}
    if sprak:
        form["language"] = sprak
    async with httpx.AsyncClient(timeout=600.0) as klient:
        r = await klient.post(
            f"{settings.whisper_url}/v1/audio/transcriptions",
            files={"file": (os.path.basename(fil), data, "audio/wav")},
            data=form,
        )
    if r.status_code >= 400:
        raise RuntimeError(f"whisper svarade {r.status_code}")
    return (r.json().get("text") or "").strip()


async def _tom_kon(sess: dict, mapp: str, spelar_in: bool, fel_rakning: dict[str, int]) -> None:
    """Skicka de segment som är helt skrivna. Ljudfilen raderas först efter
    kvittens — samma kontrakt som IndexedDB-kön i webbläsaren."""
    for fil in ljud.fardiga_segment(mapp, spelar_in):
        n = ljud.segmentnummer(fil)
        if any(d["n"] == n for d in sess["segment"]):
            continue
        try:
            text = await transkribera(fil, sess.get("sprak", "sv"))
        except (httpx.HTTPError, OSError):
            return                      # nätfel: vila, filen ligger kvar
        except RuntimeError as e:
            fel_rakning[fil] = fel_rakning.get(fil, 0) + 1
            if fel_rakning[fil] < MAX_SERVERFEL:
                return
            text = f"[avsnitt {n} kunde inte transkriberas: {e}]"
        sess["segment"].append({"n": n, "text": text, "sekunder": settings.segment_sek})
        lagring.spara(sess)
        try:
            os.unlink(fil)              # ljudet är transkriberat — det sparas inte
        except OSError:
            pass


async def kor(sid: str) -> None:
    sess = lagring.hamta(sid)
    if not sess:
        return
    mapp = _spool(sid)
    os.makedirs(mapp, exist_ok=True)
    klient = Motesklient(sess["lank"], sess["visningsnamn"], mapp, headless=settings.headless)
    inspelning = ljud.Inspelning(mapp)
    fel_rakning: dict[str, int] = {}
    try:
        await klient.starta()
        await klient.joina()

        lagring.satt_status(sess, "vantar_i_lobby")
        if not await klient.vanta_pa_inslapp(settings.lobby_timeout_sek):
            lagring.satt_status(sess, "fel",
                                "Ingen släppte in boten ur lobbyn. Mötets arrangör måste "
                                "godkänna den, precis som en vanlig gäst.")
            return

        # Först NU börjar vi lyssna. Före insläppet finns inget möte att höra.
        if not ljud.sink_finns():
            lagring.satt_status(sess, "fel",
                                "Ljudsinken saknas i containern — inspelningen hade blivit "
                                "tyst. Kontrollera att pulseaudio startade (start.sh).")
            return
        inspelning.starta()
        lagring.satt_status(sess, "spelar_in")
        sess["chatt_meddelad"] = await klient.skriv_i_chatten(settings.chattmeddelande)
        lagring.spara(sess)

        slut = time.time() + settings.max_mote_min * 60
        # Tystnadsvakten. Ett mote tar slut pa TVA satt och bara det ena syns i
        # DOM:en: avslutas motet for alla kastas boten ut till post-motesvyn,
        # men LAMNAR arrangoren bara fortsatter motet — och boten satt kvar och
        # spelade in tystnad i sex minuter vid forsta riktiga e2e (2026-09-08).
        # Darfor en signal som inte beror pa Teams gransnitt alls: kommer det
        # ingen ny text pa LYSSNA_TYSTNAD_MIN minuter ar motet over i praktiken.
        senast_tal = time.time()
        tystnad_sek = settings.tystnad_min * 60
        # Ensam-vakten (2026-09-18). Tystnadsvakten ar trubbig: den vantar tio
        # minuter, for nagon KAN sitta tyst i ett mote. Men ar boten ensam kvar ar
        # saken entydig — motet ar over for alla utom den. Utan den har vakten satt
        # boten kvar tills bestallaren kastade ut den for hand.
        ensam_sedan: float | None = None
        ensam_sek = settings.ensam_min * 60
        while time.time() < slut:
            aktuell = lagring.hamta(sid) or sess
            if aktuell.get("stopp_begard"):
                sess["stopp_begard"] = True
                break
            if await klient.motet_ar_avslutat():
                sess["slutorsak"] = "motet_avslutades"
                break
            if not await klient.ar_kvar_i_motet():
                sess["slutorsak"] = "boten_ar_inte_kvar"
                break                   # mötet avslutades, eller boten togs bort

            # Ensam kvar? Fail-open: None = gick inte att lasa antalet, och da
            # nollstalls raknaren. En vakt som gissar ar varre an ingen vakt.
            antal = await klient.antal_deltagare()
            # Diagnostik, samma skal som narvaro_selektor: gar antalet inte att lasa
            # vilar vakten tyst, och utan det har faltet gar det inte att se i
            # efterhand OM den nagonsin fick en siffra. Ett tal, inte motesinnehall.
            if antal != sess.get("deltagare_senast"):
                sess["deltagare_senast"] = antal
                lagring.spara(sess)
            ensam_sedan = _ensam_klocka(antal, ensam_sedan, time.time())
            if ensam_sedan is not None and time.time() - ensam_sedan > ensam_sek:
                sess["slutorsak"] = "ensam_i_motet"
                lagring.spara(sess)
                break
            # Vilken selektor som fick boten att tro att den ar kvar. Vid forsta
            # riktiga motet fortsatte den spela in sex minuter efter att
            # arrangoren stangt motet — utan det har faltet gar det inte att se
            # vad som matchade. Selektorstrang, inte motesinnehall.
            if klient.senaste_narvarotraff != sess.get("narvaro_selektor"):
                sess["narvaro_selektor"] = klient.senaste_narvarotraff
                lagring.spara(sess)
            # OBS: texten finns INTE i sess["transkript"] — den harleds ur
            # sess["segment"] med lagring.transkript(). Att lasa fel gav en tyst
            # bugg i drift 2026-09-08: vakten sag alltid tom text, senast_tal
            # uppdaterades aldrig, och boten gick hem efter 10 minuter mitt i ett
            # pagaende mote. Last av test_tystnadsvakten_ser_riktig_text.
            fore = len(lagring.transkript(sess))
            await _tom_kon(sess, mapp, inspelning.spelar_in, fel_rakning)
            if len(lagring.transkript(sess)) > fore:
                senast_tal = time.time()
            elif time.time() - senast_tal > tystnad_sek:
                sess["slutorsak"] = "tystnad"
                lagring.spara(sess)
                break
            await asyncio.sleep(LOOP_SEK)
        else:
            sess["slutorsak"] = "motestak"

        lagring.satt_status(sess, "stoppar")
    except JoinFel as e:
        lagring.satt_status(sess, "fel", str(e))
    except Exception as e:  # noqa: BLE001 — allt annat ska synas i gränssnittet, inte i en logg
        lagring.satt_status(sess, "fel", f"{type(e).__name__}: {e}")
    finally:
        inspelning.stoppa()
        try:
            await klient.lamna()
        except Exception:  # noqa: BLE001
            pass
        # Sista segmentet är komplett först när ffmpeg stängt filen.
        try:
            await _tom_kon(sess, mapp, False, fel_rakning)
        except Exception:  # noqa: BLE001
            pass
        if sess.get("status") != "fel":
            lagring.satt_status(sess, "klar")
        # Mejlet gar EFTER att sista segmentet blivit text, sa att mottagaren far
        # hela motet — och FORE _stada, som annars redan tagit bort spolen.
        # Kastar aldrig: ett transkript som ligger kvar pa sidan far inte ga
        # forlorat for att SMTP strulade.
        await _mejla_om_bestallt(sess)
        _stada(mapp, behall_bilder=sess.get("status") == "fel")


async def _mejla_om_bestallt(sess: dict) -> None:
    """Skickar transkriptet till den som skickade in boten. Korningen sker i en
    trad: smtplib ar blockerande och skulle annars stanna hela event-loopen —
    och darmed varje annat mote pa servern."""
    if sess.get("mejlat") is not None or not sess.get("mottagare"):
        return
    text = lagring.transkript(sess)
    if not text.strip():
        sess["mejlat"] = False
        sess["mejl_forklaring"] = "transkriptet var tomt — inget mejl skickat"
        lagring.spara(sess)
        return
    anteckningar = await _anteckningar(sess, text)
    try:
        ok, forklaring = await asyncio.to_thread(
            mejl.skicka_transkript, sess["mottagare"], text,
            sess.get("visningsnamn", "Lyssna"), sess.get("skapad", ""),
            anteckningar)
    except Exception as e:  # noqa: BLE001
        ok, forklaring = False, f"{type(e).__name__}: {e}"
    sess["mejlat"] = ok
    sess["mejl_forklaring"] = forklaring
    lagring.spara(sess)


def _stada(mapp: str, behall_bilder: bool) -> None:
    """Allt ljud bort. Skärmbilder kan innehålla mötesinnehåll och sparas BARA
    när något gick fel — annars finns de inte kvar att glömma."""
    if not behall_bilder:
        shutil.rmtree(mapp, ignore_errors=True)
        return
    for namn in os.listdir(mapp) if os.path.isdir(mapp) else []:
        if namn.endswith(".wav"):
            try:
                os.unlink(os.path.join(mapp, namn))
            except OSError:
                pass


async def starta(lank: str, bestallare: str, sprak: str, visningsnamn: str,
                 mottagare: str = "") -> dict:
    """Async för att create_task kräver en LEVANDE event-loop. Anropas den
    från en trådpool (sync endpoint) faller den med "no running event loop"
    och mötet dör innan webbläsaren startat."""
    sess = lagring.skapa(lank, bestallare, sprak, visningsnamn, mottagare)
    KORNINGAR[sess["id"]] = asyncio.create_task(kor(sess["id"]))
    return sess


def stoppa(sid: str) -> dict | None:
    sess = lagring.hamta(sid)
    if not sess:
        return None
    # Ingen korning att be om att sluta. Att bara satta flaggan hade lamnat
    # sessionen "pagaende" for alltid — knappen kandes trasig, och den gick
    # inte att komma forbi genom att ladda om.
    if ar_foraldralos(sess):
        return lagring.satt_status(sess, "fel", FORALDRALOS_FEL)
    sess["stopp_begard"] = True
    lagring.spara(sess)
    return sess


async def _anteckningar(sess: dict, text: str) -> tuple[str, bytes] | None:
    """Mötesanteckningar som Word-fil, via policys LOKALA modell.

    Två bilagor svarar på olika frågor: .txt är vad som SADES, .docx är vad man
    faktiskt läser dagen efter. Beställaren bad om båda (2026-09-08).

    Returnerar None om något går fel — och det är hela poängen med att den ligger
    här och inte inne i mejlfunktionen: **halva leveransen slår noll.** Går
    sammanfattningen inte att göra ska den ordagranna texten ändå komma fram.
    """
    try:
        async with httpx.AsyncClient(timeout=settings.anteckningar_timeout) as klient:
            r = await klient.post(
                f"{settings.policy_url}/transkript/summarize",
                json={"text": text},
                headers={"X-Auth-Request-Email": sess.get("mottagare", "")})
        if r.status_code != 200:
            return None
        sammanfattning = (r.json() or {}).get("summary") or ""
        if not sammanfattning.strip():
            return None
        data = await asyncio.to_thread(
            dokument.bygg_anteckningar, sammanfattning,
            sess.get("visningsnamn", "Lyssna"), sess.get("skapad", ""), len(text))
        return dokument.filnamn(sess.get("skapad", "")), data
    except Exception:  # noqa: BLE001 — mejlet ska gå ändå
        return None
