import sys
import time
import tempfile
import subprocess
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.watcher import DirectoryWatcher
import pydicom


def _make_dicom(path: Path) -> Path:
    ds = pydicom.Dataset()
    ds.PatientID = "WATCH-TEST"
    ds.PatientName = "Watch Test"
    ds.StudyInstanceUID = "1.2.3.4.5.6.7"
    ds.SeriesInstanceUID = "1.2.3.4.5.6.7.1"
    ds.SOPInstanceUID = "1.2.3.4.5.6.7.2"
    ds.Modality = "CT"
    ds.StudyDate = "20260706"
    ds.StudyTime = "120000"
    ds.PixelData = b"\x00\x01"
    ds.BitsAllocated = 8
    ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    ds.Rows = 1
    ds.Columns = 1
    ds.SamplesPerPixel = 1
    ds.save_as(path, implicit_vr=True, little_endian=True)
    return path


def test_watcher_detects_new_dicom_file():
    processed = []
    with tempfile.TemporaryDirectory() as tmp:
        watch_dir = Path(tmp) / "incoming"
        processed_dir = Path(tmp) / "processed"

        def cb(path: Path):
            processed.append(path.name)

        watcher = DirectoryWatcher(watch_dir, processed_dir, cb)
        watcher.start()
        try:
            dicom_path = watch_dir / "test.dcm"
            _make_dicom(dicom_path)
            time.sleep(1.5)
            assert "test.dcm" in processed
            assert (processed_dir / "test.dcm").exists()
        finally:
            watcher.stop()


def test_watcher_processes_existing_files():
    processed = []
    with tempfile.TemporaryDirectory() as tmp:
        watch_dir = Path(tmp) / "incoming"
        watch_dir.mkdir(parents=True)
        existing = watch_dir / "existing.dcm"
        _make_dicom(existing)

        processed_dir = Path(tmp) / "processed"

        def cb(path: Path):
            processed.append(path.name)

        watcher = DirectoryWatcher(watch_dir, processed_dir, cb)
        watcher.start()
        try:
            time.sleep(1.5)
            assert "existing.dcm" in processed
            assert (processed_dir / "existing.dcm").exists()
        finally:
            watcher.stop()


def test_watcher_ignores_non_dicom():
    processed = []
    with tempfile.TemporaryDirectory() as tmp:
        watch_dir = Path(tmp) / "incoming"
        processed_dir = Path(tmp) / "processed"

        def cb(path: Path):
            processed.append(path.name)

        watcher = DirectoryWatcher(watch_dir, processed_dir, cb)
        watcher.start()
        try:
            txt = watch_dir / "readme.txt"
            txt.write_text("hello")
            time.sleep(1)
            assert len(processed) == 0
            assert not (processed_dir / "readme.txt").exists()
        finally:
            watcher.stop()


def test_watcher_module_imports_without_watchdog():
    repo_root = Path(__file__).resolve().parent.parent
    code = (
        "import sys; "
        "sys.path.insert(0, '.'); "
        "sys.modules['watchdog']=None; "
        "sys.modules['watchdog.observers']=None; "
        "sys.modules['watchdog.events']=None; "
        "import src.watcher as w; "
        "print(w.HAS_WATCHDOG); "
        "print(w.Observer is None); "
        "print(w.FileSystemEventHandler is object)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = (result.stdout or "") + (result.stderr or "")
    assert result.returncode == 0, output
    lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    assert lines[-3:] == ["False", "True", "True"]


def test_watcher_start_raises_clear_importerror_without_watchdog():
    repo_root = Path(__file__).resolve().parent.parent
    code = (
        "import sys, tempfile; "
        "sys.path.insert(0, '.'); "
        "from pathlib import Path; "
        "sys.modules['watchdog']=None; "
        "sys.modules['watchdog.observers']=None; "
        "sys.modules['watchdog.events']=None; "
        "from src.watcher import DirectoryWatcher; "
        "tmp = Path(tempfile.mkdtemp()); "
        "w = DirectoryWatcher(tmp/'in', tmp/'out', lambda p: None); "
        "w.start()"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = (result.stdout or "") + (result.stderr or "")
    assert result.returncode != 0, output
    assert "ImportError" in output
    assert "watchdog is required for DirectoryWatcher" in output
    assert "pip install watchdog" in output

def test_watcher_preserves_processed_file_on_name_collision():
    processed = []
    with tempfile.TemporaryDirectory() as tmp:
        watch_dir = Path(tmp) / "incoming"
        processed_dir = Path(tmp) / "processed"

        def cb(path: Path):
            processed.append(path.name)

        watcher = DirectoryWatcher(watch_dir, processed_dir, cb)
        watcher.start()
        try:
            first = watch_dir / "study.dcm"
            first.write_bytes(b"first")
            time.sleep(1.5)
            second = watch_dir / "study.dcm"
            second.write_bytes(b"second")
            time.sleep(1.5)
        finally:
            watcher.stop()

        assert processed.count("study.dcm") == 2
        files = sorted(processed_dir.iterdir())
        assert len(files) == 2
        contents = sorted(p.read_bytes() for p in files)
        assert contents == [b"first", b"second"]
