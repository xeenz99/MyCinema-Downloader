"""Experimental explicit media discovery in same-origin external scripts.

No JavaScript execution, browser navigation, or automatic media download.
"""
from __future__ import annotations

from dataclasses import dataclass
from threading import Event
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import URLError
from urllib.parse import urldefrag, urljoin

from .analyzer import MediaCandidate, _embedded_media_urls, _kind_for_url, check_cancelled
from .controlled_fetch import ControlledFetcher, ResourceLimitError, _origin
from .security import validate_public_http_url

MAX_SCRIPTS = 8
MAX_CANDIDATES = 50
_JS_TYPES = {"application/javascript", "text/javascript"}


class _Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources: list[str] = []
        self.truncated = False

    def handle_starttag(self, tag, attrs):
        if tag != "script":
            return
        values = dict(attrs)
        source = values.get("src")
        kind = (values.get("type") or "").strip().lower()
        if not source or kind not in {"", "module", *_JS_TYPES}:
            return
        if source in self.sources:
            return
        if len(self.sources) >= MAX_SCRIPTS:
            self.truncated = True
            return
        self.sources.append(source)


@dataclass(frozen=True)
class ScriptDiscovery:
    candidates: tuple[MediaCandidate, ...]
    inspected: int
    skipped: int
    truncated: bool


def discover_external_scripts(url: str, *, cancel_event: Event | None = None) -> ScriptDiscovery:
    """Inspect explicit same-origin JS resources through a single bounded session.

    Resolve quoted references against the containing HTML page, matching ordinary
    document-relative player URLs. This is heuristic, not JS module resolution.
    The caller must verify permission. No external-origin scripts are requested.
    """
    check_cancelled(cancel_event)
    fetcher = ControlledFetcher(url)
    origin = _origin(url)
    page = fetcher.fetch(url)
    check_cancelled(cancel_event)
    if page.content_type not in {"text/html", "application/xhtml+xml"}:
        raise ResourceLimitError("La risorsa iniziale non è una pagina HTML.")
    parser = _Scripts()
    parser.feed(page.body.decode("utf-8", errors="replace"))
    parser.close()
    candidates = []
    seen_scripts = set()
    seen_media = set()
    inspected = skipped = 0
    truncated = parser.truncated
    for source in parser.sources:
        check_cancelled(cancel_event)
        try:
            address = urldefrag(urljoin(page.url, source))[0]
            if _origin(address) != origin:
                skipped += 1
                continue
            if address in seen_scripts:
                continue
            seen_scripts.add(address)
            script = fetcher.fetch(address)
            check_cancelled(cancel_event)
            if script.content_type not in _JS_TYPES:
                skipped += 1
                continue
        except InterruptedError:
            raise
        except (URLError, OSError, HTTPException, ValueError):
            check_cancelled(cancel_event)
            skipped += 1
            continue
        inspected += 1
        for item in _embedded_media_urls([script.body.decode("utf-8", errors="replace")]):
            check_cancelled(cancel_event)
            try:
                media = urldefrag(urljoin(page.url, item))[0]
                if _origin(media) != origin or media in seen_media:
                    continue
                if len(candidates) >= MAX_CANDIDATES:
                    truncated = True
                    break
                media = validate_public_http_url(media)
            except ValueError:
                continue
            if media not in seen_media:
                seen_media.add(media)
                candidates.append(MediaCandidate(media, _kind_for_url(media)))
        if truncated and len(candidates) >= MAX_CANDIDATES:
            break
    check_cancelled(cancel_event)
    return ScriptDiscovery(tuple(candidates), inspected, skipped, truncated)
