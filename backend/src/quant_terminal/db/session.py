"""Anslutning och migreringar."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine

MIGRATIONS = Path(__file__).parent / "migrations"


def sqlalchemy_url(url: str) -> str:
    """Välj drivrutinen psycopg 3 för vanliga postgresql://-adresser."""
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


def make_engine(url: str) -> Engine:
    """SQLAlchemy-motor. Lösenordet i adressen loggas aldrig (echo är av)."""
    return create_engine(sqlalchemy_url(url), pool_pre_ping=True, future=True)


def alembic_config(url: str) -> Config:
    """Alembic-konfiguration utan ini-fil; migreringarna ligger i paketet."""
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    # Procenttecken i lösenord måste dubbleras för ConfigParser.
    cfg.set_main_option("sqlalchemy.url", sqlalchemy_url(url).replace("%", "%%"))
    return cfg


def upgrade(url: str, revision: str = "head") -> None:
    """Kör migreringar fram till `revision`."""
    command.upgrade(alembic_config(url), revision)


def current_revision(engine: Engine) -> str | None:
    """Databasens nuvarande migrering, eller None om inga har körts."""
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def head_revision() -> str:
    """Senaste migreringen i koden."""
    head = ScriptDirectory.from_config(alembic_config("sqlite://")).get_current_head()
    if head is None:
        msg = "inga migreringar hittades"
        raise RuntimeError(msg)
    return head
