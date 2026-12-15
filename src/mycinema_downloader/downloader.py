"""Cancellable downloader for direct media files (not HLS/DASH yet)."""
from __future__ import annotations

import os
import threading
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request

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
    if not target.name or target.name in {".", ".."}:
        raise ValueError("Nome file di destinazione non valido.")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".part")
    request = Request(safe_url, headers={"User-Agent": "MyCinemaDownloader/0.1"})
    opener = safe_opener(_SafeRedirect())
    try:
        with opener.open(request, timeout=timeout) as response, temporary.open("wb") as output:
            validate_public_http_url(response.geturl())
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
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(target)
        return target
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
