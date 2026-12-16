"""Experimental WebEngine probe: fixed synthetic document, never a remote URL."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
    QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor,
)


class OfflineInterceptor(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        # setHtml uses a data URL for the main document. Deny other requests.
        allowed = (
            info.requestUrl().scheme() == "data"
            and info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
        )
        info.block(not allowed)


class OfflinePage(QWebEnginePage):
    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        return bool(is_main_frame and url.scheme() == "data")

    def createWindow(self, window_type):
        return None


def main() -> int:
    # Only the test server's port is accepted. No arbitrary HTML or URL input.
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        return 2
    port = int(sys.argv[1])
    if not 1 <= port <= 65535:
        return 2
    if os.environ.get("QTWEBENGINE_DISABLE_SANDBOX", "") not in ("", "0"):
        return 2
    if "--no-sandbox" in os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""):
        return 2

    app = QApplication([])
    profile = QWebEngineProfile()
    if not profile.isOffTheRecord():
        return 3
    interceptor = OfflineInterceptor(profile)
    profile.setUrlRequestInterceptor(interceptor)
    profile.downloadRequested.connect(lambda request: request.cancel())
    page = OfflinePage(profile)
    settings = page.settings()
    for attribute in (
        "LocalContentCanAccessRemoteUrls", "LocalContentCanAccessFileUrls",
        "JavascriptCanOpenWindows", "JavascriptCanAccessClipboard",
        "JavascriptCanPaste", "DnsPrefetchEnabled", "PluginsEnabled",
    ):
        settings.setAttribute(getattr(QWebEngineSettings.WebAttribute, attribute), False)

    result = {"finished": False}

    def finish(ok):
        if not result["finished"]:
            result["finished"] = True
            app.exit(0 if ok else 1)

    def verify():
        page.runJavaScript(
            'Boolean(document.querySelector("video[data-probe=ready]"))',
            lambda value: finish(value is True),
        )

    def loaded(ok):
        if not ok:
            finish(False)
            return
        QTimer.singleShot(800, verify)

    page.loadFinished.connect(loaded)
    page.renderProcessTerminated.connect(lambda *_: finish(False))
    QTimer.singleShot(15000, lambda: finish(False))
    # No external scripts and no media URL. The loopback image is a negative test.
    html = """<!doctype html><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; script-src 'unsafe-inline'; img-src http://127.0.0.1:*">
    <body><script>
    const video = document.createElement('video');
    video.setAttribute('data-probe', 'ready');
    document.body.appendChild(video);
    const image = new Image();
    image.src = 'http://127.0.0.1:PORT/blocked';
    document.body.appendChild(image);
    </script></body>""".replace("PORT", str(port))
    QTimer.singleShot(0, lambda: page.setHtml(html))
    try:
        return app.exec()
    finally:
        page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        profile.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


if __name__ == "__main__":
    raise SystemExit(main())
