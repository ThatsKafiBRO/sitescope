# Chromium and its system libraries come with the base image. Its tag must equal the
# playwright version in uv.lock, or the package will not find its browser build.
FROM mcr.microsoft.com/playwright/python:v1.65.3-noble

COPY --from=ghcr.io/astral-sh/uv:0.11.17 /uv /usr/local/bin/uv

# The image's own Python is used; uv must not download another one.
ENV UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH=/app/.venv/bin:$PATH \
    PORT=8080

WORKDIR /app

# Dependencies first: this layer is rebuilt only when the lock file changes.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY sitescope sitescope
COPY scripts scripts
COPY alembic.ini alembic.ini
COPY migrations migrations
RUN uv sync --frozen --no-dev

# The unprivileged user the base image ships for running browsers.
USER pwuser

# The schema is migrated before the server starts; with a single instance no two
# starts race. Cloud Run sets PORT; exec hands signals to uvicorn.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn sitescope.main:build_app --factory --host 0.0.0.0 --port \"$PORT\""]
