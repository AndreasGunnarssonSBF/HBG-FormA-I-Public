"""Filer som webbläsaren aldrig fått får inte raderas av ett bygge (2026-10-21).

Hennes arenden.json (515 kB) var över gränsen för vad "fortsätt redigera" lämnar ut. Första
ändringen raderade den, appen fick 404 och lagningsloopen skrev en tom fil.
"""
import os

from app.config import settings
from app.routers import manage
from app import generate


def _filer(pid, filer):
    root = manage._src_dir(pid)
    for rel, data in filer.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
    return root


def _pf(path, content):
    return manage.PublishFile(path=path, content=content, encoding="utf8")


def test_stor_datafil_och_binarfil_overlever_ett_bygge_utan_dem():
    stor = b"[" + b'{"id":1},' * 70_000 + b'{"id":2}]'
    assert len(stor) > manage._SRC_MAX_FIL
    root = _filer("osyn-a", {"public/arenden.json": stor, "public/font.woff2": b"\x00\x01binar",
                             "src/main.js": b"gammal"})
    manage._write_source("osyn-a", [_pf("index.html", "<div></div>"), _pf("src/main.js", "ny")])
    assert open(os.path.join(root, "public/arenden.json"), "rb").read() == stor
    assert open(os.path.join(root, "public/font.woff2"), "rb").read() == b"\x00\x01binar"
    assert open(os.path.join(root, "src/main.js")).read() == "ny"


def test_vanlig_liten_fil_som_inte_skickas_forsvinner_fortfarande():
    root = _filer("osyn-b", {"src/gammal.js": b"x"})
    manage._write_source("osyn-b", [_pf("index.html", "<div></div>")])
    assert not os.path.exists(os.path.join(root, "src/gammal.js"))


def test_datafil_som_krymper_till_en_braakdel_skrivs_inte_over():
    data = b"[" + b'{"id":1},' * 5_000 + b'{"id":2}]'
    root = _filer("osyn-c", {"public/arenden.json": data})
    manage._write_source("osyn-c", [_pf("index.html", "<div></div>"), _pf("public/arenden.json", "[]")])
    assert open(os.path.join(root, "public/arenden.json"), "rb").read() == data


def test_datafil_som_andras_rimligt_skrivs():
    root = _filer("osyn-d", {"public/data.json": b'[{"a":1}]'})
    manage._write_source("osyn-d", [_pf("index.html", "<div></div>"), _pf("public/data.json", '[{"a":2}]')])
    assert open(os.path.join(root, "public/data.json")).read() == '[{"a":2}]'


def test_byggprompten_forbjuder_tomma_datafiler():
    for lane in (False, True):
        assert "Skriv dem ALDRIG ut, inte ens tomma" in generate._system_prompt(lane)
