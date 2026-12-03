"""npm-proxy (T-4, andra delen): bara HTTPS-tunnlar till registry.npmjs.org släpps igenom.

Testerna kör utan nät: "registret" är en lokal server på 127.0.0.1 som proxyn pekas om
till via `mal()`. Allt annat ska nekas innan proxyn ens försöker ansluta någonstans.
"""
import asyncio

import pytest

import proxy


@pytest.mark.parametrize("huvud", [
    b"CONNECT registry.npmjs.org:443 HTTP/1.1\r\nHost: registry.npmjs.org:443\r\n\r\n",
    b"CONNECT REGISTRY.npmjs.org.:443 HTTP/1.0\r\n\r\n",
])
def test_registret_tillats(huvud):
    assert proxy.bedom(huvud) == ("registry.npmjs.org", "")


@pytest.mark.parametrize("huvud", [
    b"GET http://registry.npmjs.org/react HTTP/1.1\r\n\r\n",          # vanlig HTTP
    b"POST http://evil.example/ HTTP/1.1\r\n\r\n",
    b"CONNECT evil.example:443 HTTP/1.1\r\n\r\n",                      # annan värd
    b"CONNECT registry.npmjs.org.evil.example:443 HTTP/1.1\r\n\r\n",   # suffix
    b"CONNECT evilregistry.npmjs.org:443 HTTP/1.1\r\n\r\n",
    b"CONNECT registry.npmjs.org:80 HTTP/1.1\r\n\r\n",                 # annan port
    b"CONNECT registry.npmjs.org:22 HTTP/1.1\r\n\r\n",
    b"CONNECT 104.16.0.35:443 HTTP/1.1\r\n\r\n",                       # IP-adress
    b"CONNECT [::1]:443 HTTP/1.1\r\n\r\n",
    b"CONNECT litellm:4000 HTTP/1.1\r\n\r\n",                          # intern tjänst
    b"CONNECT registry.npmjs.org:443 HTTP/2\r\n\r\n",
    b"CONNECT registry.npmjs.org:443\r\n\r\n",
    b"",
])
def test_allt_annat_nekas(huvud):
    vard, skal = proxy.bedom(huvud)
    assert vard is None and skal


def test_bara_registret_ar_tillatet_som_standard():
    assert proxy.TILLATNA == frozenset({"registry.npmjs.org"})


def _kor(korutin):
    return asyncio.run(asyncio.wait_for(korutin, timeout=20))


async def _med_proxy(monkeypatch, fn):
    """Starta ett ekande "register" och proxyn på slumpade portar, kör fn(proxyport)."""
    async def eko(r, w):
        while data := await r.read(1024):
            w.write(b"eko:" + data)
            await w.drain()
        w.close()

    register = await asyncio.start_server(eko, "127.0.0.1", 0)
    rport = register.sockets[0].getsockname()[1]
    forsok = []

    def mal(vard):
        forsok.append(vard)
        return "127.0.0.1", rport

    monkeypatch.setattr(proxy, "mal", mal)
    server = await proxy.starta("127.0.0.1", 0)
    try:
        return await fn(server.sockets[0].getsockname()[1]), forsok
    finally:
        server.close()
        register.close()


async def _fraga(port, huvud, efter=b""):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(huvud)
    await w.drain()
    svar = await r.readuntil(b"\r\n\r\n")
    data = b""
    if svar.startswith(b"HTTP/1.1 200") and efter:
        w.write(efter)
        await w.drain()
        data = await r.readexactly(len(b"eko:") + len(efter))
    w.close()
    return svar, data


def test_tunneln_till_registret_fungerar(monkeypatch):
    (svar, data), forsok = _kor(_med_proxy(monkeypatch, lambda p: _fraga(
        p, b"CONNECT registry.npmjs.org:443 HTTP/1.1\r\n\r\n", b"hej")))
    assert svar.startswith(b"HTTP/1.1 200")
    assert data == b"eko:hej"
    assert forsok == ["registry.npmjs.org"]


@pytest.mark.parametrize("huvud", [
    b"CONNECT evil.example:443 HTTP/1.1\r\n\r\n",
    b"GET http://evil.example/ HTTP/1.1\r\nHost: evil.example\r\n\r\n",
    b"CONNECT registry.npmjs.org:80 HTTP/1.1\r\n\r\n",
])
def test_nekad_forfragan_far_403_och_ansluter_aldrig(monkeypatch, huvud):
    (svar, _), forsok = _kor(_med_proxy(monkeypatch, lambda p: _fraga(p, huvud)))
    assert svar.startswith(b"HTTP/1.1 403")
    assert forsok == []          # proxyn försökte inte ens nå någon värd


def test_halsokontrollen_loggas_inte(monkeypatch, capsys):
    """Hälsokontrollen ansluter och stänger. Det ska inte se ut som ett nekat försök i loggen."""
    async def fn(port):
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.close()
        await asyncio.sleep(0.2)
        r2, w2 = await asyncio.open_connection("127.0.0.1", port)
        w2.write(b"CONNECT regi")          # avbruten förfrågan: ska loggas
        w2.write_eof()
        await r2.read()
        w2.close()

    _kor(_med_proxy(monkeypatch, fn))
    ut = capsys.readouterr().out
    assert ut.count("NEKAT") == 1 and "ofullständig" in ut


def test_registret_svarar_inte_ger_502(monkeypatch):
    async def fn(port):
        return await _fraga(port, b"CONNECT registry.npmjs.org:443 HTTP/1.1\r\n\r\n")

    async def kor():
        monkeypatch.setattr(proxy, "mal", lambda vard: ("127.0.0.1", 1))   # ingen lyssnar
        server = await proxy.starta("127.0.0.1", 0)
        try:
            return await fn(server.sockets[0].getsockname()[1])
        finally:
            server.close()

    svar, _ = _kor(kor())
    assert svar.startswith(b"HTTP/1.1 502")
