"""Konfiguration från miljövariabler och `.env`.

Obligatoriska värden saknas -> applikationen vägrar starta (fail fast).
Hemligheter lagras som `SecretStr` så att de aldrig skrivs ut i loggar.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Alla inställningar för backend."""

    model_config = SettingsConfigDict(
        # Rotens .env när man kör från backend/ lokalt; i Docker kommer värdena från compose.
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_user: str = Field(min_length=1)
    postgres_password: SecretStr = Field(min_length=1)
    postgres_db: str = Field(min_length=1)
    postgres_host: str = "localhost"
    postgres_port: int = Field(default=5432, ge=1, le=65535)

    # Ersätter Postgres-adressen, till exempel en SQLite-fil i tester (QT_DATABASE_URL).
    qt_database_url: SecretStr | None = None

    # Krävs först för datasynken i Fas 1.
    tiingo_api_key: SecretStr | None = None
    sec_user_agent: str | None = None

    data_dir: Path = Path("data")

    # Valideringens inställningar (testperiod m.m.). Standard: config/validation.toml.
    validation_file: Path | None = None

    # Git-commit för koden som körs. Sätts vid Docker-bygget (`make up`); lokalt läses git.
    git_commit: str | None = None

    # Schemalagd synk: lokal tid och tidszon (efter amerikansk stängning och Tiingos uppdatering).
    sync_at: str = Field(default="03:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    sync_tz: str = "Europe/Stockholm"

    # Tidszon för tider i utskrifter och loggar (containern kör annars i UTC).
    display_tz: str = "Europe/Stockholm"

    # Värdnamn som API:t svarar på (skydd mot DNS-rebinding, se api/security.py).
    # "backend" är tjänstnamnet i Docker. Sätts som JSON-lista, t.ex. ALLOWED_HOSTS='["localhost"]'.
    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "::1", "backend"]
    )

    @property
    def lake_dir(self) -> Path:
        """Roten för datasjön (Parquet-filer per källa och dataset)."""
        return self.data_dir / "lake"

    @property
    def quality_report_dir(self) -> Path:
        """Kvalitetsrapporter per ögonblicksbild (JSON)."""
        return self.data_dir / "state" / "quality"

    @property
    def sync_status_path(self) -> Path:
        """Statusfil från senaste synk (JSON)."""
        return self.data_dir / "state" / "sync_status.json"

    @property
    def runs_dir(self) -> Path:
        """Resultat per backtestkörning (Parquet), en mapp per körnings-id."""
        return self.data_dir / "runs"

    @property
    def budget_db_path(self) -> Path:
        """SQLite-filen där budgetvakten registrerar anrop mot datakällor."""
        return self.data_dir / "state" / "budget.sqlite"

    @property
    def database_url(self) -> str:
        """Anslutningssträng till Postgres (innehåller lösenordet, logga aldrig)."""
        if self.qt_database_url is not None:
            return self.qt_database_url.get_secret_value()
        password = self.postgres_password.get_secret_value()
        return (
            f"postgresql://{self.postgres_user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    """Läser inställningarna en gång per process."""
    return Settings()
