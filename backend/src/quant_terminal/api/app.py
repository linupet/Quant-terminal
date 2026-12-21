"""FastAPI-applikationen.

Startas som fabrik: `uvicorn --factory quant_terminal.api.app:create_app`.
Inställningarna valideras vid start, så att fel konfiguration stoppar direkt.
"""

from fastapi import FastAPI
from pydantic import BaseModel

from quant_terminal import __version__
from quant_terminal.settings import Settings, get_settings


class Health(BaseModel):
    """Svar från hälsokontrollen."""

    status: str
    version: str


def create_app(settings: Settings | None = None) -> FastAPI:
    """Skapar och konfigurerar API-applikationen."""
    settings = settings or get_settings()
    app = FastAPI(title="Quant Terminal", version=__version__)
    app.state.settings = settings

    @app.get("/health")
    def health() -> Health:
        return Health(status="ok", version=__version__)

    return app
