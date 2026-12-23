FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.11.2 /uv /uvx /bin/

WORKDIR /app

# Install locked workspace dependencies first for better layer caching.
COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml ./backend/pyproject.toml
COPY backend/src ./backend/src

RUN uv sync --locked --no-dev

# Run as unprivileged user.
RUN useradd --create-home --shell /usr/sbin/nologin memguard \
    && chown -R memguard:memguard /app
USER memguard

EXPOSE 8000

CMD ["/app/.venv/bin/uvicorn", "memguard.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
