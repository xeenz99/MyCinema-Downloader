"""Experimental local audio/video stream copy using an explicitly trusted FFmpeg.

No manifest, URL, shell, automatic executable download, or external network
protocol is passed to FFmpeg. This is not a sandbox for untrusted media.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import time

from .container_format import detect_suffix
from .file_output import atomic_download

MAX_BYTES = 20 * 1024**3
MAX_SECONDS = 600


def _cancel(event):
    if event is not None and event.is_set():
        raise InterruptedError("Unione annullata.")


def _input(path: Path) -> tuple[Path, str, int]:
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError("Traccia locale non valida.")
    size = path.stat().st_size
    if not 0 < size <= MAX_BYTES:
        raise ValueError("Dimensione della traccia fuori limite.")
    with path.open("rb") as source:
        prefix = source.read(4096)
    suffix = detect_suffix(prefix)
    if suffix in {".mp4", ".mov"} or (
        len(prefix) >= 16 and prefix[4:12] == b"ftypM4A "
        and 16 <= int.from_bytes(prefix[:4], "big") <= len(prefix)
    ):
        return path, "mov", size
    if suffix == ".ts":
        return path, "mpegts", size
    raise ValueError("Formato della traccia non supportato per l'unione.")


def mux_local_tracks(ffmpeg: str | Path, video: str | Path, audio: str | Path,
                     destination: str | Path, cancel_event=None) -> Path:
    """Copy the first video and audio streams into MKV, without re-encoding.

    Inputs must be complete local MP4/MOV/M4A or MPEG-TS files in a private
    staging directory. FFmpeg must be a trusted executable selected by the
    caller. Only explicit local file inputs are used. No overwrite.
    """
    _cancel(cancel_event)
    executable = Path(ffmpeg)
    if not executable.is_absolute() or not executable.is_file():
        raise ValueError("Indica un eseguibile FFmpeg locale affidabile.")
    executable = executable.resolve(strict=True)
    target = Path(destination).absolute()
    if target.suffix.lower() != ".mkv":
        raise ValueError("L'unione senza ricodifica richiede destinazione MKV.")
    if os.path.lexists(target):
        raise FileExistsError("Il file di destinazione esiste già.")
    video_path, video_format, video_size = _input(Path(video))
    audio_path, audio_format, audio_size = _input(Path(audio))
    if video_path == audio_path or video_size + audio_size > MAX_BYTES:
        raise ValueError("Tracce uguali o dimensione complessiva fuori limite.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mycinema-mux-", dir=target.parent) as stage:
        output = Path(stage) / "merged.mkv"
        command = [str(executable), "-nostdin", "-hide_banner", "-loglevel", "error", "-n"]
        for path, fmt in ((video_path, video_format), (audio_path, audio_format)):
            command += ["-protocol_whitelist", "file", "-f", fmt]
            if fmt == "mov":
                command += ["-enable_drefs", "0", "-use_absolute_path", "0"]
            command += ["-i", str(path)]
        command += ["-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "-1",
                    "-map_chapters", "-1", "-c", "copy", "-f", "matroska", str(output)]
        _cancel(cancel_event)
        process = subprocess.Popen(command, shell=False, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   cwd=stage, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + MAX_SECONDS
        try:
            while process.poll() is None:
                _cancel(cancel_event)
                if time.monotonic() >= deadline:
                    raise TimeoutError("Tempo massimo di unione superato.")
                if output.exists() and output.stat().st_size > MAX_BYTES:
                    raise ValueError("File unito oltre il limite consentito.")
                time.sleep(0.1)
            _cancel(cancel_event)
            if process.returncode != 0:
                raise ValueError("FFmpeg non ha completato l'unione delle tracce.")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        if not output.is_file() or not 0 < output.stat().st_size <= MAX_BYTES:
            raise ValueError("File unito mancante, vuoto o troppo grande.")
        with output.open("rb") as source:
            if detect_suffix(source.read(4096)) != ".mkv":
                raise ValueError("Contenitore risultante non riconosciuto.")
            source.seek(0)
            with atomic_download(target, cancel_event) as destination_file:
                while True:
                    _cancel(cancel_event)
                    chunk = source.read(256 * 1024)
                    if not chunk:
                        break
                    destination_file.write(chunk)
    return target
