"""Joinar ett Teams-möte som **gäst via möteslänken** — samma väg som en människa
som klickar på länken, och samma väg de externa konsulternas mötesbottar tar.

Varför den här vägen och inte Graph: Graph-vägen (`OnlineMeetingTranscript.Read.All`)
läser transkript *server-side utan att vara med i mötet*, är tenant-bred och kräver
admin-consent + en application access policy i Teams. Den är beställd men inte
beviljad (`BESTALLNING_IT_Teams_transkript_2026-09-07.md`). Gäst-joinen kräver
ingen behörighet alls — arrangören släpper in boten ur lobbyn precis som vem som
helst annan.

**Tre regler som gör vägen försvarbar, och som inte får tas bort:**
  1. Boten joinar med ett namn som säger vad den är — den smyger aldrig in under
     ett personnamn.
  2. Den skriver i möteschatten vad den gör och var texten hamnar.
  3. Den kommer bara in om någon aktivt släpper in den. Ingen lobby, inget möte.

**Selektorerna är det bräckliga.** `data-tid` är Teams interna attribut — inget
dokumenterat API — och knapptexterna är dessutom översatta. Båda kan ändras utan
förvarning. Därför provar varje steg en LISTA av selektorer.

**Skärmbild sparas vid TRE steg**, inte vid alla fel: namnfältet saknas
(`fel-namnfalt`), join-knappen saknas (`fel-joinknapp`) och lobby-timeout
(`fel-lobby-timeout`). Går webbläsaren inte ens att starta, eller faller
navigeringen, finns ingen sida att fotografera — då står orsaken bara i
sessionens `fel`-fält. Bilderna hamnar i sessionens spool-katalog och behålls
BARA när sessionen slutade i status `fel`; en lyckad körning städas bort helt.
"""
from __future__ import annotations

import asyncio
import re
import os

# Chromium i container: ingen sandbox, ingen delad /dev/shm, och en FALSK
# mediaenhet så att Teams hittar en mikrofon att stänga av. Utan fake-device
# vägrar prejoin-vyn gå vidare på en maskin utan ljudkort.
# Bilden boten visar som kamera. Byggs vid image-bygget av assets/skapa_logo.sh.
KAMERABILD = os.environ.get("LYSSNA_KAMERABILD", "/app/assets/lyssna.y4m")

CHROMIUM_FLAGGOR = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--use-fake-ui-for-media-stream",      # svara ja på mikrofon-/kamerafrågan
    "--use-fake-device-for-media-stream",  # ...med en tyst attrapp
    # UTAN raden nedan sander attrappkameran Chromiums testbild: en gron ruta
    # med en roterande cirkelsektor. Den syntes som en stor snurrande cirkel i
    # motet och var pafallande storande (rapporterat 2026-09-08). Nu sander den
    # i stallet en stillastaende ruta som sager vad boten ar.
    f"--use-file-for-fake-video-capture={KAMERABILD}",
    "--autoplay-policy=no-user-gesture-required",
    "--disable-features=IsolateOrigins,site-per-process",
]

# Varje steg: flera selektorer, flera språk. Första träffen vinner.
SEL_FORTSATT_I_WEBBLASAREN = [
    '[data-tid="joinOnWeb"]',
    'button:has-text("Continue on this browser")',
    'button:has-text("Fortsätt i den här webbläsaren")',
    'a:has-text("Continue on this browser")',
]
SEL_NAMNFALT = [
    '[data-tid="prejoin-display-name-input"]',
    'input[placeholder*="name" i]',
    'input[placeholder*="namn" i]',
]
SEL_MIKROFON = ['[data-tid="toggle-mute"]', 'button[title*="mic" i]', 'button[title*="mikrofon" i]']
SEL_KAMERA = ['[data-tid="toggle-video"]', 'button[title*="camera" i]', 'button[title*="kamera" i]']
SEL_JOINA = [
    '[data-tid="prejoin-join-button"]',
    'button:has-text("Join now")',
    'button:has-text("Anslut nu")',
    'button:has-text("Delta nu")',
]
SEL_I_MOTET = [
    '[data-tid="hangup-main-btn"]',
    '#hangup-button',
    'button[title*="Leave" i]',
    'button[title*="Lämna" i]',
]
# Teams post-motesvy. Arrangoren kan avsluta motet FOR ALLA — da kastas boten
# ut till en sida med "Motet har avslutats" / "Anslut igen". Det ar en annan
# sak an att arrangoren bara LAMNAR: da fortsatter motet, och boten sitter kvar
# helt korrekt. Bada fallen maste hanteras, och bara det forsta syns i DOM:en.
SEL_MOTET_SLUT = [
    '[data-tid="call-end-screen"]',
    'button:has-text("Anslut igen")',
    'button:has-text("Rejoin")',
    'text=Mötet har avslutats',
    'text=The meeting has ended',
    'text=Du lämnade mötet',
    'text=You left the meeting',
]
# Deltagarräknaren. DEN HÄR ÄR SIGNALEN SOM SAKNADES: när alla andra lämnat sitter
# boten kvar helt "korrekt" enligt DOM:en — hangup-knappen finns ju — och varken
# post-mötesvyn eller närvarokollen säger något. Beställaren fick kasta ut den för
# hand 2026-09-18. Att vara ENSAM kvar är däremot entydigt.
SEL_DELTAGARKNAPP = [
    '[data-tid="roster-button-tile"]',
    'button[data-tid="roster-button"]',
    '#roster-button',
    'button[aria-label*="Deltagare" i]',
    'button[aria-label*="Personer" i]',
    'button[aria-label*="People" i]',
    'button[aria-label*="Participants" i]',
    'button[title*="Deltagare" i]',
    'button[title*="People" i]',
]
SEL_CHATTKNAPP = [
    '[data-tid="chat-button"]',
    '#chat-button',
    'button[title*="chat" i]',
    'button[title*="chatt" i]',
    'button[aria-label*="chat" i]',
    'button[aria-label*="chatt" i]',
]
SEL_CHATTFALT = [
    '[data-tid="ckeditor"]',
    'div[role="textbox"][contenteditable="true"]',
    '[data-tid="newMessageBox"]',
    '[aria-label*="Skriv ett meddelande" i]',
    '[aria-label*="Type a message" i]',
    'div[contenteditable="true"]',
]


def tolka_antal(text: str | None) -> int | None:
    """Plocka deltagarantalet ur en aria-label/titel: "Personer 3", "People (2)",
    "Deltagare1", "Show participants, 4 participants".

    Ren funktion, för DOM:en går inte att testa utan ett riktigt möte men tolkningen
    går. Hittas ingen siffra returneras None — och då rör ingen vakt boten."""
    if not text:
        return None
    siffror = re.findall(r"\d+", text)
    if not siffror:
        return None
    # Sista siffran: engelska labels har formen "Show participants, 4 participants"
    # där ett eventuellt annat tal (kortkommando, index) står först.
    return int(siffror[-1])


class JoinFel(RuntimeError):
    """Något steg i inträdet gick inte. Meddelandet är avsett att visas för en
    människa i gränssnittet, inte bara hamna i en logg."""


async def _forsta_traff(page, selektorer: list[str], timeout_ms: int = 15000):
    """Prova selektorerna i tur och ordning, i sidan och i alla ramar."""
    per = max(1000, timeout_ms // max(1, len(selektorer)))
    for sel in selektorer:
        try:
            el = page.locator(sel).first
            await el.wait_for(state="visible", timeout=per)
            return el
        except Exception:  # noqa: BLE001 — nästa selektor, inte ett fel än
            pass
    for frame in page.frames:
        for sel in selektorer:
            try:
                el = frame.locator(sel).first
                await el.wait_for(state="visible", timeout=1500)
                return el
            except Exception:  # noqa: BLE001
                pass
    return None


async def _vanta_aktiverad(el, timeout_ms: int = 30000) -> bool:
    """Teams "Anslut nu" finns i DOM:en men ligger `disabled` tills klienten
    registrerat ett visningsnamn och hunnit initiera media. `wait_for(visible)`
    ar darfor INTE nog — en disabled knapp ar fullt synlig, och ett klick pa den
    timeoutar efter 30 s med "locator resolved to <button disabled ...>".
    Det var det som stoppade forsta riktiga e2e-forsoket."""
    slut = asyncio.get_event_loop().time() + timeout_ms / 1000
    while asyncio.get_event_loop().time() < slut:
        try:
            if await el.is_enabled():
                return True
        except Exception:  # noqa: BLE001 — elementet kan bytas ut under tiden
            pass
        await asyncio.sleep(0.5)
    return False


class Motesklient:
    """Livscykeln för ett möte: starta webbläsare → joina → vänta på insläpp →
    säg vad du gör → var kvar tills mötet slutar eller någon stoppar dig."""

    def __init__(self, lank: str, visningsnamn: str, bilddir: str, headless: bool = False) -> None:
        self.lank = lank
        self.visningsnamn = visningsnamn
        self.bilddir = bilddir
        self.headless = headless
        self.senaste_narvarotraff: str | None = None
        self._pw = None
        self.browser = None
        self.page = None

    async def _bild(self, namn: str) -> None:
        """Skärmbild för felsökning. Bilden kan innehålla mötesinnehåll och ligger
        i sessionens katalog — den städas med sessionen."""
        if not self.page:
            return
        try:
            os.makedirs(self.bilddir, exist_ok=True)
            await self.page.screenshot(path=os.path.join(self.bilddir, f"{namn}.png"))
        except Exception:  # noqa: BLE001
            pass

    async def starta(self) -> None:
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        self.browser = await self._pw.chromium.launch(headless=self.headless, args=CHROMIUM_FLAGGOR)
        ctx = await self.browser.new_context(
            permissions=["microphone"],
            locale="sv-SE",
            viewport={"width": 1280, "height": 720},
        )
        self.page = await ctx.new_page()

    async def joina(self) -> None:
        """Navigera → prejoin → stäng av mikrofon och kamera → anslut."""
        await self.page.goto(self.lank, wait_until="domcontentloaded", timeout=60000)

        knapp = await _forsta_traff(self.page, SEL_FORTSATT_I_WEBBLASAREN, 20000)
        if knapp:
            await knapp.click()
            await asyncio.sleep(3)

        falt = await _forsta_traff(self.page, SEL_NAMNFALT, 30000)
        if not falt:
            await self._bild("fel-namnfalt")
            raise JoinFel(
                "Hittade inget namnfält i Teams prejoin-vy. Antingen tillåter mötet "
                "inte anonyma deltagare, eller så har Teams bytt gränssnitt — se "
                "skärmbilden fel-namnfalt.png i sessionens katalog."
            )
        # `fill()` satter vardet utan riktiga tangenthandelser. Teams prejoin ar en
        # React-vy som haller join-knappen disabled tills den sett input/keyup —
        # darfor klick + type med delay, och en blur som committar faltet.
        await falt.click()
        await falt.fill("")
        await falt.type(self.visningsnamn, delay=15)
        try:
            await self.page.keyboard.press("Tab")
        except Exception:  # noqa: BLE001
            pass

        # MIKROFONEN av — attrappmikrofonen får aldrig sända in i mötet.
        #
        # KAMERAN rörs INTE längre. Tidigare försökte vi stänga av den; den
        # avstängningen fungerade ändå inte, och resultatet blev att Chromiums
        # gröna testbild med en roterande cirkel sändes in i mötet. Nu sänder
        # attrappkameran i stället en stillastående ruta som säger vad boten är
        # (se CHROMIUM_FLAGGOR). Att boten SYNS är inte en eftergift — det är
        # samma princip som regel 1 och 2: den ska aldrig smyga.
        for selektorer in (SEL_MIKROFON,):
            el = await _forsta_traff(self.page, selektorer, 4000)
            if el:
                try:
                    if (await el.get_attribute("aria-pressed")) == "true" or \
                       (await el.get_attribute("aria-checked")) == "true":
                        await el.click()
                except Exception:  # noqa: BLE001 — icke-kritiskt, vi är ändå mutade i lobbyn
                    pass

        join = await _forsta_traff(self.page, SEL_JOINA, 15000)
        if not join:
            await self._bild("fel-joinknapp")
            raise JoinFel("Hittade ingen 'Anslut nu'-knapp — se fel-joinknapp.png.")
        if not await _vanta_aktiverad(join, 30000):
            await self._bild("fel-joinknapp")
            raise JoinFel(
                "'Anslut nu'-knappen forblev inaktiv. Teams laser upp den forst nar "
                "ett visningsnamn registrerats och media initierats — se "
                "fel-joinknapp.png i sessionens katalog."
            )
        await join.click()

    async def vanta_pa_inslapp(self, timeout_sek: int) -> bool:
        """Står i lobbyn tills någon släpper in. Returnerar False om ingen gör det
        — det är inte ett fel, det är ett svar: mötet ville inte ha boten."""
        slut = asyncio.get_event_loop().time() + timeout_sek
        while asyncio.get_event_loop().time() < slut:
            if await _forsta_traff(self.page, SEL_I_MOTET, 3000):
                return True
            await asyncio.sleep(2)
        await self._bild("fel-lobby-timeout")
        return False

    async def skriv_i_chatten(self, text: str) -> bool:
        """Berätta i mötet vad boten gör. Bäst-möjligt: misslyckas det ska mötet
        inte avbrytas, men det ska synas i sessionen att det inte gick."""
        try:
            knapp = await _forsta_traff(self.page, SEL_CHATTKNAPP, 6000)
            if knapp:
                await knapp.click()
                await asyncio.sleep(2)
            falt = await _forsta_traff(self.page, SEL_CHATTFALT, 8000)
            if not falt:
                # Regel 2 (boten sager i motet vad den gor) ar den enda av de tre
                # som kan falla tyst. Forsta riktiga e2e gav chatt_meddelad=False
                # utan nagot att felsoka pa — darfor en bild aven har.
                await self._bild("fel-chatt")
                return False
            await falt.click()
            await falt.type(text, delay=8)
            await self.page.keyboard.press("Enter")
            return True
        except Exception:  # noqa: BLE001
            return False

    async def motet_ar_avslutat(self) -> bool:
        """True bara nar Teams visar post-motesvyn — alltsa nar motet avslutats
        for alla eller boten kastats ut. Att arrangoren lamnar syns INTE har;
        det fallet fangas av tystnadsvakten i session.py."""
        try:
            for sel in SEL_MOTET_SLUT:
                try:
                    await self.page.locator(sel).first.wait_for(state="visible", timeout=600)
                    return True
                except Exception:  # noqa: BLE001
                    continue
        except Exception:  # noqa: BLE001
            pass
        return False

    async def ar_kvar_i_motet(self) -> bool:
        """OBS: vid forsta riktiga motet fortsatte boten spela in i sex minuter
        efter att arrangoren stangt motet — nagot i SEL_I_MOTET matchade
        fortfarande. `senaste_narvarotraff` sparar vilken selektor det var, sa
        att nasta korning gar att felsoka utan att gissa. Det ar en selektor-
        strang, inte motesinnehall, och kan darfor loggas fritt."""
        try:
            for sel in SEL_I_MOTET:
                try:
                    await self.page.locator(sel).first.wait_for(state="visible", timeout=800)
                    self.senaste_narvarotraff = sel
                    return True
                except Exception:  # noqa: BLE001
                    continue
            self.senaste_narvarotraff = None
            return False
        except Exception:  # noqa: BLE001
            return False

    async def antal_deltagare(self) -> int | None:
        """Hur många är i mötet just nu, boten inräknad. None = går inte att läsa.

        FAIL-OPEN med flit: kan siffran inte läsas händer ingenting. Att lämna ett
        pågående möte av misstag är värre än att sitta kvar för länge — det första
        förstör ett transkript någon behöver, det andra kostar CPU."""
        if not self.page:
            return None
        for sel in SEL_DELTAGARKNAPP:
            try:
                el = self.page.locator(sel).first
                await el.wait_for(state="attached", timeout=600)
                for attr in ("aria-label", "title", "data-tid-count"):
                    if (n := tolka_antal(await el.get_attribute(attr))) is not None:
                        return n
                if (n := tolka_antal((await el.inner_text())[:60])) is not None:
                    return n
            except Exception:  # noqa: BLE001
                continue
        return None

    async def lamna(self) -> None:
        try:
            el = await _forsta_traff(self.page, SEL_I_MOTET, 3000)
            if el:
                await el.click()
                await asyncio.sleep(2)
        except Exception:  # noqa: BLE001
            pass
        for stang in (self.browser, self._pw):
            try:
                if stang:
                    await (stang.close() if stang is self.browser else stang.stop())
            except Exception:  # noqa: BLE001
                pass
        self.browser = self._pw = self.page = None
