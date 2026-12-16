"""In-memory sequential download queue, owned by the UI thread."""
from __future__ import annotations

from dataclasses import dataclass, replace
import os
from pathlib import Path

MAX_JOBS = 100
TERMINAL = frozenset({"completed", "failed", "cancelled"})


@dataclass(frozen=True)
class DownloadJob:
    id: int
    url: str
    target: str
    kind: str
    max_height: int | None = None
    state: str = "pending"
    result: str = ""
    received: int = 0
    total: int | None = None
    ffmpeg: str | None = None


def _target_key(path: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _target_keys(target: str, ffmpeg: str | None) -> set[str]:
    keys = {_target_key(target)}
    if ffmpeg is not None:
        keys.add(_target_key(str(Path(target).with_suffix(".mkv"))))
    return keys


class DownloadQueue:
    """FIFO, at most one running job. No network or filesystem writes."""

    def __init__(self):
        self._jobs: list[DownloadJob] = []
        self._next_id = 1

    @property
    def jobs(self) -> tuple[DownloadJob, ...]:
        return tuple(self._jobs)

    @property
    def active(self) -> DownloadJob | None:
        return next((job for job in self._jobs if job.state in {"running", "cancelling"}), None)

    def _index(self, job_id: int) -> int:
        for i, job in enumerate(self._jobs):
            if job.id == job_id:
                return i
        raise KeyError(job_id)

    def add(self, url: str, target: str, kind: str, max_height: int | None = None,
            *, ffmpeg: str | None = None) -> DownloadJob:
        if len(self._jobs) >= MAX_JOBS:
            raise ValueError("Coda piena: rimuovi alcuni elementi.")
        if not url or not target or kind not in {"File video", "HLS", "DASH"}:
            raise ValueError("Download non valido.")
        ffmpeg = ffmpeg if kind == "HLS" else None
        if ffmpeg is not None:
            if not os.path.isabs(ffmpeg) or not os.path.isfile(ffmpeg):
                raise ValueError("Percorso FFmpeg non valido.")
            if Path(target).suffix.lower() not in {".video", ".mkv"}:
                raise ValueError("Per l'audio separato scegli il formato automatico .video o MKV.")
        keys = _target_keys(target, ffmpeg)
        if any(job.state not in TERMINAL and _target_keys(job.target, job.ffmpeg) & keys
               for job in self._jobs):
            raise ValueError("Destinazione già presente nella coda.")
        job = DownloadJob(self._next_id, url, os.path.abspath(target), kind,
                          max_height if kind == "HLS" else None, ffmpeg=ffmpeg)
        self._next_id += 1
        self._jobs.append(job)
        return job

    def start_next(self) -> DownloadJob | None:
        if self.active is not None:
            return None
        for i, job in enumerate(self._jobs):
            if job.state == "pending":
                self._jobs[i] = replace(job, state="running")
                return self._jobs[i]
        return None

    def update_progress(self, job_id: int, received: int, total: int | None):
        i = self._index(job_id)
        job = self._jobs[i]
        if job.state not in {"running", "cancelling"}:
            return
        if received < job.received or (total is not None and total <= 0):
            return
        self._jobs[i] = replace(job, received=received, total=total)

    def request_cancel(self, job_id: int) -> bool:
        """Return True only when a running worker needs a cancellation signal."""
        i = self._index(job_id)
        job = self._jobs[i]
        if job.state == "pending":
            self._jobs[i] = replace(job, state="cancelled")
        elif job.state == "running":
            self._jobs[i] = replace(job, state="cancelling")
            return True
        return False

    def finish(self, job_id: int, state: str, result: str = ""):
        """Record actual outcome; a late cancel does not undo a published file."""
        if state not in TERMINAL:
            raise ValueError("Esito non valido.")
        i = self._index(job_id)
        job = self._jobs[i]
        if job.state not in {"running", "cancelling"}:
            raise ValueError("Il download non è in esecuzione.")
        self._jobs[i] = replace(job, state=state, result=result)

    def remove(self, job_id: int):
        i = self._index(job_id)
        if self._jobs[i].state in {"running", "cancelling"}:
            raise ValueError("Annulla il download attivo prima di rimuoverlo.")
        del self._jobs[i]
