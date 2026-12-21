# Development image shared by the API and the worker (same image, different command).
FROM python:3.13-slim-trixie

# uv is pinned to the version that wrote uv.lock, so `uv sync --locked` agrees with the host.
COPY --from=ghcr.io/astral-sh/uv:0.11.19 /uv /uvx /bin/

# The virtualenv lives in /opt/venv, outside /app: docker compose bind-mounts the source
# over /app, and the host's own .venv (built for another OS) must never be picked up.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    TRUSTED_PROXY_IPS=""

WORKDIR /app

# Dependencies first: this layer is rebuilt only when the lock file changes.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked

COPY . .

EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"$TRUSTED_PROXY_IPS\""]
