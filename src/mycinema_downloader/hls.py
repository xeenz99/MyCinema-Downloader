"""Safe downloader for unencrypted, finite HLS VOD playlists."""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass
import threading
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request

from .file_output import atomic_download
from .local_mux import mux_local_tracks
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
    pattern = re.compile(r'([A-Z0-9-]+)=("[^"\r\n]*"|[^,"\s]+)')
    offset = 0
    while offset < len(value):
        match = pattern.match(value, offset)
        if match is None or match.group(1) in result:
            raise UnsupportedHLSError("Attributi HLS non validi o duplicati.")
        result[match.group(1)] = match.group(2).strip('"')
        offset = match.end()
        if offset == len(value):
            return result
        if value[offset] != "," or offset + 1 == len(value):
            raise UnsupportedHLSError("Attributi HLS non validi.")
        offset += 1
    raise UnsupportedHLSError("Attributi HLS mancanti.")


@dataclass(frozen=True)
class Variant:
    video_url: str
    audio_url: str | None = None


def _select_master(text: str, base_url: str, max_height: int | None = None,
                   *, separate_audio: bool = False) -> Variant:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0] != "#EXTM3U":
        raise UnsupportedHLSError("Intestazione HLS master non valida.")
    if any(line.startswith(("#EXT-X-SESSION-KEY", "#EXT-X-SESSION-DATA"))
           for line in lines):
        raise UnsupportedHLSError("La playlist master contiene direttive non supportate.")
    # Audio renditions with no URI are carried by the selected video stream.
    # An unknown/mixed/external group must not be silently downloaded without audio.
    audio_groups: dict[str, list[dict[str, str]]] = {}
    for line in lines[1:]:
        if line.startswith("#EXT-X-MEDIA:"):
            attrs = _attributes(line.split(":", 1)[1])
            if attrs.get("TYPE") == "AUDIO":
                group = attrs.get("GROUP-ID")
                if not group:
                    raise UnsupportedHLSError("Gruppo audio HLS non valido.")
                audio_groups.setdefault(group, []).append(attrs)
    variants = []
    unsupported_tracks = False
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
        group = pending.get("AUDIO")
        renditions = audio_groups.get(group, []) if group else []
        audio_url = None
        compatible = not (pending.get("VIDEO") or pending.get("SUBTITLES"))
        if group and not renditions:
            compatible = False
        elif any("URI" in rendition for rendition in renditions):
            # For the initial separate-audio support accept only groups with
            # explicit external URIs for every rendition. Never guess a mixed group.
            defaults = [r for r in renditions if r.get("DEFAULT") == "YES"]
            selected = defaults[0] if len(defaults) == 1 else renditions[0] if len(renditions) == 1 else None
            if (not separate_audio or not all(r.get("URI") for r in renditions)
                    or selected is None):
                compatible = False
            else:
                audio_url = urljoin(base_url, selected["URI"])
        if not compatible:
            unsupported_tracks = True
            pending = None
            continue
        variant_url = urljoin(base_url, line)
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
        variants.append(((width * height, bandwidth), Variant(
            validate_public_http_url(variant_url),
            validate_public_http_url(audio_url) if audio_url else None,
        )))
        pending = None
    if pending is not None:
        raise UnsupportedHLSError("Playlist master HLS non valida: variante senza URI.")
    if not variants:
        if unsupported_tracks:
            raise UnsupportedHLSError("Nessuna variante compatibile: tracce audio/video/sottotitoli esterne o non identificate.")
        if max_height is not None:
            raise UnsupportedHLSError("Nessuna variante HLS compatibile con la risoluzione richiesta.")
        raise UnsupportedHLSError("Nessuna variante HLS compatibile entro i limiti consentiti.")
    return max(variants, key=lambda item: item[0])[1]


def _select_master_variant(text: str, base_url: str, max_height: int | None = None) -> str:
    return _select_master(text, base_url, max_height).video_url


def _resolve_media_playlist(text: str, base_url: str) -> tuple[list[str], str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0] != "#EXTM3U":
        raise UnsupportedHLSError("Intestazione HLS non valida.")
    if any(line.startswith("#EXT-X-STREAM-INF") for line in lines):
        raise UnsupportedHLSError("Playlist master annidata: non supportata.")
    for line in lines:
        if line.startswith("#EXT-X-SESSION-KEY"):
            raise UnsupportedHLSError("Flussi HLS cifrati non sono supportati.")
        if line.startswith("#EXT-X-KEY"):
            if not line.startswith("#EXT-X-KEY:") or _attributes(line.split(":", 1)[1]) != {"METHOD": "NONE"}:
                raise UnsupportedHLSError("Flussi HLS cifrati non sono supportati.")
    if any(line.startswith(("#EXT-X-BYTERANGE", "#EXT-X-PART", "#EXT-X-PRELOAD-HINT"))
           for line in lines):
        raise UnsupportedHLSError("La playlist usa segmenti parziali o byte-range non supportati.")
    if any(line.startswith(("#EXT-X-DEFINE", "#EXT-X-SKIP", "#EXT-X-RENDITION-REPORT",
                            "#EXT-X-SERVER-CONTROL", "#EXT-X-SESSION-DATA"))
           for line in lines):
        raise UnsupportedHLSError("La playlist usa direttive HLS avanzate non supportate.")
    if any(line == "#EXT-X-DISCONTINUITY" or line.startswith("#EXT-X-GAP") for line in lines):
        raise UnsupportedHLSError("Discontinuità o segmenti mancanti non supportati.")
    if "#EXT-X-ENDLIST" not in lines:
        raise UnsupportedHLSError("Sono supportate soltanto playlist HLS VOD finite, non live.")
    segments: list[str] = []
    init_segment: str | None = None
    for line in lines:
        if line.startswith("#EXT-X-MAP:"):
            attrs = _attributes(line.split(":", 1)[1])
            if "BYTERANGE" in attrs:
                raise UnsupportedHLSError("EXT-X-MAP con byte-range non supportato.")
            if not attrs.get("URI") or set(attrs) != {"URI"}:
                raise UnsupportedHLSError("EXT-X-MAP senza URI valido o con attributi non supportati.")
            address = urljoin(base_url, attrs["URI"])
            if init_segment is not None and address != init_segment:
                raise UnsupportedHLSError("Cambio del segmento di inizializzazione non supportato.")
            if init_segment is None:
                if segments:
                    raise UnsupportedHLSError("Segmento di inizializzazione tardivo non supportato.")
                init_segment = validate_public_http_url(address)
        elif not line.startswith("#"):
            if len(segments) + bool(init_segment) >= MAX_SEGMENTS:
                raise UnsupportedHLSError("La playlist contiene troppi segmenti.")
            segments.append(validate_public_http_url(urljoin(base_url, line)))
    if not segments:
        raise UnsupportedHLSError("La playlist non contiene segmenti video.")
    if len(segments) + bool(init_segment) > MAX_SEGMENTS:
        raise UnsupportedHLSError("La playlist contiene troppi segmenti.")
    return ([init_segment] if init_segment else []) + segments, base_url


def _check_cancel(event):
    if event is not None and event.is_set():
        raise InterruptedError("Download annullato.")


def _write_segments(segment_urls, output, timeout, cancel_event, progress, received=0):
    initial = received
    for segment_url in segment_urls:
        _check_cancel(cancel_event)
        segment_size = 0
        with _open(segment_url, timeout) as response:
            validate_public_http_url(response.geturl())
            expected = segment_length(response, MAX_SEGMENT_BYTES)
            while True:
                _check_cancel(cancel_event)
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
    if received == initial:
        raise ValueError("Download incompleto: nessun dato ricevuto.")
    return received


def download_hls(url: str, destination: str | Path, progress=None,
                 cancel_event: threading.Event | None = None, timeout: int = 20,
                 *, max_height: int | None = None, ffmpeg: str | Path | None = None) -> Path:
    """Download clear HLS VOD; optional explicit FFmpeg for separate audio.

    Separate audio is selected only when a trusted executable is supplied and
    the target is MKV. Both playlists are validated before any segment GET.
    """
    if max_height is not None and (type(max_height) is not int or max_height <= 0):
        raise ValueError("Limite di risoluzione non valido.")
    _check_cancel(cancel_event)
    target = Path(destination)
    if os.path.lexists(target):
        raise FileExistsError("Il file di destinazione esiste già.")
    if ffmpeg is not None:
        executable = Path(ffmpeg)
        if not executable.is_absolute() or not executable.is_file():
            raise ValueError("Indica un eseguibile FFmpeg locale affidabile.")
        if target.suffix.lower() not in {".mkv", ".video"}:
            raise ValueError("Per l'audio separato scegli MKV o il formato automatico.")
    playlist, final_url = _read_playlist(url, timeout)
    audio_url = None
    if any(line.strip().startswith("#EXT-X-STREAM-INF") for line in playlist.splitlines()):
        variant = _select_master(playlist, final_url, max_height, separate_audio=ffmpeg is not None)
        audio_url = variant.audio_url
        _check_cancel(cancel_event)
        playlist, final_url = _read_playlist(variant.video_url, timeout)
    elif max_height is not None:
        raise UnsupportedHLSError("La playlist HLS non dichiara varianti: usa qualità automatica.")
    segment_urls, _ = _resolve_media_playlist(playlist, final_url)
    _check_cancel(cancel_event)
    if audio_url:
        audio_playlist, audio_base = _read_playlist(audio_url, timeout)
        audio_segments, _ = _resolve_media_playlist(audio_playlist, audio_base)
        if len(segment_urls) + len(audio_segments) > MAX_SEGMENTS:
            raise UnsupportedHLSError("Le due tracce contengono troppi segmenti.")
        _check_cancel(cancel_event)
        # Use the true muxed suffix, never concatenate separate tracks.
        final_target = target.with_suffix(".mkv")
        if os.path.lexists(final_target):
            raise FileExistsError("Il file MKV di destinazione esiste già.")
        final_target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".mycinema-tracks-", dir=final_target.parent) as stage:
            video_path = Path(stage) / "video.track"
            audio_path = Path(stage) / "audio.track"
            with video_path.open("xb") as output:
                received = _write_segments(segment_urls, output, timeout, cancel_event, progress)
            with audio_path.open("xb") as output:
                _write_segments(audio_segments, output, timeout, cancel_event, progress, received)
            _check_cancel(cancel_event)
            return mux_local_tracks(ffmpeg, video_path, audio_path, final_target, cancel_event)
    # No separate audio: preserve the existing direct concatenation behavior.
    # An explicit MKV target with FFmpeg must not be used to mislabel a raw stream.
    if ffmpeg is not None and target.suffix.lower() == ".mkv":
        raise UnsupportedHLSError("La variante ha audio incorporato: usa il formato automatico.")
    published: list[Path] = []
    with atomic_download(target, cancel_event, published=published) as output:
        _write_segments(segment_urls, output, timeout, cancel_event, progress)
    return published[0]
