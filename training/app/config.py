from pydantic_settings import BaseSettings, SettingsConfigDict

from . import adresser


class Settings(BaseSettings):
    """Konfiguration för utbildningstjänsten (egen adress: utbildning.<domän>).

    Adresserna härleds ur FORMAI_DOMAIN (se adresser.py) men kan fortfarande
    överstyras var för sig med FORMA_URL / SELF_URL om någon behöver det."""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Var avklarade utbildningar lagras (montera en volym hit). Tom = data/_training.json
    store_path: str = "/app/data/_training.json"

    # Vilket spår som krävs för att låsa upp FormA(I).
    required_track: str = "byggare"

    # Dit användaren skickas EFTER avklarad utbildning (FormA(I)).
    forma_url: str = adresser.FORMA

    # Tjänstens egen publika adress (för grindens redirect).
    self_url: str = adresser.UTBILDNING

    # Hur länge en avklarad utbildning gäller innan den måste göras om.
    # 365 = ett år. 0 = ingen förfallotid (inom samma innehållsversion).
    valid_days: int = 365

    # Kommaseparerade mejladresser som slipper grinden. Finns för att den som
    # driftsätter/felsöker inte ska låsa ut sig själv medan utbildningen rullas ut.
    # Håll listan kort — varje undantag är ett hål i grinden.
    gate_exempt: str = ""

    # Nya onboardingen (utvecklarpaketet 2026-11-09): utbildningen i FormA(I) i stället för
    # här. "av" = gamla flödet för alla. "forhandsvisning" = bara adresserna i
    # onboarding_forhandsvisning (texterna är inte juridiskt granskade). "pa" = alla.
    onboarding_v2: str = "av"
    # Policy äger admin-listan (för /completions).
    policy_url: str = "http://policy:8000"
    onboarding_forhandsvisning: str = ""

    @property
    def exempt_users(self) -> set[str]:
        return {e.strip().lower() for e in self.gate_exempt.split(",") if e.strip()}

    def onboarding_v2_for(self, user: str) -> bool:
        lage = self.onboarding_v2.strip().lower()
        if lage == "pa":
            return True
        if lage != "forhandsvisning":
            return False
        lista = {e.strip().lower() for e in self.onboarding_forhandsvisning.split(",") if e.strip()}
        return (user or "").strip().lower() in lista


settings = Settings()
