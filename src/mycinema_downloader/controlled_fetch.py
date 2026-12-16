"""Experimental bounded HTTPS client for explicitly authorized origins.

Not a proxy, browser sandbox, or proof of authorization. Never executes code.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.error import HTTPError
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request

from .secure_http import safe_opener
from .security import UnsafeURLError, validate_public_http_url

_MAX_REQUESTS = 12
_MAX_RESOURCE = 512_000
_MAX_TOTAL = 2_000_000
_MAX_REDIRECTS = 3
_TIMEOUT = 8
_TYPES = frozenset({
    "text/html", "application/xhtml+xml", "text/css",
    "text/javascript", "application/javascript", "application/json",
})


class ResourceLimitError(ValueError):
    """The bounded experiment cannot accept this response."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _origin(url: str) -> tuple[str, str, int]:
    if not isinstance(url, str) or not url or len(url) > 4096:
        raise UnsafeURLError("URL non valida.")
    if any(ord(c) < 33 or ord(c) > 126 or c == "\\" for c in url):
        raise UnsafeURLError("URL non valida.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURLError("URL non valida.") from exc
    if (parts.scheme != "https" or not parts.hostname
            or parts.username is not None or parts.password is not None
            or "@" in parts.netloc or "%" in parts.netloc
            or port not in (None, 443)):
        raise UnsafeURLError("Sono consentite solo origini HTTPS sulla porta 443.")
    return ("https", parts.hostname.lower(), 443)


@dataclass(frozen=True)
class Resource:
    url: str
    content_type: str
    body: bytes


class ControlledFetcher:
    """Single-threaded, short-lived, same-origin GET session.

    The caller must independently verify permission to access the content.
    Socket timeouts are not an overall deadline. No browser integration.
    """

    def __init__(self, authorized_url: str):
        self._origin = _origin(authorized_url)
        self._opener = safe_opener(_NoRedirect())
        self.requests = 0
        self.bytes_read = 0

    def _checked_url(self, url: str) -> str:
        if _origin(url) != self._origin:
            raise UnsafeURLError("Destinazione fuori dall'origine autorizzata.")
        return validate_public_http_url(urldefrag(url)[0])

    def fetch(self, url: str) -> Resource:
        for redirect in range(_MAX_REDIRECTS + 1):
            url = self._checked_url(url)
            if self.requests >= _MAX_REQUESTS or self.bytes_read >= _MAX_TOTAL:
                raise ResourceLimitError("Limite della sessione raggiunto.")
            self.requests += 1
            request = Request(url, method="GET", headers={
                "User-Agent": "MyCinemaDownloader/0.1",
                "Accept": "text/html, application/xhtml+xml, text/css, application/javascript, application/json",
                "Accept-Encoding": "identity",
            })
            try:
                response = self._opener.open(request, timeout=_TIMEOUT)
            except HTTPError as exc:
                with exc:
                    if exc.code not in (301, 302, 303, 307, 308):
                        raise
                    location = exc.headers.get("Location")
                    if not location or redirect == _MAX_REDIRECTS:
                        raise ResourceLimitError("Reindirizzamento non consentito.") from None
                    if any(ord(c) < 33 or ord(c) > 126 or c == "\\" for c in location):
                        raise UnsafeURLError("Reindirizzamento non valido.") from None
                    url = urljoin(url, location)
                continue
            with response:
                final_url = self._checked_url(response.geturl())
                if final_url != url or response.status != 200:
                    raise ResourceLimitError("Risposta non consentita.")
                content_type = response.headers.get_content_type().lower()
                encoding = response.headers.get("Content-Encoding", "identity").lower().strip()
                if content_type not in _TYPES or encoding != "identity":
                    raise ResourceLimitError("Tipo di risorsa non consentito.")
                limit = min(_MAX_RESOURCE, _MAX_TOTAL - self.bytes_read)
                length = response.headers.get("Content-Length")
                if length is not None and (not length.isascii() or not length.isdecimal()
                                           or len(length) > 10 or int(length) > limit):
                    raise ResourceLimitError("Dimensione della risorsa non consentita.")
                body = response.read(limit + 1)
                self.bytes_read += len(body)
                if len(body) > limit or (length is not None and len(body) != int(length)):
                    raise ResourceLimitError("Dimensione della risorsa non valida.")
                return Resource(final_url, content_type, body)
        raise ResourceLimitError("Limite dei reindirizzamenti raggiunto.")
