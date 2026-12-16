"""Experimental browser smoke test, only for a fixed synthetic HTML fixture.

This is not a browser for arbitrary pages. Request interception alone does not
establish a complete security boundary for untrusted JavaScript.
"""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
    QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor,
)


class BlockRequests(QWebEngineUrlRequestInterceptor):
    def __init__(self, parent):
        super().__init__(parent)
        self.blocked = []

    def interceptRequest(self, info):
        url = info.requestUrl()
        if (url.scheme() == "data"
                and info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame):
            return
        self.blocked.append(url.scheme())
        info.block(True)


def main():
    if os.environ.get("QTWEBENGINE_DISABLE_SANDBOX", "") not in ("", "0"):
        return 2
    if "--no-sandbox" in os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", ""):
        return 2
    app = QApplication([])
    profile = QWebEngineProfile()
    interceptor = BlockRequests(profile)
    profile.setUrlRequestInterceptor(interceptor)
    page = QWebEnginePage(profile)
    settings = page.settings()
    settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False)
    settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
    settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
    settings.setAttribute(QWebEngineSettings.WebAttribute.AutoLoadImages, True)
    loop = QEventLoop()
    result = {}
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)

    def receive(value):
        result["dom"] = value
        result["off_the_record"] = profile.isOffTheRecord()
        result["blocked"] = list(interceptor.blocked)
        loop.quit()

    def loaded(ok):
        if not ok:
            loop.quit()
            return
        # The fixture contains no external scripts or real video URL.
        page.runJavaScript(
            "JSON.stringify({videos:document.querySelectorAll('video').length,"
            "generated:document.querySelector('video')?.dataset.fixture || '',"
            "imageFailed:document.querySelector('img')?.dataset.failed || ''})",
            receive,
        )

    page.loadFinished.connect(loaded)
    timeout.start(15000)
    page.setHtml("""<!doctype html><meta charset="utf-8">
<script>
const video = document.createElement('video');
video.dataset.fixture = 'synthetic';
document.documentElement.appendChild(video);
const image = document.createElement('img');
image.onerror = () => { image.dataset.failed = 'yes'; };
image.src = 'https://example.invalid/fixture.png';
document.documentElement.appendChild(image);
</script>""")
    loop.exec()
    timeout.stop()
    # Destroy the page before its profile.
    page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    profile.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if not result:
        return 1
    try:
        dom = json.loads(result["dom"])
    except (ValueError, TypeError, KeyError):
        return 1
    return 0 if (result["off_the_record"] and "https" in result["blocked"]
                 and dom == {"videos": 1, "generated": "synthetic", "imageFailed": "yes"}) else 1


if __name__ == "__main__":
    raise SystemExit(main())
