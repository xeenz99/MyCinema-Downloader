"""Verify the shipped browser diagnostic command in an independent process."""
import subprocess
import sys


def test_browser_fixture_executes_javascript_and_blocks_external_image():
    process = subprocess.run(
        [sys.executable, "-m", "mycinema_downloader", "--browser-check"],
        capture_output=True, text=True, timeout=45,
    )
    assert process.returncode == 0, process.stdout + process.stderr


def test_fixture_uses_separate_synthetic_script_resource():
    import base64
    from html.parser import HTMLParser
    from mycinema_downloader.browser_probe import fixture_html

    class Scripts(HTMLParser):
        def __init__(self):
            super().__init__()
            self.sources = []

        def handle_starttag(self, tag, attrs):
            if tag == "script":
                self.sources.append(dict(attrs).get("src"))

    parser = Scripts()
    html = fixture_html()
    parser.feed(html)
    assert len(parser.sources) == 1
    assert parser.sources[0].startswith("data:text/javascript;base64,")
    script = base64.b64decode(parser.sources[0].split(",", 1)[1], validate=True)
    assert b"document.createElement('video')" in script
    assert b"https://example.invalid/synthetic.mp4" in script
    assert "synthetic.mp4" not in html
