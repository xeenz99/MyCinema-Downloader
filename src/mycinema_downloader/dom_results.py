"""Bounded, untrusted DOM result decoding for a future isolated browser."""
from __future__ import annotations

import json
from urllib.parse import urldefrag, urljoin

from .analyzer import MediaCandidate, _has_media_extension, _kind_for_url
from .controlled_fetch import _origin
from .security import validate_public_http_url

MAX_RESULTS = 50
MAX_PAYLOAD = 256_000
MAX_URL = 4096


def decode_dom_urls(payload: str, page_url: str) -> tuple[str, ...]:
    """Decode a JSON array of references; syntax/origin checks only, no DNS.

    The base is the trusted host-side page URL, not a document-controlled base
    element. Unknown formats, blobs, data URLs and cross-origin references
    are ignored. Results are not authorized media or verified file responses.
    """
    origin = _origin(page_url)
    if not isinstance(payload, str) or len(payload) > MAX_PAYLOAD:
        raise ValueError("Risposta DOM troppo grande o non valida.")
    try:
        values = json.loads(payload)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Risposta DOM non valida.") from exc
    if not isinstance(values, list) or len(values) > MAX_RESULTS:
        raise ValueError("Risposta DOM non valida o troppi risultati.")
    result = []
    seen = set()
    for value in values:
        if not isinstance(value, str) or not value or len(value) > MAX_URL:
            continue
        if any(ord(c) < 33 or ord(c) > 126 or c == "\\" for c in value):
            continue
        try:
            url = urldefrag(urljoin(page_url, value))[0]
            if _origin(url) != origin or not _has_media_extension(url):
                continue
        except ValueError:
            continue
        if url not in seen:
            seen.add(url)
            result.append(url)
    return tuple(result)


def validated_dom_candidates(payload: str, page_url: str) -> tuple[MediaCandidate, ...]:
    """Return candidate hints after validating their common public origin.

    Only the original page hostname needs DNS validation, since all accepted
    URLs share its HTTPS origin. Downloads still use the pinned network client
    and validate each actual destination and redirect before connection.
    No media request is performed here.
    """
    urls = decode_dom_urls(payload, page_url)
    if urls:
        validate_public_http_url(page_url)
    return tuple(MediaCandidate(url, _kind_for_url(url)) for url in urls)
