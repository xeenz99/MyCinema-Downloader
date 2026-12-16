"""Conservative downloader for clear, static MPEG-DASH video representations."""
from __future__ import annotations

import re
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import HTTPRedirectHandler, Request

from .file_output import atomic_download
from .segment_response import segment_length, verify_segment_length
from .secure_http import safe_opener
from .security import validate_public_http_url

MAX_MPD_BYTES = 2 * 1024 * 1024
MAX_SEGMENTS = 5000
MAX_SEGMENT_BYTES = 2 * 1024 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024 * 1024


class UnsupportedDASHError(ValueError):
    """Raised when an MPD uses features outside the supported clear-VOD subset."""


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str, timeout: int):
    validate_public_http_url(url)
    return safe_opener(_SafeRedirect()).open(
        Request(url, headers={"User-Agent": "MyCinemaDownloader/0.1"}), timeout=timeout
    )


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(element, name):
    return next((item for item in element if _local(item.tag) == name), None)


def _children(element, name):
    return [item for item in element if _local(item.tag) == name]


def _duration_seconds(value: str | None) -> float | None:
    if not value:
        return None
    match = re.fullmatch(
        r"P(?:(\d+(?:\.\d+)?)D)?(?:T(?:(\d+(?:\.\d+)?)H)?"
        r"(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?", value
    )
    if not match:
        raise UnsupportedDASHError("Durata MPD non riconosciuta.")
    days, hours, minutes, seconds = (float(part or 0) for part in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _safe_join(base: str, relative: str) -> str:
    return validate_public_http_url(urljoin(base, relative))


def _effective_base(parent_url: str, element) -> str:
    base = _child(element, "BaseURL")
    if base is None or not (base.text or "").strip():
        return parent_url
    return _safe_join(parent_url, base.text.strip())


def _merge_segment_templates(elements):
    """Merge inherited SegmentTemplate attributes from Period to Representation."""
    merged_attributes = {}
    timeline = None
    found = False
    for element in elements:
        if element is None:
            continue
        found = True
        merged_attributes.update(element.attrib)
        child_timeline = _child(element, "SegmentTimeline")
        if child_timeline is not None:
            timeline = child_timeline
    if not found:
        return None
    merged = ET.Element("SegmentTemplate", merged_attributes)
    if timeline is not None:
        merged.append(timeline)
    return merged

def _template_urls(template, representation, period_duration, base_url):
    attrs = template.attrib
    media = attrs.get("media")
    if not media:
        raise UnsupportedDASHError("SegmentTemplate senza attributo media.")
    rep_id = representation.attrib.get("id", "")
    bandwidth = representation.attrib.get("bandwidth", "0")
    initialization = attrs.get("initialization")
    urls = []
    if initialization:
        urls.append(_safe_join(base_url, _substitute(initialization, rep_id, bandwidth, 0, 0)))

    timescale = int(attrs.get("timescale", "1"))
    if timescale <= 0:
        raise UnsupportedDASHError("Timescale DASH non valida.")
    start_number = int(attrs.get("startNumber", "1"))
    timeline = _child(template, "SegmentTimeline")
    points = []
    if timeline is not None:
        current_time = 0
        for item in _children(timeline, "S"):
            duration = int(item.attrib.get("d", "0"))
            if duration <= 0:
                raise UnsupportedDASHError("SegmentTimeline con durata non valida.")
            current_time = int(item.attrib.get("t", current_time))
            repeat = int(item.attrib.get("r", "0"))
            if repeat < 0:
                raise UnsupportedDASHError("Ripetizioni aperte SegmentTimeline non supportate.")
            if len(points) + repeat + 1 > MAX_SEGMENTS:
                raise UnsupportedDASHError("Troppi segmenti DASH.")
            for _ in range(repeat + 1):
                points.append((start_number + len(points), current_time))
                current_time += duration
    else:
        duration = int(attrs.get("duration", "0"))
        if duration <= 0 or period_duration is None:
            raise UnsupportedDASHError("SegmentTemplate richiede duration e durata Period esplicita.")
        count = int((period_duration * timescale + duration - 1) // duration)
        if count < 1 or count > MAX_SEGMENTS:
            raise UnsupportedDASHError("Numero di segmenti DASH fuori dai limiti.")
        points = [(start_number + index, index * duration) for index in range(count)]

    for number, timestamp in points:
        relative = _substitute(media, rep_id, bandwidth, number, timestamp)
        urls.append(_safe_join(base_url, relative))
    return urls


def _substitute(template: str, rep_id: str, bandwidth: str, number: int, timestamp: int) -> str:
    if "$$" in template:
        template = template.replace("$$", "\x00")
    pattern = re.compile(r"\$(RepresentationID|Bandwidth|Number|Time)(%0(\d+)d)?\$")
    def replace(match):
        key = match.group(1)
        value = {"RepresentationID": rep_id, "Bandwidth": bandwidth,
                 "Number": str(number), "Time": str(timestamp)}[key]
        width = match.group(3)
        return value.zfill(int(width)) if width and key != "RepresentationID" else value
    result = pattern.sub(replace, template).replace("\x00", "$")
    if "$" in result:
        raise UnsupportedDASHError("Template DASH contiene variabili non supportate.")
    return result


def _parse_mpd(data: bytes, mpd_url: str) -> list[str]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise UnsupportedDASHError("File MPD XML non valido.") from exc
    if _local(root.tag) != "MPD":
        raise UnsupportedDASHError("Documento MPD non valido.")
    if root.attrib.get("type", "static").lower() != "static":
        raise UnsupportedDASHError("Sono supportati soltanto MPD statici VOD.")
    if any(_local(node.tag) == "ContentProtection" for node in root.iter()):
        raise UnsupportedDASHError("MPD con ContentProtection/DRM non supportato.")
    periods = _children(root, "Period")
    if len(periods) != 1:
        raise UnsupportedDASHError("È supportato un solo Period per MPD.")
    mpd_base = _effective_base(mpd_url, root)
    period = periods[0]
    period_base = _effective_base(mpd_base, period)
    period_duration = _duration_seconds(period.attrib.get("duration")) or _duration_seconds(root.attrib.get("mediaPresentationDuration"))
    adaptations = _children(period, "AdaptationSet")
    video_sets = [item for item in adaptations if item.attrib.get("contentType") == "video"
                  or item.attrib.get("mimeType", "").startswith("video/")
                  or any(rep.attrib.get("mimeType", "").startswith("video/")
                         for rep in _children(item, "Representation"))]
    if len(video_sets) != 1:
        raise UnsupportedDASHError("Serve un solo AdaptationSet video identificabile.")
    adaptation = video_sets[0]
    adaptation_base = _effective_base(period_base, adaptation)
    representations = _children(adaptation, "Representation")
    if len(representations) != 1:
        raise UnsupportedDASHError("Sono supportate soltanto rappresentazioni video singole.")
    representation = representations[0]
    representation_base = _effective_base(adaptation_base, representation)

    template = _merge_segment_templates([
        _child(period, "SegmentTemplate"),
        _child(adaptation, "SegmentTemplate"),
        _child(representation, "SegmentTemplate"),
    ])
    if template is not None:
        return _template_urls(template, representation, period_duration, representation_base)

    segment_list = _child(representation, "SegmentList")
    if segment_list is None:
        segment_list = _child(adaptation, "SegmentList")
    if segment_list is not None:
        urls = []
        initialization = _child(segment_list, "Initialization")
        if initialization is not None and initialization.attrib.get("sourceURL"):
            urls.append(_safe_join(representation_base, initialization.attrib["sourceURL"]))
        segments = _children(segment_list, "SegmentURL")
        if not segments or len(segments) + len(urls) > MAX_SEGMENTS:
            raise UnsupportedDASHError("SegmentList vuota o troppo grande.")
        for segment in segments:
            media = segment.attrib.get("media")
            if not media or segment.attrib.get("mediaRange"):
                raise UnsupportedDASHError("SegmentURL mancante o con byte-range non supportato.")
            urls.append(_safe_join(representation_base, media))
        return urls
    raise UnsupportedDASHError("MPD senza SegmentTemplate o SegmentList supportati.")


def download_dash(url: str, destination: str | Path, progress=None,
                  cancel_event: threading.Event | None = None, timeout: int = 20) -> Path:
    """Download a clear static DASH video representation to a single concatenated file."""
    with _open(url, timeout) as response:
        final_url = validate_public_http_url(response.geturl())
        data = response.read(MAX_MPD_BYTES + 1)
    if len(data) > MAX_MPD_BYTES:
        raise UnsupportedDASHError("Manifest MPD troppo grande.")
    segment_urls = _parse_mpd(data, final_url)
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
                        raise UnsupportedDASHError("Un segmento supera il limite consentito.")
                    if received + len(chunk) > MAX_TOTAL_BYTES:
                        raise UnsupportedDASHError("Il download supera il limite totale consentito.")
                    output.write(chunk)
                    received += len(chunk)
                    if progress:
                        progress(received, None)
                verify_segment_length(segment_size, expected)
        if received == 0:
            raise ValueError("Download incompleto: nessun dato ricevuto.")
    return published[0]
