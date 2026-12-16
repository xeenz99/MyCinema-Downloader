"""Safe downloader for unencrypted, finite HLS VOD playlists."""
from __future__ import annotations

import re
import threading
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request

from .file_output import atomic_download
from .segment_response import segment_length, verify_segment_length
from .secure_http import safe_opener
from .security import validate_public_http_url

MAX_PLAYLIST_BYTES = 2 * 1024 * 1024
MAX_SEGMENTS = 5000
MAX_SEGMENT_BYTES = 2 * 1024 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024 * 1024
MAX_VARIANT_BANDWIDTH = 50_000_000
MAX_VARIANT_PIXELS = 3840 * 2160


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
        body = response.read(MAX_PLAYLIST_BYTES + 1)
    if len(body) > MAX_PLAYLIST_BYTES:
        raise UnsupportedHLSError("Playlist HLS troppo grande.")
    if not body.lstrip().startswith(b"#EXTM3U"):
        raise UnsupportedHLSError("Il contenuto non è una playlist HLS valida.")
    return body.decode("utf-8-sig", errors="strict"), final_url


def _attributes(value: str) -> dict[str, str]:
    result = {}
    for match in re.finditer(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', value):
        result[match.group(1)] = match.group(2).strip('"')
    return result


def _select_master_variant(text: str, base_url: str, max_height: int | None = None) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0] != "#EXTM3U":
        raise UnsupportedHLSError("Intestazione HLS master non valida.")
    if any(line.startswith(("#EXT-X-SESSION-KEY", "#EXT-X-SESSION-DATA"))
           for line in lines):
        raise UnsupportedHLSError("La playlist master contiene direttive non supportate.")
    variants = []
    pending = None
    for line in lines[1:]:
        if line.startswith("#EXT-X-I-FRAME-STREAM-INF"):
            raise UnsupportedHLSError("Le varianti I-frame non sono supportate.")
        if line.startswith("#EXT-X-STREAM-INF:"):
            if pending is not None:
                raise UnsupportedHLSError("Playlist master HLS non valida: variante senza URI.")
            pending = _attributes(line.split(":", 1)[1])
            continue
        if line.startswith("#"):
            continue
        if pending is None:
            raise UnsupportedHLSError("URI non associato a una variante HLS.")
        if pending.get("AUDIO") or pending.get("VIDEO") or pending.get("SUBTITLES"):
            raise UnsupportedHLSError(
                "Varianti con tracce audio/video/sottotitoli esterne non supportate."
            )
        raw_uri = line
        if urlsplit(raw_uri).scheme or raw_uri.startswith("//"):
            variant_url = validate_public_http_url(urljoin(base_url, raw_uri))
        else:
            variant_url = validate_public_http_url(urljoin(base_url, raw_uri))
        try:
            bandwidth = int(pending.get("AVERAGE-BANDWIDTH") or pending.get("BANDWIDTH", "0"))
        except ValueError as exc:
            raise UnsupportedHLSError("BANDWIDTH della variante non valido.") from exc
        resolution = pending.get("RESOLUTION", "")
        width = height = 0
        if resolution:
            match = re.fullmatch(r"(\d+)x(\d+)", resolution)
            if not match:
                raise UnsupportedHLSError("RESOLUTION della variante non valida.")
            width, height = map(int, match.groups())
        if bandwidth <= 0 or bandwidth > MAX_VARIANT_BANDWIDTH:
            pending = None
            continue
        if width and height and width * height > MAX_VARIANT_PIXELS:
            pending = None
            continue
        if max_height is not None and not (0 < height <= max_height):
            pending = None
            continue
        variants.append(((width * height, bandwidth), variant_url))
        pending = None
    if pending is not None:
        raise UnsupportedHLSError("Playlist master HLS non valida: variante senza URI.")
    if not variants:
        if max_height is not None:
            raise UnsupportedHLSError("Nessuna variante HLS compatibile con la risoluzione richiesta.")
        raise UnsupportedHLSError("Nessuna variante HLS compatibile entro i limiti consentiti.")
    return max(variants, key=lambda item: item[0])[1]


def _resolve_media_playlist(text: str, base_url: str) -> tuple[list[str], str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0] != "#EXTM3U":
        raise UnsupportedHLSError("Intestazione HLS non valida.")
    if any(line.startswith("#EXT-X-STREAM-INF") for line in lines):
        raise UnsupportedHLSError("Playlist master annidata: non supportata.")
    if any(line.startswith(("#EXT-X-KEY", "#EXT-X-SESSION-KEY")) and "METHOD=NONE" not in line.upper()
           for line in lines):
        raise UnsupportedHLSError("Flussi HLS cifrati non sono supportati.")
    if any(line.startswith(("#EXT-X-BYTERANGE", "#EXT-X-PART", "#EXT-X-PRELOAD-HINT"))
           for line in lines):
        raise UnsupportedHLSError("La playlist usa segmenti parziali o byte-range non supportati.")
    if any(line.startswith(("#EXT-X-DEFINE", "#EXT-X-SKIP", "#EXT-X-RENDITION-REPORT",
                            "#EXT-X-SERVER-CONTROL", "#EXT-X-SESSION-DATA"))
           for line in lines):
        raise UnsupportedHLSError("La playlist usa direttive HLS avanzate non supportate.")
    if "#EXT-X-ENDLIST" not in lines:
        raise UnsupportedHLSError("Sono supportate soltanto playlist HLS VOD finite, non live.")
    segments: list[str] = []
    init_segment: str | None = None
    for line in lines:
        if line.startswith("#EXT-X-MAP:"):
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
                 cancel_event: threading.Event | None = None, timeout: int = 20,
                 *, max_height: int | None = None) -> Path:
    """Download a clear HLS VOD; optional resolution ceiling for a master playlist."""
    if max_height is not None and (type(max_height) is not int or max_height <= 0):
        raise ValueError("Limite di risoluzione non valido.")
    playlist, final_url = _read_playlist(url, timeout)
    if any(line.strip().startswith("#EXT-X-STREAM-INF") for line in playlist.splitlines()):
        variant_url = _select_master_variant(playlist, final_url, max_height)
        playlist, final_url = _read_playlist(variant_url, timeout)
        if any(line.strip().startswith("#EXT-X-STREAM-INF") for line in playlist.splitlines()):
            raise UnsupportedHLSError("Playlist master HLS annidata: non supportata.")
    elif max_height is not None:
        raise UnsupportedHLSError("La playlist HLS non dichiara varianti: usa qualità automatica.")
    segment_urls, _ = _resolve_media_playlist(playlist, final_url)
    target = Path(destination)
    received = 0
    published: list[Path] = []
    with atomic_download(target, cancel_event, published=published) as output:
        for segment_url in segment_urls:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Download annullato.")
            segment_size = 0
            with _open(segment_url, timeout) as response:
                validate_public_http_url(response.geturl())
                expected = segment_length(response, MAX_SEGMENT_BYTES)
                while True:
                    if cancel_event and cancel_event.is_set():
                        raise InterruptedError("Download annullato.")
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    segment_size += len(chunk)
                    if segment_size > MAX_SEGMENT_BYTES:
                        raise UnsupportedHLSError("Un segmento supera il limite consentito.")
                    if received + len(chunk) > MAX_TOTAL_BYTES:
                        raise UnsupportedHLSError("Il download supera il limite totale consentito.")
                    output.write(chunk)
                    received += len(chunk)
                    if progress:
                        progress(received, None)
                verify_segment_length(segment_size, expected)
        if received == 0:
            raise ValueError("Download incompleto: nessun dato ricevuto.")
    return published[0]
