"""Knappen "Skicka till Fixa" på policys egna sidor (2026-11-20).

Knappen syns BARA när något går fel. Logiken finns i ett enda skript,
`/app/_vendor/fixa-knapp.js` (app-sandbox), som också används i Forma och i byggda appar.
Här läggs bara skripttaggen in sist i varje HTML-sida som policy svarar med. Svarar sidan
med ett serverfel (5xx) läggs också `<meta name="fixa-fel">` in, så att knappen visas direkt.

Ren ASGI-middleware: bara svar med `text/html` buffras och ändras. Allt annat — JSON,
SSE-strömmar (`text/event-stream`), filer — passerar orört och ostört.
"""
from __future__ import annotations

FIXA_SKRIPT = b'<script src="/app/_vendor/fixa-knapp.js" defer></script>'


def lagg_in(html: bytes, status: int) -> bytes:
    if FIXA_SKRIPT in html:
        return html
    tillagg = FIXA_SKRIPT
    if status >= 500:
        tillagg = (f'<meta name="fixa-fel" content="Sidan svarade med serverfel {status}">'
                   .encode() + tillagg)
    i = html.lower().rfind(b"</body>")
    return html[:i] + tillagg + html[i:] if i != -1 else html + tillagg


class FixaKnappMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start: dict | None = None
        delar: list[bytes] = []
        html = False

        async def skicka(msg):
            nonlocal start, html
            if msg["type"] == "http.response.start":
                ct = b""
                for k, v in msg.get("headers", []):
                    if k.lower() == b"content-type":
                        ct = v.lower()
                html = ct.startswith(b"text/html")
                if not html:
                    await send(msg)
                    return
                start = msg
                return
            if msg["type"] == "http.response.body" and html:
                delar.append(msg.get("body", b""))
                if msg.get("more_body"):
                    return
                body = lagg_in(b"".join(delar), start["status"])
                headers = [(k, v) for k, v in start.get("headers", [])
                           if k.lower() != b"content-length"]
                headers.append((b"content-length", str(len(body)).encode()))
                await send({**start, "headers": headers})
                await send({"type": "http.response.body", "body": body, "more_body": False})
                return
            await send(msg)

        await self.app(scope, receive, skicka)
