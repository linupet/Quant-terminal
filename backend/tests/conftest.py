from pathlib import Path

import pytest

from quant_terminal.settings import Settings, get_settings

SETTINGS_ENV = (
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "TIINGO_API_KEY",
    "SEC_USER_AGENT",
    "DATA_DIR",
    "QT_DATABASE_URL",
    "GIT_COMMIT",
)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Varje test körs utan utvecklarens .env och miljövariabler."""
    for name in SETTINGS_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        postgres_user="test",
        postgres_password="hemligt",  # noqa: S106  # pragma: allowlist secret
        postgres_db="test",
    )
