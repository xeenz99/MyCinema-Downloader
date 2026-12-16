"""Conservative container hints from a bounded prefix, never a codec validator."""
from __future__ import annotations

_MP4_BRANDS = {b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42",
               b"avc1", b"dash", b"M4V ", b"MSNV", b"cmfc", b"cmfs"}


def detect_suffix(prefix: bytes) -> str | None:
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
