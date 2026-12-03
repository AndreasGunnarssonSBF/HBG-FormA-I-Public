"""Knappen "Skicka till Fixa" (2026-11-20): skripttaggen läggs in i policys HTML-sidor,
men JSON och strömmar lämnas orörda."""
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.testclient import TestClient

from app.fixa_knapp import FIXA_SKRIPT, FixaKnappMiddleware, lagg_in

app = FastAPI()
app.add_middleware(FixaKnappMiddleware)


@app.get("/sida")
def sida():
    return HTMLResponse("<html><body><h1>Bevakning</h1></body></html>")


@app.get("/trasig")
def trasig():
    return HTMLResponse("<html><body>Oj</body></html>", status_code=500)


@app.get("/json")
def json_():
    return JSONResponse({"html": "</body>"})


@app.get("/strom")
def strom():
    return StreamingResponse(iter([b"data: a\n\n", b"data: b\n\n"]), media_type="text/event-stream")


c = TestClient(app)


def test_html_far_skriptet_sist_och_ratt_langd():
    r = c.get("/sida")
    assert r.text.endswith(FIXA_SKRIPT.decode() + "</body></html>")
    assert int(r.headers["content-length"]) == len(r.content)
    assert 'name="fixa-fel"' not in r.text          # ingen knapp när allt fungerar


def test_serverfel_visar_knappen_direkt():
    r = c.get("/trasig")
    assert r.status_code == 500 and 'name="fixa-fel"' in r.text


def test_json_och_strommar_lamnas_orerda():
    assert c.get("/json").json() == {"html": "</body>"}
    assert c.get("/strom").text == "data: a\n\ndata: b\n\n"


def test_ingen_dubblering():
    en = lagg_in(b"<body>x</body>", 200)
    assert lagg_in(en, 200) == en
