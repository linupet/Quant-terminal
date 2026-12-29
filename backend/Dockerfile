# Backend: Python 3.13 + uv, körs som icke-root-användare.
FROM ghcr.io/astral-sh/uv:0.11.32 AS uv

FROM python:3.13-slim AS build
COPY --from=uv /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Beroenden först, så att lagret cachas när bara koden ändras.
COPY pyproject.toml uv.lock README.md ./
# NautilusTrader (#73) är valfritt lokalt men ingår alltid i avbilden.
RUN uv sync --frozen --no-dev --extra nautilus --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --extra nautilus --no-editable

FROM python:3.13-slim
# Git-commit för körregistret (sätts av `make up`, tomt annars).
ARG GIT_COMMIT=""
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/data \
    && chown app:app /app/data
WORKDIR /app
COPY --from=build --chown=app:app /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data \
    GIT_COMMIT=${GIT_COMMIT}
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"]
# Migreringar körs vid varje start, innan API:t tar emot anrop.
CMD ["sh", "-c", "qt db upgrade && exec uvicorn --factory quant_terminal.api.app:create_app --host 0.0.0.0 --port 8000"]
