from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Konfiguration via miljövariabler. Sätts i docker-compose (formai-data)."""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Var SQLite-filerna (en per projekt) lagras — montera 'appdata'-volymen hit.
    data_dir: str = "/data"

    # Admin-nyckel för provisionering/radering. Tom = admin-endpoints öppna
    # (endast för lokal test — sätt alltid i drift).
    master_key: str = ""

    # Kräv projektnyckel (X-Project-Key) för dataåtkomst. Sandboxen (F-40) injicerar
    # projektets nyckel så en app bara når sitt eget datalager. Sätt false för lokal test.
    require_project_key: bool = True


settings = Settings()
