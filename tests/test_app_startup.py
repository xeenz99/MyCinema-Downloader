"""Verify the documented desktop entry point with a real Qt window."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from mycinema_downloader import app
from mycinema_downloader.__main__ import main as module_main


def test_main_starts_real_window_and_exits(monkeypatch):
    assert module_main is app.main
    application = QApplication.instance() or QApplication([])
    shown = []
    original_show = app.MainWindow.show

    def show_and_close(window):
        original_show(window)
        shown.append((window.isVisible(), window.windowTitle()))
        QTimer.singleShot(0, application.quit)

    monkeypatch.setattr(app.MainWindow, "show", show_and_close)
    assert app.main() == 0
    assert shown == [(True, "MyCinema Downloader")]
