"""Cross-platform local negative test of the browser; not a network sandbox proof."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import subprocess
import sys
import threading
from urllib.request import build_opener, ProxyHandler


def test_browser_creates_dom_without_reaching_loopback():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu"
    env.pop("QTWEBENGINE_DISABLE_SANDBOX", None)
    script = Path(__file__).resolve().parents[1] / "scripts" / "probe_browser.py"
    try:
        # Positive control: the test server is genuinely reachable, with no proxy.
        opener = build_opener(ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{server.server_port}/control", timeout=5) as response:
            assert response.status == 204
        assert calls == ["/control"]
        calls.clear()
        process = subprocess.run(
            [sys.executable, str(script), str(server.server_port)],
            env=env, capture_output=True, text=True, timeout=40,
        )
        assert process.returncode == 0, process.stdout + process.stderr
        assert calls == []
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
