"""Tester för app-sandboxens register (F-40)."""
import time

from app.registry import Registry


def test_upsert_get_list(tmp_path):
    r = Registry(str(tmp_path / "reg.db"))
    a = r.upsert("min-app", "Min app", "pk_123")
    assert a["status"] == "active" and a["title"] == "Min app" and a["project_key"] == "pk_123"
    assert r.get("min-app")["project_id"] == "min-app"
    assert len(r.list()) == 1
    assert len(r.list("active")) == 1 and r.list("archived") == []


def test_upsert_idempotent_keeps_key(tmp_path):
    r = Registry(str(tmp_path / "reg.db"))
    r.upsert("a", "A", "pk_1")
    # Andra publiceringen utan ny nyckel ska behålla den gamla:
    a = r.upsert("a", "A v2", None)
    assert a["project_key"] == "pk_1" and a["title"] == "A v2"


def test_archive_resume_and_touch(tmp_path):
    r = Registry(str(tmp_path / "reg.db"))
    r.upsert("a", "A", "pk")
    assert r.set_status("a", "archived") is True
    assert r.get("a")["status"] == "archived"
    # Åtkomst (touch) ska auto-återuppta:
    r.touch("a")
    assert r.get("a")["status"] == "active"


def test_sweep_idle(tmp_path):
    r = Registry(str(tmp_path / "reg.db"))
    r.upsert("a", "A", "pk")
    assert r.sweep_idle(ttl_hours=1) == []          # nyss sedd -> inte arkiverad
    archived = r.sweep_idle(ttl_hours=0)            # allt äldre än "nu" -> arkiveras
    assert "a" in archived
    assert r.get("a")["status"] == "archived"


def test_delete(tmp_path):
    r = Registry(str(tmp_path / "reg.db"))
    r.upsert("a", "A", "pk")
    assert r.delete("a") is True
    assert r.get("a") is None
    assert r.delete("a") is False


def test_unsafe_project_id(tmp_path):
    r = Registry(str(tmp_path / "reg.db"))
    a = r.upsert("../../evil", "x", "pk")
    assert ".." not in a["project_id"]
