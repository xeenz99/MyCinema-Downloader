"""Cancellable downloader for direct media files (not HLS/DASH yet)."""
from __future__ import annotations

import threading
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request

from .file_output import atomic_download
from .secure_http import safe_opener

from .security import validate_public_http_url


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_file(url: str, destination: str | Path, progress=None,
                  cancel_event: threading.Event | None = None, timeout: int = 20) -> Path:
    """Download a direct public media file to a temporary file, then atomically rename."""
    safe_url = validate_public_http_url(url)
    target = Path(destination)
    request = Request(safe_url, headers={"User-Agent": "MyCinemaDownloader/0.1"})
    opener = safe_opener(_SafeRedirect())
    published: list[Path] = []
    with atomic_download(target, cancel_event, published=published) as output:
        with opener.open(request, timeout=timeout) as response:
            validate_public_http_url(response.geturl())
            # A complete direct download must not be an HTML/JSON error page
            # or an unsolicited partial response.
            content_type = response.headers.get_content_type().lower()
            if (content_type.startswith("text/") or content_type in {
                    "application/json", "application/problem+json",
                    "application/xhtml+xml", "application/xml",
                    "application/dash+xml", "application/vnd.apple.mpegurl",
                    "application/x-mpegurl",
            } or content_type.endswith(("+json", "+xml"))):
                raise ValueError("Il server non ha restituito un file video diretto.")
            if (getattr(response, "status", None) == 206
                    or response.headers.get("Content-Range") is not None):
                raise ValueError("Il server ha restituito soltanto una parte del file.")
            total_header = response.headers.get("Content-Length")
            total = int(total_header) if total_header and total_header.isdigit() else None
            received = 0
            while True:
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Download annullato.")
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                received += len(chunk)
                if progress:
                    progress(received, total)
            if received == 0 or (total is not None and received != total):
                raise ValueError("Download incompleto: dimensione ricevuta non valida.")
    return published[0]
