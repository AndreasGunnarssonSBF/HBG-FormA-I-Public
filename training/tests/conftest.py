"""Pekar lagringen till en tempkatalog innan app-modulerna importeras (samma
mönster som policy-tjänstens conftest), så testerna kan köras utanför containern."""
import os
import tempfile

# Testerna körs som en påhittad kommun (paketeringen fas 2, 2026-12-03): inga riktiga adresser
# eller namn i testerna, och koden får visa att den inte förutsätter en viss kommun. Testerna av
# standardvärdena (test_adresser_profil.py, test_kommunprofil.py) tömmer variablerna själva.
os.environ.setdefault("FORMAI_ORG_NAMN", "Exempelby kommun")
os.environ.setdefault("FORMAI_ORG_ORT", "Exempelby")
os.environ.setdefault("FORMAI_MEJLDOMANER", "exempelby.se")

_tmp = tempfile.mkdtemp(prefix="training-tests-")
os.environ.setdefault("STORE_PATH", os.path.join(_tmp, "_training.json"))
