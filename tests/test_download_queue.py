import pytest

from mycinema_downloader import download_queue as dq


def add(queue, tmp_path, name, kind="File video", height=None):
    return queue.add("https://example.test/" + name, str(tmp_path / name), kind, height)


def test_fifo_and_failure_does_not_block_next(tmp_path):
    queue = dq.DownloadQueue()
    first = add(queue, tmp_path, "one.mp4")
    second = add(queue, tmp_path, "two.mp4")
    assert queue.start_next().id == first.id
    assert queue.start_next() is None
    queue.finish(first.id, "failed", "network")
    assert queue.start_next().id == second.id
    queue.finish(second.id, "completed", second.target)
    assert queue.start_next() is None
    assert [job.state for job in queue.jobs] == ["failed", "completed"]


def test_pending_cancellation_and_removal(tmp_path):
    queue = dq.DownloadQueue()
    first = add(queue, tmp_path, "one.mp4")
    second = add(queue, tmp_path, "two.mp4")
    third = add(queue, tmp_path, "three.mp4")
    assert not queue.request_cancel(first.id)
    queue.remove(second.id)
    assert queue.start_next().id == third.id
    assert queue.jobs[0].state == "cancelled"


def test_active_cancel_waits_for_worker_and_keeps_real_outcome(tmp_path):
    queue = dq.DownloadQueue()
    first = add(queue, tmp_path, "one.mp4")
    second = add(queue, tmp_path, "two.mp4")
    queue.start_next()
    assert queue.request_cancel(first.id)
    assert not queue.request_cancel(first.id)
    assert queue.active.state == "cancelling"
    assert queue.start_next() is None
    with pytest.raises(ValueError):
        queue.remove(first.id)
    queue.finish(first.id, "completed", first.target)
    assert queue.jobs[0].state == "completed"
    assert queue.start_next().id == second.id


def test_progress_is_per_job_and_supports_large_sizes(tmp_path):
    queue = dq.DownloadQueue()
    first = add(queue, tmp_path, "one.mp4")
    second = add(queue, tmp_path, "two.mp4")
    queue.start_next()
    queue.update_progress(first.id, 2 ** 32, None)
    queue.update_progress(first.id, 10, None)
    queue.update_progress(second.id, 10, None)
    assert queue.jobs[0].received == 2 ** 32
    assert queue.jobs[1].received == 0


def test_duplicate_destination_and_quality_snapshot(tmp_path):
    queue = dq.DownloadQueue()
    first = add(queue, tmp_path, "one.video", "HLS", 720)
    assert first.max_height == 720
    with pytest.raises(ValueError, match="già presente"):
        add(queue, tmp_path, "one.video")
    assert add(queue, tmp_path, "two.mp4", height=720).max_height is None
    queue.request_cancel(first.id)
    assert add(queue, tmp_path, "one.video").id != first.id


def test_queue_limit_and_invalid_state(tmp_path, monkeypatch):
    monkeypatch.setattr(dq, "MAX_JOBS", 1)
    queue = dq.DownloadQueue()
    first = add(queue, tmp_path, "one.mp4")
    with pytest.raises(ValueError, match="piena"):
        add(queue, tmp_path, "two.mp4")
    with pytest.raises(ValueError):
        queue.finish(first.id, "completed")
    queue.remove(first.id)
    assert queue.start_next() is None


def test_queue_reserves_possible_mux_destination(tmp_path):
    queue = dq.DownloadQueue()
    exe = tmp_path / "ffmpeg.exe"
    exe.touch()
    first = queue.add("https://example.test/master.m3u8", str(tmp_path / "movie.video"),
                      "HLS", 720, ffmpeg=str(exe))
    assert first.ffmpeg == str(exe)
    assert first.max_height == 720
    with pytest.raises(ValueError, match="già presente"):
        add(queue, tmp_path, "movie.mkv")
    assert queue.start_next().ffmpeg == str(exe)


def test_queue_rejects_bad_mux_options(tmp_path):
    queue = dq.DownloadQueue()
    exe = tmp_path / "ffmpeg.exe"
    exe.touch()
    with pytest.raises(ValueError, match="FFmpeg"):
        queue.add("https://example.test/master.m3u8", str(tmp_path / "movie.video"),
                  "HLS", ffmpeg="ffmpeg")
    with pytest.raises(ValueError, match="formato automatico"):
        queue.add("https://example.test/master.m3u8", str(tmp_path / "movie.mp4"),
                  "HLS", ffmpeg=str(exe))
    direct = queue.add("https://example.test/movie.mp4", str(tmp_path / "movie.mp4"),
                       "File video", ffmpeg=str(exe))
    assert direct.ffmpeg is None
