"""Run the experimental fixed browser fixture in a separate Qt process."""
import json
from pathlib import Path
import subprocess
import sys


def test_browser_fixture_executes_javascript_and_blocks_external_image():
    script = Path(__file__).with_name("fixtures") / "browser_probe.py"
    process = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True, text=True, timeout=45,
    )
    assert process.returncode == 0, process.stderr
    result = json.loads(process.stdout.strip().splitlines()[-1])
    assert result["off_the_record"] is True
    assert json.loads(result["dom"]) == {
        "videos": 1, "generated": "synthetic", "imageFailed": "yes",
    }
    assert "https" in result["blocked"]
