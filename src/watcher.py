import time
import logging
import threading
import uuid
from pathlib import Path
from typing import Callable, Optional

logger = logging.getLogger("SABES_System_Architect")

try:
    from watchdog.observers import Observer
    from watchdog.events import FileSystemEventHandler
    HAS_WATCHDOG = True
except ImportError:
    Observer = None
    FileSystemEventHandler = object
    HAS_WATCHDOG = False


class _DicomHandler(FileSystemEventHandler):
    def __init__(self, process_callback: Callable[[Path], None],
                 processed_dir: Path):
        self.process_callback = process_callback
        self.processed_dir = processed_dir
        self.processed_dir.mkdir(parents=True, exist_ok=True)

    def on_created(self, event):
        if event.is_directory:
            return
        src = Path(event.src_path)
        if src.suffix.lower() in (".dcm", ".dicm"):
            self._handle(src)

    def on_moved(self, event):
        if event.is_directory:
            return
        dest = Path(event.dest_path)
        if dest.suffix.lower() in (".dcm", ".dicm"):
            self._handle(dest)

    def _safe_target(self, filepath: Path) -> Path:
        target = self.processed_dir / filepath.name
        if target.exists():
            unique = uuid.uuid4().hex[:12]
            target = self.processed_dir / f"{filepath.stem}.{unique}{filepath.suffix}"
        return target

    def _handle(self, filepath: Path) -> None:
        logger.info(f"Watcher detected: {filepath.name}")
        try:
            self.process_callback(filepath)
            target = self._safe_target(filepath)
            filepath.replace(target)
            logger.info(f"Moved to processed/: {target.name}")
        except Exception as e:
            logger.error(f"Watcher failed on {filepath.name}: {e}")


class DirectoryWatcher:
    def __init__(self, watch_dir: Path, processed_dir: Path,
                 process_callback: Callable[[Path], None]):
        self.watch_dir = watch_dir
        self.processed_dir = processed_dir
        self.process_callback = process_callback
        self._observer: Optional[Observer] = None
        self._thread: Optional[threading.Thread] = None

    def _safe_target(self, filepath: Path) -> Path:
        target = self.processed_dir / filepath.name
        if target.exists():
            unique = uuid.uuid4().hex[:12]
            target = self.processed_dir / f"{filepath.stem}.{unique}{filepath.suffix}"
        return target

    def start(self) -> None:
        if not HAS_WATCHDOG:
            raise ImportError("watchdog is required for DirectoryWatcher. "
                              "Install it with: pip install watchdog")

        self.watch_dir.mkdir(parents=True, exist_ok=True)
        self.processed_dir.mkdir(parents=True, exist_ok=True)

        self._process_existing()

        handler = _DicomHandler(self.process_callback, self.processed_dir)
        self._observer = Observer()
        self._observer.schedule(handler, str(self.watch_dir), recursive=False)
        self._observer.start()
        logger.info(f"DirectoryWatcher watching: {self.watch_dir}")

    def _process_existing(self) -> None:
        for f in sorted(self.watch_dir.iterdir()):
            if f.suffix.lower() in (".dcm", ".dicm") and f.is_file():
                logger.info(f"Watcher processing existing: {f.name}")
                try:
                    self.process_callback(f)
                    target = self._safe_target(f)
                    f.replace(target)
                except Exception as e:
                    logger.error(f"Watcher failed on existing {f.name}: {e}")

    def stop(self) -> None:
        if self._observer:
            self._observer.stop()
            self._observer.join(timeout=5)
            logger.info("DirectoryWatcher stopped")
