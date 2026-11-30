FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
RUN useradd --create-home app
USER app
ENV ENV=prod
# Cloud Run sets $PORT. No proxy-header trust: app/ratelimit.py:client_ip reads the real caller IP.
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --no-proxy-headers --no-access-log
