import subprocess
import sys
from pathlib import Path


def test_bughunt_script_passes():
    script_path = Path(__file__).resolve().parent / "test_bughunt.py"
    result = subprocess.run(
        [sys.executable, str(script_path)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    output = (result.stdout or "")[-2000:] + (result.stderr or "")[-1000:]
    assert result.returncode == 0, output
    assert "67 passed, 0 failed" in (result.stdout or "")


def test_bughunt_r2_script_passes():
    script_path = Path(__file__).resolve().parent / "test_bughunt_r2.py"
    result = subprocess.run(
        [sys.executable, str(script_path)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    output = (result.stdout or "")[-2000:] + (result.stderr or "")[-1000:]
    assert result.returncode == 0, output
    assert "67 passed, 0 failed" in (result.stdout or "")
