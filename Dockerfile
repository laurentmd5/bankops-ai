# syntax=docker/dockerfile:1.7
# BankOps AI — Multi-stage non-root reproducible container image (Python 3.13 + uv)

FROM python:3.13-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /uvx /bin/

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY app ./app
COPY workers ./workers
COPY migrations ./migrations

FROM python:3.13-slim AS runtime

LABEL org.opencontainers.image.title="bankops-ai" \
      org.opencontainers.image.description="BankOps AI — Educational Banking Simulator (no real financial operations)" \
      org.opencontainers.image.source="https://github.com/laurentmd5/bankops-ai"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && rm -rf /usr/local/lib/python3.13/site-packages/pip* \
              /usr/local/lib/python3.13/site-packages/setuptools* \
              /usr/local/lib/python3.13/site-packages/wheel* \
              /usr/local/bin/pip* \
    && groupadd --gid 10001 bankops \
    && useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --create-home bankops

WORKDIR /app

COPY --from=builder --chown=10001:10001 /app/.venv /app/.venv
COPY --from=builder --chown=10001:10001 /app/alembic.ini /app/alembic.ini
COPY --from=builder --chown=10001:10001 /app/app /app/app
COPY --from=builder --chown=10001:10001 /app/workers /app/workers
COPY --from=builder --chown=10001:10001 /app/migrations /app/migrations

USER 10001:10001

EXPOSE 8000
STOPSIGNAL SIGTERM

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=3)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
