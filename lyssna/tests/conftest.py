"""Gemensamt för testerna."""
import os

# Testerna körs som en påhittad kommun (paketeringen fas 2, 2026-12-03): inga riktiga adresser
# eller namn i testerna, och koden får visa att den inte förutsätter en viss kommun. Testerna av
# standardvärdena (test_adresser_profil.py, test_kommunprofil.py) tömmer variablerna själva.
os.environ.setdefault("FORMAI_ORG_NAMN", "Exempelby kommun")
os.environ.setdefault("FORMAI_ORG_ORT", "Exempelby")
os.environ.setdefault("FORMAI_MEJLDOMANER", "exempelby.se")
