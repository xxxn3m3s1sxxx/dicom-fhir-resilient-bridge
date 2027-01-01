import socket
import threading
from pathlib import Path

import src.__main__ as mainmod
from src.watcher import DirectoryWatcher


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _assert_run_stops_server_on_watcher_start_failure(monkeypatch, tmp_path, run_func):
    port = _free_port()
    started = {}

    real_start = mainmod.FhirServer.start

    def tracked_start(self):
        started["server"] = self
        return real_start(self)

    def boom(self):
        raise ImportError("watchdog is required for DirectoryWatcher. Install it with: pip install watchdog")

    monkeypatch.setattr(mainmod.FhirServer, "start", tracked_start)
    monkeypatch.setattr(DirectoryWatcher, "start", boom)

    err = {}

    def run():
        try:
            run_func(str(tmp_path), port)
        except Exception as e:
            err["e"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout=5)

    assert not t.is_alive()
    assert isinstance(err.get("e"), ImportError)

    try:
        conn = socket.create_connection(("127.0.0.1", port), timeout=1)
        conn.close()
        listening = True
    except Exception:
        listening = False

    srv = started.get("server")
    if srv is not None:
        try:
            srv.stop()
        except Exception:
            pass

    assert listening is False


def test_run_watch_stops_server_when_watcher_start_fails(monkeypatch, tmp_path):
    _assert_run_stops_server_on_watcher_start_failure(monkeypatch, tmp_path, mainmod.run_watch)


def test_run_demo_stops_server_when_watcher_start_fails(monkeypatch, tmp_path):
    _assert_run_stops_server_on_watcher_start_failure(monkeypatch, tmp_path, mainmod.run_demo)
