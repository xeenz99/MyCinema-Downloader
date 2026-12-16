"""Bounded discovery of public media links in a site and its pages."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from html.parser import HTMLParser
from http.client import HTTPException
import json
import re
from threading import Event
from typing import Callable
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request

from .secure_http import safe_opener
from .security import validate_public_http_url

_MEDIA_EXTENSIONS = (".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi", ".ts", ".m3u8", ".mpd")
_HLS_TYPES = {"application/vnd.apple.mpegurl", "application/x-mpegurl",
              "audio/mpegurl", "audio/x-mpegurl"}
_GENERIC_BINARY = {"application/octet-stream", "binary/octet-stream"}
DEFAULT_SEARCH_PAGES = 15
DEFAULT_SEARCH_DEPTH = 2
MAX_SEARCH_PAGES = 100
MAX_SEARCH_DEPTH = 5
_MAX_HTML_BYTES = 512_000
_SCRIPT_LITERAL_RE = re.compile(r"""(?P<quote>["'])(?P<url>[^"'<>\s]+)(?P=quote)""")


@dataclass(frozen=True)
class MediaCandidate:
    url: str
    kind: str
    content_type: str = ""
    size: int | None = None


@dataclass
class AnalysisStats:
    attempted: int = 0
    inspected: int = 0
    failed: int = 0
    script_pages: int = 0
    truncated_pages: int = 0
    page_limit_reached: bool = False
    extended_summary: str = ""
    external_embeds: int = 0


def analysis_error_message(exc: Exception) -> str:
    """Summarize failures without exposing URL query strings or credentials."""
    if isinstance(exc, HTTPError):
        if exc.code in (401, 403, 429):
            return f"HTTP {exc.code}: accesso non disponibile o limitato dal sito."
        return f"HTTP {exc.code}: risposta di errore del sito."
    if isinstance(exc, (TimeoutError,)):
        return "Tempo di risposta del sito esaurito."
    if isinstance(exc, URLError):
        if isinstance(exc.reason, TimeoutError):
            return "Tempo di risposta del sito esaurito."
        return "Connessione al sito non riuscita (rete, DNS o certificato)."
    if isinstance(exc, ValueError):
        return "URL non valida o destinazione non consentita."
    return "Analisi non riuscita. Controlla la connessione e riprova."


def analysis_summary(candidates: list[MediaCandidate], stats: AnalysisStats) -> str:
    if candidates:
        message = f"Trovati {len(candidates)} riferimenti multimediali."
    else:
        message = "Nessun riferimento video esplicito individuato."
        if stats.script_pages:
            message += " Il sito contiene JavaScript: il motore statico non esegue script."
    message += f" Pagine analizzate: {stats.inspected}/{stats.attempted}."
    if stats.external_embeds:
        message += f" Player esterni analizzati: {stats.external_embeds}."
    if stats.failed:
        message += f" Pagine non analizzate: {stats.failed}."
    if stats.truncated_pages:
        message += f" Pagine parziali: {stats.truncated_pages}."
    if stats.page_limit_reached:
        message += " Raggiunto il limite di ricerca."
    return message


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _MediaHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []
        self.page_links: list[str] = []
        self.embed_links: list[str] = []
        self.script_chunks: list[str] = []
        self.structured_chunks: list[str] = []
        self.typed_urls: list[tuple[str, str]] = []
        self._inside_script = False
        self._structured = False
        self.has_script = False

    def handle_data(self, data):
        if self._inside_script and data:
            self.script_chunks.append(data)
            if self._structured:
                self.structured_chunks.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "script":
            self._inside_script = False
            self._structured = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag.lower() == "script":
            self._inside_script = True
            self._structured = (values.get("type") or "").split(";", 1)[0].strip().lower() in {"application/ld+json", "application/json"}
            self.has_script = True
        mime = (values.get("type") or "").split(";", 1)[0].strip().lower()
        if tag in {"video", "source"} and _kind_for_mime(mime):
            for attr in ("src", "data-src", "data-video-src"):
                if values.get(attr):
                    self.typed_urls.append((values[attr], mime))
        if tag == "link" and values.get("href"):
            if _kind_for_mime(mime) and (values.get("rel") or "").lower() in {"preload", "alternate", "enclosure"}:
                self.typed_urls.append((values["href"], mime))
        if tag == "object" and values.get("data") and _kind_for_mime(mime):
            self.typed_urls.append((values["data"], mime))
        if tag == "embed" and values.get("src") and _kind_for_mime(mime):
            self.typed_urls.append((values["src"], mime))
        data_attributes = ("data-src", "data-video-src", "data-original", "data-video",
                           "data-url", "data-hls", "data-mp4", "data-file",
                           "data-stream", "data-embed-url")
        for attribute in data_attributes:
            value = values.get(attribute)
            if value and (tag in {"video", "source"} or _has_media_extension(value)):
                self.urls.append(value)
        if tag in {"video", "source"} and values.get("src"):
            self.urls.append(values["src"])
        elif tag == "iframe":
            for attribute in ("src", "data-src", "data-embed-url"):
                if values.get(attribute):
                    self.embed_links.append(values[attribute])
        elif tag == "a" and values.get("href"):
            href = values["href"]
            if _has_media_extension(href):
                self.urls.append(href)
            else:
                self.page_links.append(href)
        elif tag == "meta":
            key = (values.get("property") or values.get("name") or "").lower()
            if key in {"og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream"} and values.get("content"):
                self.urls.append(values["content"])


def _kind_for_mime(mime: str) -> str | None:
    if mime in _HLS_TYPES:
        return "HLS"
    if mime == "application/dash+xml":
        return "DASH"
    if mime.startswith("video/"):
        return "File video"
    return None


def _structured_media(chunks: list[str]) -> list[tuple[str, str]]:
    """Read explicit structured video metadata, never evaluate code.

    Only schema VideoObject.contentUrl and typed source entries are used.
    Arbitrary keys, API endpoints, embed pages and unrelated URLs are ignored.
    """
    found = []
    remaining = 4000
    for chunk in chunks:
        try:
            root = json.loads(chunk)
        except (ValueError, RecursionError):
            continue
        pending = [(root, 0)]
        while pending and remaining > 0 and len(found) < 200:
            node, depth = pending.pop()
            remaining -= 1
            if depth > 24:
                continue
            if isinstance(node, dict):
                types = node.get("@type", [])
                types = [types] if isinstance(types, str) else types
                video_object = isinstance(types, list) and any(
                    isinstance(t, str) and t in {"VideoObject", "https://schema.org/VideoObject", "http://schema.org/VideoObject"} for t in types
                )
                mime = node.get("encodingFormat") or node.get("type") or ""
                mime = mime.split(";", 1)[0].strip().lower() if isinstance(mime, str) else ""
                if video_object and isinstance(node.get("contentUrl"), str):
                    found.append((node["contentUrl"], mime if _kind_for_mime(mime) else ""))
                elif _kind_for_mime(mime):
                    value = node.get("src") or node.get("file")
                    if isinstance(value, str):
                        found.append((value, mime))
                pending.extend((value, depth + 1) for value in reversed(tuple(node.values())) if isinstance(value, (dict, list)))
            elif isinstance(node, list):
                pending.extend((value, depth + 1) for value in reversed(node) if isinstance(value, (dict, list)))
        if remaining <= 0 or len(found) >= 200:
            break
    return found


def _has_media_extension(value: str) -> bool:
    try:
        return urlsplit(value).path.lower().endswith(_MEDIA_EXTENSIONS)
    except ValueError:
        return False


def _embedded_media_urls(chunks: list[str]) -> list[str]:
    """Read explicit quoted media references; never execute page scripts."""
    found = []
    for chunk in chunks:
        normalized = (chunk.replace(r"\/", "/")
                      .replace(r"\u002F", "/").replace(r"\u002f", "/")
                      .replace(r"\u0026", "&"))
        for match in _SCRIPT_LITERAL_RE.finditer(normalized):
            value = match.group("url")
            if _has_media_extension(value):
                found.append(value)
    return found


def _opener():
    return safe_opener(_SafeRedirect())


def _kind_for_url(url: str) -> str:
    path = urlsplit(url).path.lower()
    if path.endswith(".m3u8"):
        return "HLS"
    if path.endswith(".mpd"):
        return "DASH"
    return "File video"


def _same_origin(left: str, right: str) -> bool:
    a, b = urlsplit(left), urlsplit(right)
    def origin(parts):
        scheme = parts.scheme.lower()
        return (scheme, parts.hostname, parts.port or (443 if scheme == "https" else 80))
    return origin(a) == origin(b)


def check_cancelled(cancel_event: Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Analisi annullata.")


def analyze_url(
    url: str,
    timeout: int = 12,
    max_pages: int = 1,
    max_depth: int = DEFAULT_SEARCH_DEPTH,
    on_warning: Callable[[str], None] | None = None,
    stats: AnalysisStats | None = None,
    cancel_event: Event | None = None,
    *,
    external_embeds: bool = False,
) -> list[MediaCandidate]:
    """Find explicit media references, optionally crawling a bounded same-origin set of pages.

    Page scripts are never executed; explicit media URLs in inline player
    configuration may be extracted. Ordinary link crawling remains same-origin.
    Optional explicit iframe traversal may inspect public external players,
    within the same shared page/depth budget. Every requested URL and redirect
    is validated before network access; no credentials or browser session
    are supplied. A failure on
    a secondary page preserves other results and optionally reports a warning.
    The initial URL still raises an error if it cannot be inspected.
    """
    stats = stats if stats is not None else AnalysisStats()
    check_cancelled(cancel_event)
    first_url = urldefrag(validate_public_http_url(url))[0]
    page_budget = max(1, min(int(max_pages), MAX_SEARCH_PAGES))
    depth_budget = max(0, min(int(max_depth), MAX_SEARCH_DEPTH))
    pending = deque([(first_url, 0, False)])
    queued = {first_url}
    visited: set[str] = set()
    seen_media: set[str] = set()
    found: list[MediaCandidate] = []
    opener = _opener()

    while pending and len(visited) < page_budget:
        check_cancelled(cancel_event)
        page_url, depth, is_embed = pending.popleft()
        page_url, _fragment = urldefrag(page_url)
        if page_url in visited:
            continue
        visited.add(page_url)
        stats.attempted += 1
        try:
            safe_url = validate_public_http_url(page_url)
            request = Request(
                safe_url,
                headers={"User-Agent": "MyCinemaDownloader/0.1"},
            )
            check_cancelled(cancel_event)
            with opener.open(request, timeout=timeout) as response:
                check_cancelled(cancel_event)
                final_url = validate_public_http_url(response.geturl())
                content_type = response.headers.get_content_type().lower()
                length_header = response.headers.get("Content-Length")
                size = int(length_header) if length_header and length_header.isdigit() else None
                # Declared response types outrank path suffixes: a page named
                # movie.mp4 may still be HTML, JSON or an error document.
                if content_type in _HLS_TYPES:
                    media = [MediaCandidate(final_url, "HLS", content_type, size)]
                elif content_type == "application/dash+xml":
                    media = [MediaCandidate(final_url, "DASH", content_type, size)]
                elif content_type.startswith("video/"):
                    media = [MediaCandidate(final_url, "File video", content_type, size)]
                elif content_type in {"text/html", "application/xhtml+xml"}:
                    body = response.read(_MAX_HTML_BYTES + 1)
                    check_cancelled(cancel_event)
                    if len(body) > _MAX_HTML_BYTES:
                        stats.truncated_pages += 1
                    parser = _MediaHTMLParser()
                    parser.feed(body[:_MAX_HTML_BYTES].decode("utf-8", errors="replace"))
                    parser.close()
                    if parser.has_script:
                        stats.script_pages += 1
                    media = []
                    # Keep ordinary discovery order while letting explicit MIME
                    # metadata classify extensionless HLS/DASH references.
                    hints = dict(parser.typed_urls + _structured_media(parser.structured_chunks))
                    items = dict.fromkeys(parser.urls + _embedded_media_urls(parser.script_chunks) + list(hints))
                    for item in items:
                        check_cancelled(cancel_event)
                        if not item or not item.strip():
                            continue
                        try:
                            absolute = validate_public_http_url(urldefrag(urljoin(final_url, item))[0])
                        except ValueError:
                            continue
                        mime = hints.get(item, "")
                        media.append(MediaCandidate(absolute, _kind_for_mime(mime) or _kind_for_url(absolute), mime))
                    if depth < depth_budget:
                        root_origin = _same_origin(first_url, final_url)
                        # Prefer explicitly embedded players over ordinary links.
                        # Never expand arbitrary links on a third-party player.
                        links = [(link, True) for link in parser.embed_links] if root_origin or external_embeds else []
                        if root_origin:
                            links.extend((link, False) for link in parser.page_links)
                        for link, embedded in links:
                            check_cancelled(cancel_event)
                            try:
                                absolute = urldefrag(urljoin(final_url, link))[0]
                                if absolute in queued:
                                    continue
                                if not _same_origin(first_url, absolute) and not (embedded and external_embeds):
                                    continue
                                if len(queued) >= page_budget:
                                    stats.page_limit_reached = True
                                    break
                                absolute = validate_public_http_url(absolute)
                            except ValueError:
                                continue
                            if absolute in queued:
                                continue
                            queued.add(absolute)
                            pending.append((absolute, depth + 1, embedded))
                elif (content_type in _GENERIC_BINARY or not response.headers.get("Content-Type")) and _has_media_extension(final_url):
                    # An absent/unspecific MIME type permits a suffix hint only.
                    # The downloader independently verifies the actual response.
                    media = [MediaCandidate(final_url, _kind_for_url(final_url), content_type, size)]
                else:
                    media = []

                stats.inspected += 1
                if is_embed and not _same_origin(first_url, final_url):
                    stats.external_embeds += 1
                for item in media:
                    if item.url not in seen_media:
                        seen_media.add(item.url)
                        found.append(item)
        except InterruptedError:
            raise
        except (URLError, OSError, HTTPException, ValueError):
            check_cancelled(cancel_event)
            stats.failed += 1
            if depth == 0:
                raise
            if on_warning is not None:
                on_warning("Una pagina secondaria non è raggiungibile o non è valida.")

    check_cancelled(cancel_event)
    return found
