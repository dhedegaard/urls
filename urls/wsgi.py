"""WSGI entry point, used by gunicorn and runserver via WSGI_APPLICATION."""

import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "urls.settings")

from django.contrib.staticfiles.handlers import StaticFilesHandler  # noqa: E402
from django.core.wsgi import get_wsgi_application  # noqa: E402

# You're not really supposed to serve static files through the WSGI handler, but
# it keeps things simple.
application = StaticFilesHandler(get_wsgi_application())
