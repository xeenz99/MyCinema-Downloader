from pathlib import Path
import shutil
import subprocess
import threading

import pytest

from mycinema_downloader import local_mux as mux

MP4 = b"\x00\x00\x00\x10ftypisom\x00\x00\x00\x00"
MKV = b"\x1a\x45\xdf\xa3\x8b\x42\x82\x88matroska"


@pytest.fixture
def files(tmp_path):
    exe, video, audio, target = [tmp_path / name for name in ("ffmpeg.exe", "video.mp4", "audio.mp4", "result.mkv")]
    exe.touch()
    video.write_bytes(MP4)
    audio.write_bytes(MP4)
    return exe, video, audio, target


def fake_process(monkeypatch, *, result=0, body=MKV):
    calls = []

    class Process:
        returncode = result

        def poll(self):
            return self.returncode

    def start(command, **kwargs):
        calls.append((command, kwargs))
        Path(command[-1]).write_bytes(body)
        return Process()

    monkeypatch.setattr(mux.subprocess, "Popen", start)
    return calls


def test_mux_uses_local_inputs_and_stream_copy(monkeypatch, files):
    calls = fake_process(monkeypatch)
    assert mux.mux_local_tracks(*files) == files[-1]
    command, kwargs = calls[0]
    assert kwargs["shell"] is False
    assert command.count("-protocol_whitelist") == 2
    assert command.count("file") == 2
    assert command.count("-enable_drefs") == 2
    assert command[command.index("-c") + 1] == "copy"
    assert "0:v:0" in command and "1:a:0" in command
    assert files[-1].read_bytes() == MKV
    assert not list(files[-1].parent.glob(".mycinema-*"))


@pytest.mark.parametrize("result,body", [(1, MKV), (0, b""), (0, b"not mkv")])
def test_bad_mux_never_publishes(monkeypatch, files, result, body):
    fake_process(monkeypatch, result=result, body=body)
    with pytest.raises(ValueError):
        mux.mux_local_tracks(*files)
    assert not files[-1].exists()
    assert not list(files[-1].parent.glob(".mycinema-*"))


def test_existing_destination_is_unchanged(monkeypatch, files):
    calls = fake_process(monkeypatch)
    files[-1].write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        mux.mux_local_tracks(*files)
    assert calls == []
    assert files[-1].read_bytes() == b"existing"


def test_rejects_playlist_disguised_as_video(monkeypatch, files):
    calls = fake_process(monkeypatch)
    files[1].write_bytes(b"#EXTM3U\nhttps://example.test/segment.ts")
    with pytest.raises(ValueError, match="Formato"):
        mux.mux_local_tracks(*files)
    assert calls == []


def test_cancel_kills_active_mux(monkeypatch, files):
    event = threading.Event()
    calls = []

    class Process:
        returncode = None

        def poll(self):
            return self.returncode

        def kill(self):
            calls.append("kill")
            self.returncode = -1

        def wait(self):
            calls.append("wait")

    def start(*args, **kwargs):
        event.set()
        return Process()

    monkeypatch.setattr(mux.subprocess, "Popen", start)
    with pytest.raises(InterruptedError):
        mux.mux_local_tracks(*files, cancel_event=event)
    assert calls == ["kill", "wait"]
    assert not files[-1].exists()


def test_real_ffmpeg_stream_copy_when_available(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("Optional FFmpeg/FFprobe not installed")
    video, audio, target = [tmp_path / name for name in ("video.ts", "audio.ts", "result.mkv")]
    for source, codec, path in [
        ("color=c=black:s=64x64:r=25", ["-c:v", "mpeg2video"], video),
        ("sine=frequency=440:sample_rate=48000", ["-c:a", "mp2"], audio),
    ]:
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i", source,
                        "-t", "1", *codec, "-f", "mpegts", str(path)], check=True, timeout=30)
    assert mux.mux_local_tracks(Path(ffmpeg).resolve(), video, audio, target) == target
    probe = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_name,codec_type",
                            "-of", "csv=p=0", str(target)], capture_output=True, text=True,
                           check=True, timeout=20)
    assert "mpeg2video,video" in probe.stdout
    assert "mp2,audio" in probe.stdout
