from fastapi.testclient import TestClient

from app import content, quiz
from app.main import app

client = TestClient(app)
H = {"X-Auth-Request-Email": "anna@exempelby.se"}


def _ratta_svar(track: str, fel: set[str] | None = None) -> dict:
    """Formulärdata med alla svar rätt, utom de fråge-id som listas i `fel`."""
    fel = fel or set()
    data = {"track": track, "ack": "on"}
    for q in quiz.questions(track):
        val = q.correct
        if q.id in fel:
            val = (q.correct + 1) % len(q.options)
        data[f"q_{q.id}"] = str(val)
    return data


def test_health():
    assert client.get("/health").json()["status"] == "ok"


def test_home_renders_tracks():
    r = client.get("/", headers=H)
    assert "Byggare" in r.text and "Granskare" in r.text


def test_gate_fail_closed_without_identity():
    # Ingen identitet → redirect till utbildningen (inte 204).
    r = client.request("GET", "/gate", follow_redirects=False)
    assert r.status_code == 303


def test_gate_blocks_before_training():
    r = client.request("GET", "/gate", headers=H, follow_redirects=False)
    assert r.status_code == 303


# --- kapitelvisningen --------------------------------------------------------

def test_chapters_are_paged_and_clamped():
    total = content.chapter_count("byggare")
    r1 = client.get("/utbildning/byggare", headers=H)
    assert f"Kapitel 1 av {total}" in r1.text
    # Utanför intervallet klampas i stället för att krascha.
    assert f"Kapitel {total} av {total}" in client.get(
        "/utbildning/byggare?k=99", headers=H).text
    assert f"Kapitel 1 av {total}" in client.get(
        "/utbildning/byggare?k=-3", headers=H).text


def test_nine_safeguards_are_taught():
    """De nio säkerhetsanordningarna ska finnas namngivna i kapitel 5."""
    r = client.get("/utbildning/byggare?k=5", headers=H)
    for namn in ["Grinden", "Klassaren", "Stoppskylten", "Kanalväljaren", "Maskeraren",
                 "Kodgranskaren", "Karantänen", "Munkorgen", "Loggboken"]:
        assert namn in r.text, namn


def test_llm_and_hallucination_are_taught():
    r = client.get("/utbildning/byggare?k=2", headers=H)
    assert "språkmodell" in r.text and "hallucination" in r.text.lower()
    assert "prompt-injektion" in r.text.lower()


def test_traffic_light_and_limits_are_taught():
    assert "GRÖN" in client.get("/utbildning/byggare?k=3", headers=H).text
    kap1 = client.get("/utbildning/byggare?k=1", headers=H).text
    assert "kan FormA(I) inte" in kap1


def test_unknown_track_redirects():
    r = client.get("/utbildning/finns-inte", headers=H, follow_redirects=False)
    assert r.status_code == 303


# --- kunskapstestet som grind ------------------------------------------------

def test_quiz_page_does_not_leak_answers():
    r = client.get("/utbildning/byggare/test", headers=H)
    assert "Rätt svar" not in r.text
    for q in quiz.questions("byggare"):
        assert f'name="q_{q.id}"' in r.text


def test_failed_quiz_does_not_grant_access():
    h = {"X-Auth-Request-Email": "carl@exempelby.se"}
    data = {"track": "byggare", "ack": "on"}  # inga svar alls = allt fel
    r = client.post("/test", data=data, headers=h)
    assert r.status_code == 200 and "Inte godkänt" in r.text
    assert client.get("/status", headers=h).json()["has_access"] is False
    assert client.request("GET", "/gate", headers=h,
                          follow_redirects=False).status_code == 303


def test_one_wrong_critical_question_fails_even_with_high_score():
    h = {"X-Auth-Request-Email": "dora@exempelby.se"}
    kritisk = next(q.id for q in quiz.questions("byggare") if q.kritisk)
    r = client.post("/test", data=_ratta_svar("byggare", fel={kritisk}), headers=h)
    assert "Inte godkänt" in r.text
    assert client.get("/status", headers=h).json()["has_access"] is False


def test_passed_quiz_grants_access():
    # Före: ingen access.
    assert client.get("/status", headers=H).json()["has_access"] is False
    r = client.post("/test", data=_ratta_svar("byggare"), headers=H)
    assert r.status_code == 200 and "Godkänt" in r.text
    # Efter: access + grinden släpper igenom (204).
    st = client.get("/status", headers=H).json()
    assert st["has_access"] is True
    assert st["result"]["score"] == st["result"]["total"]
    assert client.request("GET", "/gate", headers=H,
                          follow_redirects=False).status_code == 204


def test_granskare_track_does_not_alone_grant_access():
    h = {"X-Auth-Request-Email": "bo@exempelby.se"}
    client.post("/test", data=_ratta_svar("granskare"), headers=h)
    assert "Godkänt" in client.post("/test", data=_ratta_svar("granskare"),
                                    headers=h).text
    # Granskare räcker inte — byggarspåret krävs för access.
    assert client.get("/status", headers=h).json()["has_access"] is False


def test_quiz_requires_identity():
    r = client.post("/test", data=_ratta_svar("byggare"))
    assert r.status_code == 401


def test_legacy_complete_cannot_unlock():
    """Den gamla kryssrute-vägen får inte längre ge access — bara skicka till testet."""
    h = {"X-Auth-Request-Email": "erik@exempelby.se"}
    r = client.post("/complete", data={"track": "byggare", "ack": "on"}, headers=h,
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/test")
    assert client.get("/status", headers=h).json()["has_access"] is False


def test_completions_admin_list_records_score(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "_ar_admin", lambda u: True)   # listan är bara för admins
    data = client.get("/completions", headers={"X-Auth-Request-Email": "admin@exempelby.se"}).json()
    rec = next(c for c in data["completions"] if c["user"] == "anna@exempelby.se")
    assert rec["total"] == len(quiz.questions("byggare"))


# --- grading-logiken direkt --------------------------------------------------

def test_grade_missing_answer_counts_as_wrong():
    res = quiz.grade("byggare", {})
    assert res["ratt"] == 0 and res["godkand"] is False


def test_grade_pass_threshold():
    track = "byggare"
    total = len(quiz.questions(track))
    assert quiz.required_correct(track) <= total
    # Alla rätt ska ge godkänt.
    svar = {q.id: str(q.correct) for q in quiz.questions(track)}
    res = quiz.grade(track, svar)
    assert res["godkand"] is True and res["ratt"] == total
    # Varje kritisk fråga ska ensam kunna fälla ett annars perfekt resultat.
    for q in quiz.questions(track):
        if not q.kritisk:
            continue
        s = dict(svar)
        s[q.id] = str((q.correct + 1) % len(q.options))
        assert quiz.grade(track, s)["godkand"] is False, q.id


def test_every_track_has_critical_questions():
    for track in content.track_ids():
        qs = quiz.questions(track)
        assert qs, track
        assert any(q.kritisk for q in qs), track
        # Svarsnyckeln måste peka på ett faktiskt alternativ.
        for q in qs:
            assert 0 <= q.correct < len(q.options), q.id
