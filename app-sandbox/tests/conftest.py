"""Gör testsviten körbar utanför containern: app.main skapar registret under
APPS_DIR (default /apps) vid import. Peka om till en tempkatalog INNAN import.
Befintliga miljövariabler respekteras (setdefault)."""
import os
import tempfile

# Testerna körs som en påhittad kommun (paketeringen fas 2, 2026-12-03): inga riktiga adresser
# eller namn i testerna, och koden får visa att den inte förutsätter en viss kommun. Testerna av
# standardvärdena (test_adresser_profil.py, test_kommunprofil.py) tömmer variablerna själva.
os.environ.setdefault("FORMAI_ORG_NAMN", "Exempelby kommun")
os.environ.setdefault("FORMAI_ORG_ORT", "Exempelby")
os.environ.setdefault("FORMAI_MEJLDOMANER", "exempelby.se")

_tmp = tempfile.mkdtemp(prefix="sandbox-tests-")
os.environ.setdefault("APPS_DIR", _tmp)
os.environ.setdefault("MASTER_KEY", "test-admin")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _rod_linje_av(monkeypatch):
    """Sviten har ingen policy-tjänst, och spärren är fail-closed. Röda linjer vaktas i
    test_rod_linje.py, som definierar om den här fixturen."""
    from app import policy_client

    async def _ingen(text, project_id=None):
        return None
    monkeypatch.setattr(policy_client, "rod_linje", _ingen)


@pytest.fixture(autouse=True)
def _publik_klass_av(monkeypatch):
    """Sviten skapar publika appar utan project.md. Klasskravet vaktas i test_publik_klass.py,
    som definierar om den här fixturen."""
    from app._common import reg
    from app.routers import sharing

    monkeypatch.setattr(reg, "far_vara_publik", None)
    monkeypatch.setattr(sharing, "_klass_for_publik", lambda pid: "öppen")
