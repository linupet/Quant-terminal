"""FastAPI-applikationen."""

from fastapi import FastAPI
from pydantic import BaseModel

from quant_terminal import __version__


class Health(BaseModel):
    """Svar från hälsokontrollen."""

    status: str
    version: str


def create_app() -> FastAPI:
    """Skapar och konfigurerar API-applikationen."""
    app = FastAPI(title="Quant Terminal", version=__version__)

    @app.get("/health")
    def health() -> Health:
        return Health(status="ok", version=__version__)

    return app


app = create_app()
