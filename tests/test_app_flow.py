"""Exercise the actual Qt window and worker signals without external network access."""
import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from mycinema_downloader import app
from mycinema_downloader.analyzer import MediaCandidate


def wait_until(application, predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        application.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("UI state did not update")


def test_analysis_selection_download_flow(monkeypatch, tmp_path):
    application = QApplication.instance() or QApplication([])
    window = app.MainWindow()
    target = tmp_path / "fixture.mp4"
    release = threading.Event()

    def analyze(url, **kwargs):
        assert url == "https://example.test/owned-video"
        kwargs["stats"].attempted = kwargs["stats"].inspected = 1
        return [MediaCandidate("https://example.test/fixture.mp4", "File video")]

    def download(url, destination, progress, cancel_event):
        assert url == "https://example.test/fixture.mp4"
        assert destination == str(target)
        assert release.wait(5)
        target.write_bytes(b"synthetic test data")
        progress(19, 19)
        return target

    monkeypatch.setattr(app, "analyze_url", analyze)
    monkeypatch.setattr(app, "download_file", download)
    monkeypatch.setattr(app.QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    try:
        assert not window.download_button.isEnabled()
        window.url.setText("https://example.test/owned-video")
        window.analyze_button.click()
        wait_until(application, lambda: window.download_button.isEnabled())
        assert window.table.rowCount() == 1
        assert window.table.currentRow() == 0
        window.download_button.click()
        assert not window.analyze_button.isEnabled()
        assert not window.download_button.isEnabled()
        assert window.cancel_button.isEnabled()
        release.set()
        wait_until(application, lambda: window.analyze_button.isEnabled())
        assert window.progress.value() == 100
        assert "completato" in window.status.text()
        assert target.read_bytes() == b"synthetic test data"
        assert not window.cancel_button.isEnabled()
    finally:
        release.set()
        for worker in (window.analyzer, window.downloader):
            if worker is not None:
                worker.wait(6000)
        application.processEvents()
        window.close()


def test_empty_analysis_clears_previous_selection(monkeypatch):
    application = QApplication.instance() or QApplication([])
    window = app.MainWindow()
    monkeypatch.setattr(app, "analyze_url", lambda *args, **kwargs: [])
    try:
        window.show_candidates([MediaCandidate("https://example.test/old.mp4", "File video")], app.AnalysisStats())
        assert window.table.rowCount() == 1
        window.url.setText("https://example.test/no-video")
        window.analyze_button.click()
        wait_until(application, lambda: window.analyze_button.isEnabled())
        assert window.table.rowCount() == 0
        assert window.candidates == []
        assert not window.download_button.isEnabled()
    finally:
        if window.analyzer is not None:
            window.analyzer.wait(6000)
        application.processEvents()
        window.close()
