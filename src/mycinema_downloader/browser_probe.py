"""Experimental browser smoke test, only for a fixed synthetic HTML fixture.

This is not a browser for arbitrary pages. Request interception alone does not
establish a complete security boundary for untrusted JavaScript.
"""
import base64
import json
import os

from .dom_results import decode_dom_urls

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
    QWebEngineUrlRequestInfo, QWebEngineUrlRequestInterceptor,
)


_FIXTURE_MEDIA = "https://example.invalid/synthetic.mp4"
_FIXTURE_SCRIPT = """
const video = document.createElement('video');
video.dataset.fixture = 'synthetic';
video.preload = 'none';
const source = document.createElement('source');
source.src = 'https://example.invalid/synthetic.mp4';
video.appendChild(source);
document.body.appendChild(video);
const image = document.createElement('img');
image.onerror = () => { image.dataset.failed = 'yes'; };
image.src = 'https://example.invalid/fixture.png';
document.body.appendChild(image);
"""
_FIXTURE_SCRIPT_URL = "data:text/javascript;base64," + base64.b64encode(
    _FIXTURE_SCRIPT.encode("utf-8")
).decode("ascii")


def fixture_html():
    """Only a compiled-in synthetic resource; no caller-supplied code or URL."""
    return (
        '<!doctype html><meta charset="utf-8">'
        '<meta http-equiv="Content-Security-Policy" '
        'content="default-src \'none\'; script-src data:; img-src https://example.invalid">'
        '<body><script src="' + _FIXTURE_SCRIPT_URL + '"></script></body>'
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
        if (info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeScript
                and bytes(url.toEncoded()).decode("ascii") == _FIXTURE_SCRIPT_URL):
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
        # The separate script is synthetic and embedded as an offline data resource.
        page.runJavaScript(
            "JSON.stringify({videos:document.querySelectorAll('video').length,"
            "generated:document.querySelector('video')?.dataset.fixture || '',"
            "source:document.querySelector('video source')?.getAttribute('src') || '',"
            "imageFailed:document.querySelector('img')?.dataset.failed || ''})",
            receive,
        )

    page.loadFinished.connect(loaded)
    timeout.start(15000)
    page.setHtml(fixture_html())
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
        # The synthetic page is deliberately not DNS-resolvable. Exercise
        # only structural decoding; real candidates require public validation.
        sources = decode_dom_urls(json.dumps([dom["source"]]), "https://example.invalid/fixture.html")
    except (ValueError, TypeError, KeyError):
        return 1
    return 0 if (result["off_the_record"] and "https" in result["blocked"]
                 and sources == (_FIXTURE_MEDIA,)
                 and dom == {"videos": 1, "generated": "synthetic",
                             "source": _FIXTURE_MEDIA, "imageFailed": "yes"}) else 1


if __name__ == "__main__":
    raise SystemExit(main())
