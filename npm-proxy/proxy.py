"""npm-proxy – byggens enda väg ut (T-4, andra delen, 2026-11-22).

build-net är `internal: true`: byggcontainrarna (buildbox) når ingenting utanför nätet.
Det enda de når är den här proxyn, som också sitter på `npm-ut-net` (en vanlig bridge med
internet). Förut hade build-net internet, och ett bygge med illasinnad kod (till exempel
i en vite-konfiguration eller ett npm-paket) kunde skicka appens källkod vart som helst.

Proxyn släpper bara igenom HTTPS-tunnlar (CONNECT) till en fast lista värdar på port 443,
i dag bara registry.npmjs.org. TLS går hela vägen mellan npm och registret: proxyn ser
värdnamnet men aldrig innehållet, och den kan inte ändra paketen (npm kontrollerar dessutom
integrity-hashen). Allt annat får 403 och loggas som NEKAT: vanlig HTTP, andra metoder,
andra värdar, andra portar och IP-adresser.

Mätt 2026-11-22 före bytet: alla 678 `resolved` i apparnas package-lock.json pekar på
registry.npmjs.org, och inga appar har git-, URL- eller fil-beroenden.

Bara standardbiblioteket, så det finns inga beroenden att hålla uppdaterade.
"""
from __future__ import annotations

import asyncio
import os
import re
import time

TILLATNA = frozenset(
    v.strip().lower().rstrip(".")
    for v in os.environ.get("NPM_PROXY_TILLATNA", "registry.npmjs.org").split(",")
    if v.strip()
)
PORT = int(os.environ.get("NPM_PROXY_PORT", "3128"))
MAX_SAMTIDIGA = int(os.environ.get("NPM_PROXY_MAX", "256"))
MAX_HUVUD = 8192          # en CONNECT-förfrågan är några hundra byte
HUVUD_TIDSGRANS = 10      # sekunder att skicka förfrågan
ANSLUT_TIDSGRANS = 15     # sekunder att nå registret
TOMGANG = 120             # sekunder utan trafik åt något håll → tunneln stängs
BIT = 65536

CONNECT = re.compile(rb"^CONNECT ([A-Za-z0-9.-]{1,253}):(\d{1,5}) HTTP/1\.[01]\r\n")

_aktiva = 0


def bedom(huvud: bytes) -> tuple[str | None, str]:
    """Avgör en förfrågan utan att röra nätet. Svar: (värd, "") eller (None, skäl)."""
    m = CONNECT.match(huvud)
    if not m:
        forsta = huvud.split(b"\r\n", 1)[0][:80].decode("latin-1", "replace")
        return None, f"inte CONNECT: {forsta!r}"
    vard = m.group(1).decode("ascii").lower().rstrip(".")
    port = int(m.group(2))
    if port != 443:
        return None, f"port {port} ({vard})"
    if vard not in TILLATNA:
        return None, f"värd {vard}"
    return vard, ""


def mal(vard: str) -> tuple[str, int]:
    """Vart tunneln går. En egen funktion så att testerna kan peka om den."""
    return vard, 443


def _svar(kod: int, text: str) -> bytes:
    kropp = (text + "\n").encode()
    return (f"HTTP/1.1 {kod} {text}\r\nContent-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(kropp)}\r\nConnection: close\r\n\r\n").encode() + kropp


def _logg(text: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {text}", flush=True)


async def _pumpa(r: asyncio.StreamReader, w: asyncio.StreamWriter, senast: list[float]) -> int:
    """Kopiera ett håll tills EOF. Stänger när ingen trafik gått åt något håll på TOMGANG s."""
    antal = 0
    try:
        while True:
            try:
                data = await asyncio.wait_for(r.read(BIT), timeout=5)
            except asyncio.TimeoutError:
                if time.monotonic() - senast[0] > TOMGANG:
                    break
                continue
            if not data:
                break
            senast[0] = time.monotonic()
            antal += len(data)
            w.write(data)
            await w.drain()
        if w.can_write_eof():
            w.write_eof()
    except (ConnectionError, OSError):
        pass
    return antal


async def _stang(w: asyncio.StreamWriter) -> None:
    try:
        w.close()
        await asyncio.wait_for(w.wait_closed(), timeout=5)
    except Exception:
        pass


async def hantera(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    global _aktiva
    fran = (w.get_extra_info("peername") or ("?",))[0]
    if _aktiva >= MAX_SAMTIDIGA:
        _logg(f"FULLT {fran} ({_aktiva} tunnlar)")
        w.write(_svar(503, "Service Unavailable"))
        await _stang(w)
        return
    _aktiva += 1
    ut_w = None
    try:
        try:
            huvud = await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), timeout=HUVUD_TIDSGRANS)
        except asyncio.IncompleteReadError as e:
            if not e.partial:
                return      # anslöt och stängde utan att skicka något: hälsokontrollen, inte ett försök
            _logg(f"NEKAT {fran}: ofullständig förfrågan")
            w.write(_svar(400, "Bad Request"))
            return
        except (asyncio.TimeoutError, asyncio.LimitOverrunError, ConnectionError):
            _logg(f"NEKAT {fran}: ofullständig förfrågan")
            w.write(_svar(400, "Bad Request"))
            return
        if len(huvud) > MAX_HUVUD:
            _logg(f"NEKAT {fran}: för stort huvud")
            w.write(_svar(400, "Bad Request"))
            return
        vard, skal = bedom(huvud)
        if vard is None:
            _logg(f"NEKAT {fran}: {skal}")
            w.write(_svar(403, "Forbidden"))
            return
        try:
            ut_r, ut_w = await asyncio.wait_for(asyncio.open_connection(*mal(vard)),
                                                timeout=ANSLUT_TIDSGRANS)
        except (asyncio.TimeoutError, OSError) as e:
            _logg(f"FEL {fran} → {vard}: {type(e).__name__}")
            w.write(_svar(502, "Bad Gateway"))
            return
        w.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await w.drain()
        start = time.monotonic()
        senast = [start]
        upp, ned = await asyncio.gather(_pumpa(r, ut_w, senast), _pumpa(ut_r, w, senast))
        _logg(f"TILLÅTET {fran} → {vard} ({upp} B upp, {ned} B ned, {time.monotonic() - start:.1f} s)")
    finally:
        _aktiva -= 1
        if ut_w is not None:
            await _stang(ut_w)
        await _stang(w)


async def starta(vard: str = "0.0.0.0", port: int = PORT) -> asyncio.base_events.Server:
    return await asyncio.start_server(hantera, vard, port, limit=BIT)


async def main() -> None:
    server = await starta()
    _logg(f"npm-proxy lyssnar på :{PORT}; tillåtna värdar: {', '.join(sorted(TILLATNA))}")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
