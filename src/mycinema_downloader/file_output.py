"""Safe publication of completed downloads without overwriting existing files."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import tempfile


@contextmanager
def atomic_download(target: Path, cancel_event=None):
    """Write to an exclusive temporary file beside the destination.

    Windows rename refuses existing destinations; on POSIX a hard link
    publishes without a race or overwriting another download.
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
        try:
            if os.name == "nt":
                os.rename(temporary, target)
            else:
                os.link(temporary, target)
        except FileExistsError as exc:
            raise FileExistsError("Il file di destinazione esiste già. Scegli un altro nome.") from exc
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
