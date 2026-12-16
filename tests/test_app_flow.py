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

def test_extended_search_merges_results_and_preserves_static_candidates(monkeypatch):
    from mycinema_downloader.script_discovery import ScriptDiscovery

    application = QApplication.instance() or QApplication([])
    window = app.MainWindow()
    first = MediaCandidate("https://example.test/first.mp4", "File video")
    second = MediaCandidate("https://example.test/second.m3u8", "HLS")

    def analyze(url, **kwargs):
        kwargs["stats"].script_pages = 1
        return [first]

    def extended(url):
        assert url == "https://example.test/page"
        return ScriptDiscovery((first, second), 1, 0, False)

    monkeypatch.setattr(app, "analyze_url", analyze)
    monkeypatch.setattr(app, "discover_external_scripts", extended)
    try:
        assert not window.extended_search.isChecked()
        window.extended_search.setChecked(True)
        window.url.setText("https://example.test/page")
        window.analyze_button.click()
        wait_until(application, lambda: window.analyze_button.isEnabled())
        assert window.candidates == [first, second]
        assert window.table.rowCount() == 2
        assert "Script esterni analizzati: 1" in window.status.text()
        assert window.extended_search.isEnabled()
    finally:
        if window.analyzer is not None:
            window.analyzer.wait(6000)
        application.processEvents()
        window.close()


def test_extended_search_failure_preserves_static_candidates(monkeypatch):
    from mycinema_downloader.controlled_fetch import ResourceLimitError

    application = QApplication.instance() or QApplication([])
    window = app.MainWindow()
    candidate = MediaCandidate("https://example.test/first.mp4", "File video")

    def analyze(url, **kwargs):
        kwargs["stats"].script_pages = 1
        return [candidate]

    def extended(url):
        raise ResourceLimitError("budget")

    monkeypatch.setattr(app, "analyze_url", analyze)
    monkeypatch.setattr(app, "discover_external_scripts", extended)
    try:
        window.extended_search.setChecked(True)
        window.url.setText("https://example.test/page")
        window.analyze_button.click()
        wait_until(application, lambda: window.analyze_button.isEnabled())
        assert window.candidates == [candidate]
        assert "non disponibile" in window.status.text()
    finally:
        if window.analyzer is not None:
            window.analyzer.wait(6000)
        application.processEvents()
        window.close()


def test_extended_search_disabled_by_default(monkeypatch):
    application = QApplication.instance() or QApplication([])
    window = app.MainWindow()
    calls = []

    def analyze(url, **kwargs):
        kwargs["stats"].script_pages = 1
        return []

    monkeypatch.setattr(app, "analyze_url", analyze)
    monkeypatch.setattr(app, "discover_external_scripts", lambda url: calls.append(url))
    try:
        window.url.setText("https://example.test/page")
        window.analyze_button.click()
        wait_until(application, lambda: window.analyze_button.isEnabled())
        assert not calls
        assert window.candidates == []
    finally:
        if window.analyzer is not None:
            window.analyzer.wait(6000)
        application.processEvents()
        window.close()

def test_quality_selection_applies_only_to_hls(monkeypatch, tmp_path):
    application = QApplication.instance() or QApplication([])
    window = app.MainWindow()
    target = tmp_path / "movie.ts"
    received = []

    def download(url, destination, progress, cancel_event, **options):
        received.append(options)
        return target

    monkeypatch.setattr(app, "download_hls", download)
    monkeypatch.setattr(app.QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    try:
        assert not window.quality.isEnabled()
        window.show_candidates([MediaCandidate("https://example.test/stream.m3u8", "HLS"),
                                MediaCandidate("https://example.test/movie.mp4", "File video")], app.AnalysisStats())
        assert window.quality.isEnabled()
        window.quality.setCurrentIndex(window.quality.findData(720))
        window.table.selectRow(1)
        assert not window.quality.isEnabled()
        window.table.selectRow(0)
        assert window.quality.isEnabled()
        window.download_button.click()
        wait_until(application, lambda: window.download_button.isEnabled())
        assert received == [{"max_height": 720}]
    finally:
        if window.downloader is not None:
            window.downloader.wait(6000)
        application.processEvents()
        window.close()

def test_progress_distinguishes_unknown_size_and_published_file():
    application = QApplication.instance() or QApplication([])
    window = app.MainWindow()
    try:
        window.update_download_progress(2 ** 32, None)
        assert window.progress.maximum() == 0
        assert "4096.00 MiB" in window.download_details.text()
        window.update_download_progress(100, 100)
        assert window.progress.maximum() == 100
        assert window.progress.value() == 99
        window.download_done("video.mp4")
        assert window.progress.value() == 100
        window.update_download_progress(10, None)
        window.download_error("Errore di rete")
        assert window.progress.maximum() == 100
        assert window.progress.value() == 0
        assert "non completato" in window.download_details.text()
    finally:
        window.close()


def test_save_dialog_uses_safe_name_without_query(monkeypatch):
    application = QApplication.instance() or QApplication([])
    window = app.MainWindow()
    names = []
    def save(parent, caption, suggested):
        names.append(suggested)
        return "", ""
    monkeypatch.setattr(app.QFileDialog, "getSaveFileName", save)
    try:
        window.show_candidates([MediaCandidate("https://example.test/list.m3u8?secret=x", "HLS")], app.AnalysisStats())
        window.download_button.click()
        assert names == ["list.video"]
        assert window.downloader is None
    finally:
        window.close()
