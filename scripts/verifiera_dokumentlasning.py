#!/usr/bin/env python3
"""Röktest efter driftsättning: läser /transcribe DOKUMENT rätt (Word + text)?

Körs på servern (traefik publicerar 80 på värden, Cloudflare Access sitter i kanten):

    python3 /opt/formai/scripts/verifiera_dokumentlasning.py

Bygger ett minimalt .docx i minnet och postar det + en textfil till /transcribe.
Verifierar att svaret innehåller texten och `method: docx` — dvs. att filen LÄSTES
lokalt i stället för att skickas till taligenkänningen (som svarade obegripligt
innan 2026-08-31). Rör inga volymer och sparar inget.

Exitkod 0 = godkänt, 1 = underkänt.
"""
from __future__ import annotations

import io
import json
import sys
import urllib.request
import uuid
import zipfile

BAS = "http://127.0.0.1"
HOST = "forma.formai.example"
NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(text: str) -> bytes:
    xml = (f'<?xml version="1.0"?><w:document {NS}><w:body>'
           f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def posta(filnamn: str, data: bytes, mimetyp: str) -> dict:
    gräns = "----formai" + uuid.uuid4().hex
    kropp = (
        f"--{gräns}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filnamn}"\r\n'
        f"Content-Type: {mimetyp}\r\n\r\n"
    ).encode() + data + f"\r\n--{gräns}--\r\n".encode()
    req = urllib.request.Request(
        BAS + "/transcribe", data=kropp, method="POST",
        headers={"Host": HOST, "Content-Type": f"multipart/form-data; boundary={gräns}"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def main() -> int:
    fel = 0

    svar = posta("protokoll.docx", docx("Beslut: vi kör vidare med piloten."),
                 "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    ok = svar.get("method") == "docx" and "Beslut: vi kör vidare" in svar.get("text", "")
    print(("OK  " if ok else "FEL ") + f"Word: method={svar.get('method')!r} text={svar.get('text')!r}")
    fel += 0 if ok else 1

    svar = posta("noteringar.txt", "Punkt 1\nPunkt 2".encode(), "text/plain")
    ok = "Punkt 2" in svar.get("text", "")
    print(("OK  " if ok else "FEL ") + f"Text: {svar.get('text')!r}")
    fel += 0 if ok else 1

    print("GODKÄNT" if not fel else f"UNDERKÄNT ({fel} fel)")
    return 1 if fel else 0


if __name__ == "__main__":
    sys.exit(main())
