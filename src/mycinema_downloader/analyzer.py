"""Discovery of explicit media URLs in public pages and manifests."""
from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request

from .secure_http import safe_opener

from .security import validate_public_http_url


@dataclass(frozen=True)
class MediaCandidate:
    url: str
    kind: str
    content_type: str = ""
    size: int | None = None


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _MediaHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.urls: list[str] = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag in {"video", "source"}:
            for attribute in ("src", "data-src", "data-video-src"):
                value = values.get(attribute)
                if value:
                    self.urls.append(value)
        elif tag == "a" and values.get("href"):
            href = values["href"]
            if urlsplit(href).path.lower().endswith(
                (".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi", ".m3u8", ".mpd")
            ):
                self.urls.append(href)
        elif tag == "meta":
            key = (values.get("property") or values.get("name") or "").lower()
            if key in {"og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream"} and values.get("content"):
                self.urls.append(values["content"])


def _opener():
    return safe_opener(_SafeRedirect())


def analyze_url(url: str, timeout: int = 12) -> list[MediaCandidate]:
    """Inspect one public URL; never executes page scripts or logs into sites."""
    safe_url = validate_public_http_url(url)
    request = Request(safe_url, headers={"User-Agent": "MyCinemaDownloader/0.1", "Range": "bytes=0-4095"})
    with _opener().open(request, timeout=timeout) as response:
        final_url = validate_public_http_url(response.geturl())
        content_type = response.headers.get_content_type().lower()
        length_header = response.headers.get("Content-Length")
        size = int(length_header) if length_header and length_header.isdigit() else None
        path = urlsplit(final_url).path.lower()

        if path.endswith((".m3u8",)) or content_type in {"application/vnd.apple.mpegurl", "application/x-mpegurl"}:
            return [MediaCandidate(final_url, "HLS", content_type, size)]
        if path.endswith(".mpd") or content_type == "application/dash+xml":
            return [MediaCandidate(final_url, "DASH", content_type, size)]
        if path.endswith((".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi")) or content_type.startswith("video/"):
            return [MediaCandidate(final_url, "File video", content_type, size)]

        if content_type in {"text/html", "application/xhtml+xml"}:
            body = response.read(512_000).decode("utf-8", errors="replace")
            parser = _MediaHTMLParser()
            parser.feed(body)
            found: list[MediaCandidate] = []
            seen: set[str] = set()
            for item in parser.urls:
                absolute = urljoin(final_url, item)
                try:
                    absolute = validate_public_http_url(absolute)
                except ValueError:
                    continue
                if absolute not in seen:
                    seen.add(absolute)
                    kind = "HLS" if urlsplit(absolute).path.lower().endswith(".m3u8") else (
                        "DASH" if urlsplit(absolute).path.lower().endswith(".mpd") else "File video"
                    )
                    found.append(MediaCandidate(absolute, kind))
            return found
        return []
