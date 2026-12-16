"""Safe publication of completed downloads without overwriting existing files."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import tempfile

from .container_format import detect_suffix


@contextmanager
def atomic_download(target: Path, cancel_event=None, *, published: list[Path] | None = None):
    """Write to an exclusive temporary file beside the destination.

    Windows rename refuses existing destinations; on POSIX a hard link
    publishes without a race or overwriting another download.
    If a caller supplies published, a neutral .video destination can receive
    a recognized container suffix before publication. Explicit suffixes stay unchanged.
    """
    if not target.name or target.name in {".", ".."}:
        raise ValueError("Nome file di destinazione non valido.")
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(target):
        raise FileExistsError("Il file di destinazione esiste già. Scegli un altro nome.")
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Download annullato.")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".mycinema-", suffix=".part",
            dir=target.parent, delete=False,
        ) as output:
            temporary = Path(output.name)
            yield output
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Download annullato.")
            output.flush()
            os.fsync(output.fileno())
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Download annullato.")
        final_target = target
        if published is not None and target.suffix.lower() == ".video":
            with temporary.open("rb") as source:
                suffix = detect_suffix(source.read(4096))
            if suffix:
                final_target = target.with_suffix(suffix)
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Download annullato.")

        def publish(destination):
            if os.name == "nt":
                os.rename(temporary, destination)
            else:
                os.link(temporary, destination)

        try:
            try:
                publish(final_target)
            except FileExistsError:
                if final_target == target:
                    raise
                # Preserve the recognized-name collision and use the original
                # neutral name, also with exclusive publication.
                final_target = target
                publish(final_target)
        except FileExistsError as exc:
            raise FileExistsError("Il file di destinazione esiste già. Scegli un altro nome.") from exc
        if published is not None:
            published.append(final_target)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
