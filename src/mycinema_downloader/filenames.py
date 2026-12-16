"""Safe, conservative filename suggestions for URL-derived downloads."""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from .analyzer import MediaCandidate

_VIDEO_SUFFIXES = {".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi", ".ts"}
_MIME_SUFFIX = {
    "video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov",
    "video/x-matroska": ".mkv", "video/x-msvideo": ".avi", "video/mp2t": ".ts",
}
_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])$", re.I)


def suggested_filename(candidate: MediaCandidate) -> str:
    """Never include query/fragment, path separators or a manifest extension.

    Use a neutral .video suffix when the actual container is unknown.
    A filename is not a media format detection or conversion.
    """
    raw = unquote(urlsplit(candidate.url).path.rsplit("/", 1)[-1])
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", raw).strip(" .")
    suffix = PurePosixPath(name).suffix.lower()
    if candidate.kind in {"HLS", "DASH"}:
        stem = PurePosixPath(name).stem if suffix else name
        extension = ".video"
    elif suffix in _VIDEO_SUFFIXES:
        stem = PurePosixPath(name).stem
        extension = suffix
    else:
        stem = PurePosixPath(name).stem if suffix else name
        extension = _MIME_SUFFIX.get(candidate.content_type.split(";", 1)[0].strip().lower(), ".video")
    stem = stem[:120].strip(" .") or "video"
    if _RESERVED.fullmatch(stem.split(".", 1)[0].strip()):
        stem = "_" + stem
    return stem + extension
