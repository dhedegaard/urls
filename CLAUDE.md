# CLAUDE.md

A minimal Django app (`urls/` is both the project and the only app) that maps keywords to URLs: a 302 redirect, or a server-side proxy of the response when `proxy` is set. Logged-in users manage redirects; anonymous users only see `public` ones in the list, but the redirector itself ignores `public`.

## Checks

Run all of these before committing; the Docker build runs the same set and fails on any of them:

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright . && uv run manage.py test
```

`urls/migrations` is excluded from formatting, not from lint.

## Dependencies

- uv with `pyproject.toml` + `uv.lock`. Python is `==3.14.*`, matching the `python:3.14` images, pyright's `pythonVersion` and ruff's `py314`; change all four together.
- **Django tracks 6.x toward the 6.2 LTS** (expected April 2027). Move to 6.2 once it ships and stay on LTS releases after that. Keep `django-stubs` pinned to the same version as Django and bump them together. Its patch releases can lag Django's by weeks: don't hold back a Django security fix for it; pin the newest `django-stubs` on the same minor and catch up later.
- Runtime deps and `django-stubs` are exact pins (`==`): bump the pin, then `uv lock` (`uv lock --upgrade-package` alone changes nothing). Other dev deps are `>=` ranges, so `--upgrade-package` works for them.
- Dependabot (`.github/dependabot.yml`) opens weekly PRs for uv and GitHub Actions, with Django and django-stubs grouped and Django majors ignored. Python and the vendored Pico file are bumped by hand.
- Audit: `uv export --frozen --no-hashes --no-emit-project > <scratch>/req.txt && uvx pip-audit -r <scratch>/req.txt --no-deps --disable-pip`.

## Gotchas

- **Keywords vs routes:** the catch-all `(?P<keyword>.+)` must stay last in `urls/urls.py`, and `UrlForm.clean()` rejects keywords that resolve to any other named URL. Login/logout are named `urls_login`/`urls_logout` to avoid clashing with Django's auth URL names.
- **Renaming on edit:** the `create` view doubles as edit; a renamed keyword saves a new `Url` and deletes the old one.
- **Inline JS:** a value inside inline JS (the Delete button's `onclick="confirm('…')"`) needs `|escapejs`; the browser undoes HTML escaping before the script runs (`test_list_delete_confirm_escapes_keyword`).
- **Proxy tests** mock `urls.views.requests` (the whole module) and stub `get().iter_content`/`headers`. Failure tests must restore `requests_patch.exceptions.RequestException = RequestException`, or the view's `except` can't catch the side effect.

## Frontend

- Pico CSS, vendored at `urls/static/pico.min.css` (v2.1.1, no build step; upgrade by replacing the file). Templates are mostly semantic HTML; `urls/static/style.css` adds what Pico lacks: `.notice`, `.small`/`.danger` buttons, `.wide`/`.xwide` columns hidden below 1024/1280px, and a `.fill` URL column that takes the leftover width and ellipsizes so the table never overflows.
- Pico styles submit buttons full width with attribute selectors, so overrides need extra specificity (`button.small`).
- The theme is forced light on purpose (`data-theme="light"`, `color-scheme: light` in `base.html`); don't add dark-mode styles.
- Static files are served without cache headers (`StaticFilesHandler` in `wsgi.py`), so stylesheets are linked with `{% versioned_static %}`, which appends `?v=<content hash>`.

## Local testing

- `DATABASE_URL` always gets `ssl_require=True`, so it can't point at SQLite. Without it, the SQLite file `urls.db` is relative to the working directory: run `manage.py` from a scratch dir for a throwaway DB.
- Postgres: `postgres:17 -c ssl=on -c ssl_cert_file=/etc/ssl/certs/ssl-cert-snakeoil.pem -c ssl_key_file=/etc/ssl/private/ssl-cert-snakeoil.key`, and set `PGSSLROOTCERT=/nonexistent` on the host, because `~/.postgresql/root.crt` on this Mac makes libpq verify the certificate even under `sslmode=require`.
- Visual checks: `runserver --noreload` caches templates, so restart it after template edits (CSS is re-read per request). The Playwright MCP needs Chrome, which isn't installed; script `uvx --from playwright python <script>` with `chromium.launch(executable_path=<~/Library/Caches/ms-playwright/chromium_headless_shell-*/…/chrome-headless-shell>)`. Test layouts with production-length data: keywords up to ~33 chars (`AbstractSingletonProxyFactoryBean`) and long URLs.

## Deployment

- CI builds the Dockerfile on PRs and pushes the image to `ghcr.io` on pushes to `master`.
- Two stages: `build` runs the checks above plus `collectstatic`; the runtime stage (`python:3.14-slim`) has runtime deps only and no uv, so use `python manage.py …`, not `uv run`. It runs `migrate` + `gunicorn` as the non-root `app` user, which needs a home dir for gunicorn's control socket (`~/.gunicorn/gunicorn.ctl`).
- The uv image stays on `ghcr.io/astral-sh/uv:latest` on purpose; don't pin it.
- The published image is amd64 only: on this Mac, reproduce production with `docker run --platform linux/amd64 -e ALLOWED_HOSTS=localhost -p <port>:8080 ghcr.io/dhedegaard/urls:master`.
- Production Postgres is on Neon. The SECRET_KEY dev fallback in `settings.py` is intentional; don't add a guard.
