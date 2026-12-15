"""Safe downloader for unencrypted, finite HLS media playlists."""
from __future__ import annotations

import os
import threading
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import HTTPRedirectHandler, Request

from .secure_http import safe_opener
from .security import validate_public_http_url

MAX_PLAYLIST_BYTES = 2 * 1024 * 1024
MAX_SEGMENTS = 5000
MAX_SEGMENT_BYTES = 2 * 1024 * 1024 * 1024


class UnsupportedHLSError(ValueError):
    """Raised for HLS features that are not safely supported."""


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str, timeout: int):
    validate_public_http_url(url)
    return safe_opener(_SafeRedirect()).open(
        Request(url, headers={"User-Agent": "MyCinemaDownloader/0.1"}), timeout=timeout
    )


def _read_playlist(url: str, timeout: int) -> tuple[str, str]:
    with _open(url, timeout) as response:
        final_url = validate_public_http_url(response.geturl())
        content_type = response.headers.get("Content-Type", "").lower()
        body = response.read(MAX_PLAYLIST_BYTES + 1)
    if len(body) > MAX_PLAYLIST_BYTES:
        raise UnsupportedHLSError("Playlist HLS troppo grande.")
    if not body.lstrip().startswith(b"#EXTM3U"):
        raise UnsupportedHLSError("Il contenuto non è una playlist HLS valida.")
    return body.decode("utf-8-sig", errors="strict"), final_url


def _resolve_media_playlist(text: str, base_url: str) -> tuple[list[str], str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0] != "#EXTM3U":
        raise UnsupportedHLSError("Intestazione HLS non valida.")
    if any(line.startswith("#EXT-X-STREAM-INF") for line in lines):
        raise UnsupportedHLSError(
            "Playlist HLS master: selezione automatica delle varianti non ancora supportata."
        )
    if any(line.startswith(("#EXT-X-KEY", "#EXT-X-SESSION-KEY")) and "METHOD=NONE" not in line.upper()
           for line in lines):
        raise UnsupportedHLSError("Flussi HLS cifrati non sono supportati.")
    if any(line.startswith(("#EXT-X-BYTERANGE", "#EXT-X-PART", "#EXT-X-PRELOAD-HINT"))
           for line in lines):
        raise UnsupportedHLSError("La playlist usa segmenti parziali o byte-range non supportati.")
    if "#EXT-X-ENDLIST" not in lines:
        raise UnsupportedHLSError("Sono supportate soltanto playlist HLS VOD finite, non live.")
    segments: list[str] = []
    init_segment: str | None = None
    for line in lines:
        if line.startswith("#EXT-X-MAP:"):
            import re
            match = re.search(r'URI="([^"]+)"', line)
            if not match:
                raise UnsupportedHLSError("EXT-X-MAP senza URI valido.")
            init_segment = validate_public_http_url(urljoin(base_url, match.group(1)))
        elif not line.startswith("#"):
            segments.append(validate_public_http_url(urljoin(base_url, line)))
    if not segments:
        raise UnsupportedHLSError("La playlist non contiene segmenti video.")
    if len(segments) + bool(init_segment) > MAX_SEGMENTS:
        raise UnsupportedHLSError("La playlist contiene troppi segmenti.")
    return ([init_segment] if init_segment else []) + segments, base_url


def download_hls(url: str, destination: str | Path, progress=None,
                 cancel_event: threading.Event | None = None, timeout: int = 20) -> Path:
    """Download an unencrypted finite HLS VOD playlist by concatenating its media segments."""
    playlist, final_url = _read_playlist(url, timeout)
    segment_urls, _ = _resolve_media_playlist(playlist, final_url)
    target = Path(destination)
    if not target.name or target.name in {".", ".."}:
        raise ValueError("Nome file di destinazione non valido.")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".part")
    received = 0
    try:
        with temporary.open("wb") as output:
            for segment_url in segment_urls:
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Download annullato.")
                segment_size = 0
                with _open(segment_url, timeout) as response:
                    validate_public_http_url(response.geturl())
                    while True:
                        if cancel_event and cancel_event.is_set():
                            raise InterruptedError("Download annullato.")
                        chunk = response.read(256 * 1024)
                        if not chunk:
                            break
                        segment_size += len(chunk)
                        if segment_size > MAX_SEGMENT_BYTES:
                            raise UnsupportedHLSError("Un segmento supera il limite consentito.")
                        output.write(chunk)
                        received += len(chunk)
                        if progress:
                            progress(received, None)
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
