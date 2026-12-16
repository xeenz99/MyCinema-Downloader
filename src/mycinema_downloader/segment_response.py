"""Validate HTTP responses before appending complete media segments."""
from __future__ import annotations


def segment_length(response, max_size: int) -> int | None:
    """Reject explicit document, partial, compressed and oversized responses."""
    if getattr(response, "status", 200) != 200 or response.headers.get("Content-Range") is not None:
        raise ValueError("Il server non ha restituito un segmento completo.")
    mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    if (mime.startswith("text/") or mime.endswith(("+json", "+xml")) or mime in {
        "application/json", "application/xml", "application/xhtml+xml",
        "application/vnd.apple.mpegurl", "application/x-mpegurl", "application/dash+xml",
    }):
        raise ValueError("Il server ha restituito un documento invece di un segmento.")
    if response.headers.get("Content-Encoding", "identity").strip().lower() != "identity":
        raise ValueError("Codifica HTTP del segmento non supportata.")
    raw = response.headers.get("Content-Length")
    if raw is None:
        return None
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 20:
        raise ValueError("Dimensione del segmento non valida.")
    expected = int(raw)
    if not 0 < expected <= max_size:
        raise ValueError("Dimensione del segmento non consentita.")
    return expected


def verify_segment_length(received: int, expected: int | None) -> None:
    if received == 0 or (expected is not None and received != expected):
        raise ValueError("Segmento incompleto: dimensione ricevuta non valida.")
