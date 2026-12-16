"""Prepare bounded page resources for a future offline browser.

This is data collection only. It never executes JavaScript, launches a browser,
or establishes an operating-system isolation boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
from http.client import HTTPException
from urllib.parse import urldefrag, urljoin

from .controlled_fetch import ControlledFetcher, Resource, ResourceLimitError, _origin
from .script_discovery import _Scripts, _JS_TYPES

_HTML_TYPES = {"text/html", "application/xhtml+xml"}


@dataclass(frozen=True)
class SnapshotScript:
    requested_url: str
    resource: Resource


@dataclass(frozen=True)
class OfflineSnapshot:
    page: Resource
    scripts: tuple[SnapshotScript, ...]
    skipped: int
    truncated: bool


def prepare_snapshot(url: str) -> OfflineSnapshot:
    """Collect initial HTML and explicit same-origin JS as inert bytes.

    The controlled session enforces public HTTPS, DNS pinning, resource and
    aggregate size limits. No media, cookies or arbitrary dynamic requests are
    collected; no script is evaluated on the host. A snapshot is not trusted.
    """
    fetcher = ControlledFetcher(url)
    origin = _origin(url)
    page = fetcher.fetch(url)
    if page.content_type not in _HTML_TYPES:
        raise ResourceLimitError("La risorsa iniziale non è una pagina HTML.")
    parser = _Scripts()
    parser.feed(page.body.decode("utf-8", errors="replace"))
    parser.close()
    scripts = []
    seen = set()
    skipped = 0
    truncated = parser.truncated
    for source in parser.sources:
        try:
            requested = urldefrag(urljoin(page.url, source))[0]
            if _origin(requested) != origin:
                skipped += 1
                continue
            if requested in seen:
                continue
            seen.add(requested)
            resource = fetcher.fetch(requested)
            if resource.content_type not in _JS_TYPES:
                skipped += 1
                continue
            if _origin(resource.url) != origin:
                skipped += 1
                continue
        except ResourceLimitError:
            skipped += 1
            truncated = True
            continue
        except (OSError, HTTPException, ValueError):
            skipped += 1
            continue
        scripts.append(SnapshotScript(requested, resource))
    return OfflineSnapshot(page, tuple(scripts), skipped, truncated)
