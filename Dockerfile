# Build stage: install everything, run the checks, collect static files.
FROM python:3.14 AS build
WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV DATABASE_URL='' \
  TAILWINDCSS_VERSION=v4.3.5

COPY . ./
RUN uv sync --frozen && \
  uv run ruff check . && \
  uv run ruff format --check . && \
  uv run pyright . && \
  uv run manage.py test && \
  uv run tailwindcss -i urls/tailwind.css -o urls/static/style.css --minify && \
  uv run manage.py collectstatic -c --noinput

# Runtime stage: runtime deps only, non-root.
FROM python:3.14-slim
WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/

ENV PORT=8080 \
  DATABASE_URL='' \
  UV_COMPILE_BYTECODE=1 \
  UV_LINK_MODE=copy \
  PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project && rm /bin/uv

COPY manage.py ./
COPY urls ./urls
COPY --from=build /app/staticfiles ./staticfiles

# A home dir for gunicorn's control socket; /app stays writable for the
# SQLite fallback (no DATABASE_URL).
RUN useradd --system --create-home --uid 10001 app && chown app /app
USER app

EXPOSE ${PORT}

CMD ["sh", "-c", "python manage.py migrate && gunicorn urls.wsgi --bind 0.0.0.0:$PORT --access-logfile -"]
