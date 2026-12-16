"""Verify the shipped browser diagnostic command in an independent process."""
import subprocess
import sys


def test_browser_fixture_executes_javascript_and_blocks_external_image():
    process = subprocess.run(
        [sys.executable, "-m", "mycinema_downloader", "--browser-check"],
        capture_output=True, text=True, timeout=45,
    )
    assert process.returncode == 0, process.stdout + process.stderr
