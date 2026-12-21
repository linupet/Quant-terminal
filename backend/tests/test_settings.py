from pathlib import Path

import pytest
from pydantic import ValidationError

from quant_terminal.api.app import create_app
from quant_terminal.settings import Settings, get_settings


def test_saknade_obligatoriska_varden_stoppar_start() -> None:
    with pytest.raises(ValidationError) as exc:
        create_app()
    missing = {e["loc"][0] for e in exc.value.errors()}
    assert missing == {"postgres_user", "postgres_password", "postgres_db"}


def test_tomt_losenord_godkanns_inte(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_USER", "qt")
    monkeypatch.setenv("POSTGRES_PASSWORD", "")
    monkeypatch.setenv("POSTGRES_DB", "qt")
    with pytest.raises(ValidationError):
        Settings()


def test_lases_fran_env_fil(tmp_path: Path) -> None:
    lines = [
        "POSTGRES_USER=qt",
        "POSTGRES_PASSWORD=pw",  # pragma: allowlist secret
        "POSTGRES_DB=quant",
        "TIINGO_API_KEY=abc123",  # pragma: allowlist secret
    ]
    (tmp_path / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
    s = get_settings()
    assert s.postgres_db == "quant"
    assert s.tiingo_api_key is not None
    assert s.tiingo_api_key.get_secret_value() == "abc123"


def test_hemligheter_syns_inte_i_utskrift(settings: Settings) -> None:
    text = f"{settings!r} {settings}"
    assert "hemligt" not in text


def test_database_url(settings: Settings) -> None:
    expected = "postgresql://test:hemligt@localhost:5432/test"  # pragma: allowlist secret
    assert settings.database_url == expected
