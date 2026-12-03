"""Enhetstester för observability-loggen (B8). Offline, inga beroenden."""
from app import obslog


def test_log_event_returns_id_and_appears_in_recent():
    eid = obslog.log_event("build", app_id="abc", stage="vite-build", message="boom")
    assert isinstance(eid, str) and len(eid) == 10
    ev = next((e for e in obslog.recent(limit=50) if e["id"] == eid), None)
    assert ev is not None
    assert ev["kind"] == "build" and ev["app_id"] == "abc" and ev["stage"] == "vite-build"


def test_recent_filters_by_level():
    obslog.log_event("generate", level="warn", message="bara en varning")
    eid = obslog.log_event("generate", level="error", message="riktigt fel")
    errors = obslog.recent(limit=50, level="error")
    assert any(e["id"] == eid for e in errors)
    assert all(e["level"] == "error" for e in errors)


def test_secret_is_masked():
    eid = obslog.log_event("client", message="Bearer sk-abcdef1234567890 läckte")
    ev = next(e for e in obslog.recent(limit=50) if e["id"] == eid)
    assert "sk-abcdef1234567890" not in ev["message"]
    assert "«maskad»" in ev["message"]


def test_message_truncated():
    eid = obslog.log_event("client", message="x" * 5000)
    ev = next(e for e in obslog.recent(limit=50) if e["id"] == eid)
    assert len(ev["message"]) <= 600


def test_ring_buffer_caps_at_200():
    for i in range(250):
        obslog.log_event("build", message=f"event {i}")
    # recent() klampar till max 200 även om man ber om fler.
    assert len(obslog.recent(limit=1000)) <= 200
