"""{% versioned_static %}: a static URL with a content hash, for cache busting.

Static files are served at fixed URLs without cache headers, so browsers can
keep a stale copy after a deploy. Appending ?v=<hash of the file> gives every
change a new URL.
"""

import hashlib
from functools import cache

from django import template
from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


def _file_hash(path: str) -> str:
    found = finders.find(path)
    if not isinstance(found, str):
        return ""
    with open(found, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:12]


_cached_file_hash = cache(_file_hash)


@register.simple_tag
def versioned_static(path: str) -> str:
    # Files only change with a deploy in production; in development they are
    # edited live, so hash them on every request.
    digest = _file_hash(path) if settings.DEBUG else _cached_file_hash(path)
    url = static(path)
    return f"{url}?v={digest}" if digest else url
