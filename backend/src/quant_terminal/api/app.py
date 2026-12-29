"""FastAPI-applikationen.

Startas som fabrik: `uvicorn --factory quant_terminal.api.app:create_app`.
Inställningarna valideras vid start, så att fel konfiguration stoppar direkt.
"""

from fastapi import FastAPI
from pydantic import BaseModel

from quant_terminal import __version__
from quant_terminal.api.backtest_routes import router as backtest_router
from quant_terminal.api.data_routes import router as data_router
from quant_terminal.api.security import LocalOnlyMiddleware
from quant_terminal.api.sweep_routes import SweepJobs
from quant_terminal.api.sweep_routes import router as sweep_router
from quant_terminal.api.walkforward_routes import router as walkforward_router
from quant_terminal.settings import Settings, get_settings


class Health(BaseModel):
    """Svar från hälsokontrollen."""

    status: str
    version: str


def create_app(settings: Settings | None = None) -> FastAPI:
    """Skapar och konfigurerar API-applikationen."""
    settings = settings or get_settings()
    app = FastAPI(
        title="Quant Terminal",
        version=__version__,
        description="API för datasjön, backtester och terminalen. Bara åtkomligt lokalt.",
        # Under /api/ så att nginx skickar dem vidare: http://localhost:8080/api/docs
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.settings = settings
    # Bara anrop från terminalen själv (Host, Origin och JSON), se api/security.py.
    app.add_middleware(LocalOnlyMiddleware, allowed_hosts=settings.allowed_hosts)
    app.include_router(data_router)
    app.include_router(backtest_router)
    app.include_router(sweep_router)
    app.include_router(walkforward_router)
    app.state.sweep_jobs = SweepJobs()

    @app.get("/health")
    def health() -> Health:
        return Health(status="ok", version=__version__)

    return app
