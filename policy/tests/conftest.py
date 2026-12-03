"""Gör testsviten körbar UTANFÖR containern (dev-datorer, CI).

app.main skapar kataloger vid import (settings.projects_dir m.fl., default
/app/...). På en maskin utan /app kraschar då redan test-INSAMLINGEN med
PermissionError. Denna conftest pekar om katalogerna till en tempkatalog
INNAN app-modulerna importeras. Befintliga miljövariabler respekteras
(setdefault), så containerkörning påverkas inte.
"""
import os
import tempfile

# Testerna körs som en påhittad kommun (paketeringen fas 2, 2026-12-03): inga riktiga adresser
# eller namn i testerna, och koden får visa att den inte förutsätter en viss kommun. Testerna av
# standardvärdena (test_adresser_profil.py, test_kommunprofil.py) tömmer variablerna själva.
os.environ.setdefault("FORMAI_ORG_NAMN", "Exempelby kommun")
os.environ.setdefault("FORMAI_ORG_ORT", "Exempelby")
os.environ.setdefault("FORMAI_MEJLDOMANER", "exempelby.se")

_tmp = tempfile.mkdtemp(prefix="policy-tests-")
os.environ.setdefault("PROJECTS_DIR", os.path.join(_tmp, "projekt"))
os.environ.setdefault("RAG_DIR", os.path.join(_tmp, "rag"))

# Mallar/klassning: peka på repots config/ så testerna ser de riktiga filerna.
_repo_config = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "config")
)
os.environ.setdefault("CONFIG_DIR", _repo_config)

# Driftlägets hälsovakt (halsa.py) startar en tråd som anropar riktiga tjänster.
# I testerna ska den aldrig starta; test_halsa.py kör Vakt-klassen direkt.
os.environ.setdefault("HALSA_VAKT", "av")

# Permanenta admins kommer sedan kommunprofilen (2026-12-03) bara från ADMIN_EMAILS, inte
# från ett standardvärde i koden. Flera äldre tester förutsätter att den här adressen är
# admin; fixturerna byts mot en exempelkommun i paketeringens fas 2.
os.environ.setdefault("ADMIN_EMAILS", "permanent.admin@exempelby.se")
# Intranätet är av utan adress (paketeringen 1b). Testerna förutsätter att det är kopplat;
# test_profil_funktioner.py provar det avstängda läget.
os.environ.setdefault("INTRANET_BASE_URL", "https://intranat.exempel.se")


# --- Delad admin-identitet för tester -----------------------------------------
#
# Flera endpoints kräver admin sedan genomlysningen 2026-09-08 (granskningsflaggor,
# kunskapsmappar). Tester som bara vill LÄSA TILLBAKA ett resultat — t.ex. att
# deploy-grinden skapade en flagga — ska inte behöva bry sig om behörighetsmodellen.
# Fixturen gör anroparen till admin och ger headern att skicka med.
import pytest as _pytest

ADMIN_EMAIL = "test-admin@exempelby.se"
ADMIN_HEADERS = {"X-Auth-Request-Email": ADMIN_EMAIL}


@_pytest.fixture(autouse=True)
def _funktionsgrupper_oppna(tmp_path_factory, monkeypatch):
    """Alla grupper öppna som standard i testerna. Sviten handlar om vad verktygen GÖR och
    anropar dem som vanliga användare; grupperna (2026-11-02) vaktas i test_funktionsgrupper.py,
    som stänger dem genom att definiera om den här fixturen. Egen katalog: vissa tester
    räknar filerna i sin tmp_path."""
    import json
    from app import funktionsgrupper
    from app.config import settings
    fil = tmp_path_factory.mktemp("grupper") / "_funktionsgrupper.json"
    fil.write_text(json.dumps({g["id"]: {"oppen": True} for g in funktionsgrupper.GRUPPER}), encoding="utf-8")
    monkeypatch.setattr(settings, "funktionsgrupper_path", str(fil))


@_pytest.fixture()
def som_admin(monkeypatch):
    """Gör testanroparen till admin. Returnerar headern som ska skickas med.

    Patchar `is_admin` i ALLA app-moduler som bundit namnet. Skälet: modulerna gör
    `from ..admins import is_admin`, vilket skapar en egen bindning — att bara patcha
    källmodulen (eller `_common`) räcker då inte, och testet får en 403-sida i stället
    för sidan det skulle granska. Den fällan kostade en felsökning 2026-09-08."""
    import sys
    for namn, modul in list(sys.modules.items()):
        if namn.startswith("app.") and hasattr(modul, "is_admin"):
            monkeypatch.setattr(modul, "is_admin", lambda e: True, raising=False)
    return ADMIN_HEADERS
