"""Conservative container hints from a bounded prefix, never a codec validator."""
from __future__ import annotations

_MP4_BRANDS = {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42",
               b"avc1", b"dash", b"M4V ", b"MSNV", b"cmfc", b"cmfs"}


def _vint(data: bytes, start: int, end: int, *, element_id: bool = False):
    """Read an EBML ID or finite size without crossing the containing element."""
    if start >= end or data[start] == 0:
        return None
    mask = 0x80
    width = 1
    while not data[start] & mask:
        mask >>= 1
        width += 1
    if width > (4 if element_id else 8) or start + width > end:
        return None
    value = int.from_bytes(data[start:start + width], "big")
    payload = value & ((1 << (7 * width)) - 1)
    if payload == (1 << (7 * width)) - 1:
        return None
    if element_id and payload == 0:
        return None
    return (value if element_id else payload), start + width


def _ebml_suffix(data: bytes) -> str | None:
    # DocType must be a direct child of the complete EBML header, not a byte
    # sequence found elsewhere in the file. Do not guess from the magic alone.
    if not data.startswith(b"\x1a\x45\xdf\xa3"):
        return None
    size = _vint(data, 4, len(data))
    if size is None:
        return None
    length, cursor = size
    end = cursor + length
    if end > len(data):
        return None
    suffix = None
    seen_doctype = False
    while cursor < end:
        ident = _vint(data, cursor, end, element_id=True)
        if ident is None:
            return None
        tag, cursor = ident
        size = _vint(data, cursor, end)
        if size is None:
            return None
        length, cursor = size
        stop = cursor + length
        if stop > end:
            return None
        if tag == 0x4282:
            if seen_doctype:
                return None
            seen_doctype = True
            suffix = {b"matroska": ".mkv", b"webm": ".webm"}.get(data[cursor:stop])
        cursor = stop
    return suffix


def detect_suffix(prefix: bytes) -> str | None:
    prefix = prefix[:4096]
    if prefix.startswith(b"\x1a\x45\xdf\xa3"):
        return _ebml_suffix(prefix)
    if len(prefix) >= 16 and prefix[4:8] == b"ftyp":
        size = int.from_bytes(prefix[:4], "big")
        if 16 <= size <= len(prefix) and (size - 16) % 4 == 0:
            brand = prefix[8:12]
            if brand == b"qt  ":
                return ".mov"
            if brand in _MP4_BRANDS:
                return ".mp4"
    if len(prefix) >= 12 and prefix[:4] == b"RIFF" and prefix[8:12] == b"AVI ":
        return ".avi"
    if len(prefix) >= 188 * 5 and all(
        prefix[i] == 0x47 and not (prefix[i + 1] & 0x80)
        and (prefix[i + 3] & 0x30) != 0
        for i in range(0, 188 * 5, 188)
    ):
        return ".ts"
    return None
