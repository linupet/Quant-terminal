from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quant_terminal.api.app import create_app
from quant_terminal.data.lake import DataLake
from quant_terminal.data.models import DailyBar
from quant_terminal.db.session import upgrade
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
    "VALIDATION_FILE",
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


# --- Gemensamt för API-testerna (backtester, rapporter) ---

BASE = "http://localhost"  # API:t godkänner bara kända värdnamn (#54)

REPO = Path(__file__).resolve().parents[2]
TICKERS = ["NVDA", "AMD", "AVGO", "TXN", "SMH", "SPY"]


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, str]]:
    """Datasjö med syntetiska priser, en migrerad SQLite-databas och miljövariabler."""
    monkeypatch.chdir(REPO / "backend")  # så att config/universes hittas
    data_dir = tmp_path / "data"
    rng = np.random.default_rng(11)
    days = pd.bdate_range("2023-01-03", periods=330)
    bars = {}
    for t in TICKERS:
        closes = 100 * np.cumprod(1 + rng.normal(0.0005, 0.02, len(days)))
        bars[t] = [DailyBar(d.date(), c, c, c, c, 1e6) for d, c in zip(days, closes, strict=True)]
    lake = DataLake(data_dir / "lake")
    lake.approve(lake.write_snapshot(bars).id)
    url = f"sqlite:///{tmp_path / 'register.sqlite'}"
    upgrade(url)
    values = {
        "POSTGRES_USER": "t",
        "POSTGRES_PASSWORD": "t",  # pragma: allowlist secret
        "POSTGRES_DB": "t",
        "DATA_DIR": str(data_dir),
        "QT_DATABASE_URL": url,
        "DISPLAY_TZ": "Europe/Stockholm",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    yield values
    get_settings.cache_clear()


@pytest.fixture
def client(env: dict[str, str]) -> Iterator[TestClient]:
    app = create_app(Settings())
    with TestClient(app, base_url=BASE) as c:
        yield c
    registry = getattr(app.state, "registry", None)
    if registry is not None:
        registry.engine.dispose()
