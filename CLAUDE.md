# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A minimal Django app that maps short keywords to URLs, supporting HTTP 302 redirects and optional server-side proxying of responses. Authentication is required to manage redirects; unauthenticated users can only see keywords marked `public` in the list.

## Dependencies

Dependencies are managed with [uv](https://docs.astral.sh/uv/) via `pyproject.toml` and locked in `uv.lock`. Python is pinned to `==3.14.*` (also the `python:3.14` base image and pyright's `pythonVersion`); ruff targets `py314`.

**Django tracks the 6.x line toward the 6.2 LTS** (expected April 2027). Move to 6.2 once it ships and stay on LTS releases after that. Keep `django-stubs` on the same minor version as Django.

Dependabot (`.github/dependabot.yml`) opens weekly PRs for uv and GitHub Actions: Django with django-stubs as one group, every other minor/patch bump as another, and Django majors ignored, so move to a future LTS major by hand. It doesn't cover the Python version (`python:3.14` images, `requires-python`, pyright and ruff targets) or the vendored Pico file; bump those by hand.

Runtime deps are exact pins (`==`) in `pyproject.toml`: bump the pin, then `uv lock`, because `uv lock --upgrade-package` alone changes nothing. Dev deps are `>=` ranges, so `--upgrade-package` works for them.

Audit: `uv export --frozen --no-hashes --no-emit-project > <scratch>/req.txt && uvx pip-audit -r <scratch>/req.txt --no-deps --disable-pip`.

## Commands

```bash
# Run tests
uv run manage.py test

# Run tests with coverage
uv run coverage run manage.py test && uv run coverage report

# Run dev server (uses SQLite by default)
uv run manage.py runserver

# Apply migrations
uv run manage.py migrate

# Run a single test
uv run manage.py test urls.tests.ViewsTestCase.test_list

# Lint and format (urls/migrations is excluded from formatting, not from lint)
uv run ruff check .
uv run ruff format .

# Type check
uv run pyright .
```

## Architecture

The entire app lives in the `urls/` package (which is also the Django project package — `urls.settings`, `urls.urls`, `urls.wsgi`).

**Model:** `Url` in `urls/models.py` — `keyword` is the primary key (text), `url` is the redirect target, `proxy` controls server-side fetch vs. 302, `public` controls visibility in the list view (unauthenticated users only see public entries in the list, but the redirector itself does not check `public` — any keyword works if you know it).

**Request flow:** `urls/urls.py` routes all paths. A catch-all `(?P<keyword>.+)` at the bottom hits `views.redirector`, which either proxies (streams the upstream body via `requests.get(stream=True, timeout=15)` into a `StreamingHttpResponse`; any `RequestException` becomes a 500 with the error text) or 302-redirects. Paths like `create`, `logout`, `<keyword>/delete/`, `<keyword>/edit/` are matched before the catch-all.

**Named URL patterns:** `list`, `create`, `edit`, `delete`, `redirector`, `urls_login`, `urls_logout`. The login/logout names use the `urls_` prefix to avoid clashing with Django's built-in auth URL names.

**Form validation:** `UrlForm.clean()` in `urls/forms.py` resolves the keyword as a URL path and rejects it if it matches any non-`redirector` named URL — this prevents keywords from shadowing internal routes. A `slugify` checkbox on the form auto-converts the keyword to a slug before saving.

**Edit behavior:** The `create` view doubles as edit (routed at `<keyword>/edit/`). If the keyword itself is renamed during an edit, the old `Url` record is deleted after the new one is saved.

**Styling:** Pico CSS (`urls/static/pico.min.css`, vendored v2.1.1, no build step; upgrade by replacing the file). Templates are mostly semantic HTML; `urls/static/style.css` adds the few extras Pico lacks (`.notice`, `.small`/`.danger` buttons, `.wide`/`.xwide` columns hidden below 1024/1280px, and a `.fill` URL column that takes the leftover width and ellipsizes so the table never overflows). Pico styles submit buttons full width with attribute selectors, so overrides need extra specificity (`button.small`). Stylesheets are linked with `{% versioned_static %}` (`urls/templatetags/`), which appends `?v=<content hash>`; static files are served without cache headers, so this is what makes browsers fetch a changed file. The theme is forced light on purpose (`data-theme="light"` and `color-scheme: light` in `base.html`); don't add dark-mode styles.

**Templates:** a value inside inline JS (e.g. the Delete button's `onclick="confirm('…')"`) needs `|escapejs`; plain autoescaping is decoded by the browser before the script runs (`test_list_delete_confirm_escapes_keyword` covers it).

**Tests:** All tests are in `ViewsTestCase` in `urls/tests.py`. Proxy tests mock `urls.views.requests` (the whole module) and stub `get().iter_content`/`headers`. Failure tests must restore `requests_patch.exceptions.RequestException = RequestException`, or the view's `except` can't catch the side effect.

## Configuration

- **Database:** SQLite (`urls.db`) by default; set `DATABASE_URL` env var for PostgreSQL (production).
- **Debug mode:** `DEBUG=True` unless `PRODUCTION` env var is set.
- **Secret key:** Read from `SECRET_KEY` env var; falls back to a hardcoded dev default.
- **ALLOWED_HOSTS:** Defaults to localhost + dhedegaard.dk domains; override with comma-separated `ALLOWED_HOSTS` env var.
- **CSRF_TRUSTED_ORIGINS:** Defaults to `https://` + each `ALLOWED_HOSTS` entry; override with a comma-separated env var. Secure session/CSRF cookies are on only when `PRODUCTION` is set.
- **Port:** Set `PORT` env var to control the gunicorn port; the container binds gunicorn to `0.0.0.0:$PORT` and emits access logs to stdout.
- **Local smoke test:** `DATABASE_URL` always adds `ssl_require=True`, so it can't point at SQLite. The default `urls.db` path is relative to the working directory, so run `manage.py`/`gunicorn --pythonpath <repo>` from a scratch dir to get a throwaway DB. For Postgres, run `postgres:17 -c ssl=on -c ssl_cert_file=/etc/ssl/certs/ssl-cert-snakeoil.pem -c ssl_key_file=/etc/ssl/private/ssl-cert-snakeoil.key` and set `PGSSLROOTCERT=/nonexistent` on the host side, because `~/.postgresql/root.crt` on this Mac makes libpq verify the certificate even under `sslmode=require`.
- **Visual check:** `runserver --noreload` caches templates, so restart it after template edits (CSS is re-read per request). The Playwright MCP needs Chrome, which isn't installed; script `uvx --from playwright python <script>` with `chromium.launch(executable_path=<~/Library/Caches/ms-playwright/chromium_headless_shell-*/…/chrome-headless-shell>)` instead. Test layouts with production-length data: keywords up to ~33 chars (`AbstractSingletonProxyFactoryBean`) and long URLs.

## Deployment

The Dockerfile has two stages. The `build` stage runs `ruff check`, `ruff format --check`, pyright, tests, and `collectstatic`. The runtime stage (`python:3.14-slim`) has runtime deps only, with no uv or dev tools, so commands use the venv directly (`python manage.py …`, not `uv run`). It runs `migrate` + `gunicorn` at startup as the non-root `app` user. That user needs a home dir for gunicorn's control socket (`~/.gunicorn/gunicorn.ctl`). CI (GitHub Actions) builds and pushes to `ghcr.io` on pushes to `master`. The uv image stays on `ghcr.io/astral-sh/uv:latest` on purpose; don't pin it. The published image is amd64 only: on this Mac, run it with `docker run --platform linux/amd64 -e ALLOWED_HOSTS=localhost -p <port>:8080 ghcr.io/dhedegaard/urls:master` to reproduce production.
