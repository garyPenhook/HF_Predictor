"""Start the program."""

import argparse
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QLockFile, QStandardPaths, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

import hfpredictor
from hfpredictor.app_paths import find_engine
from hfpredictor.data.heard import HeardStore
from hfpredictor.data.places import load_places
from hfpredictor.engine.circuit import predict_circuit
from hfpredictor.engine.coverage import map_key, read_map, run_map
from hfpredictor.engine.runner import EngineError, EngineRunner, clean_old_jobs
from hfpredictor.model.coverage import CoverageMap, MapRequest
from hfpredictor.model.location import parse_grid
from hfpredictor.service.map_store import MapStore
from hfpredictor.ui.location_input import Entry
from hfpredictor.ui.main_window import TITLE, MainWindow
from hfpredictor.ui.settings_store import SettingsStore

SELF_TEST_SECONDS = 25
# Not from __file__: in a package this file lies outside the hfpredictor folder.
ICON = Path(hfpredictor.__file__).parent / "data" / "icon.png"
RUNNING = "HFPredictorRunning"  # also in packaging/windows.iss


def main() -> int:
    parser = argparse.ArgumentParser(prog="hf-predictor")
    parser.add_argument(
        "--self-test",
        type=Path,
        metavar="FOLDER",
        help="predict one path, save a picture of the window in FOLDER, and exit",
    )
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("hf-predictor")
    app.setApplicationDisplayName(TITLE)
    app.setDesktopFileName("hf-predictor")  # so that Linux finds the menu entry's icon
    app.setWindowIcon(QIcon(str(ICON)))

    if args.self_test:
        args.self_test.mkdir(parents=True, exist_ok=True)
        settings = cache = args.self_test
    else:
        location = QStandardPaths.StandardLocation
        settings = Path(QStandardPaths.writableLocation(location.AppConfigLocation))
        cache = Path(QStandardPaths.writableLocation(location.CacheLocation))
    # Two copies would overwrite each other's saved places.
    lock = _lock(settings)
    if lock is None:
        QMessageBox.information(None, TITLE, f"{TITLE} is already running.")
        return 0
    running = _announce()  # noqa: F841  (held until the program ends)
    jobs = cache / "jobs"
    try:
        install = find_engine()
        runner = EngineRunner(install, jobs)
        places = load_places(install.data)
    except (EngineError, OSError) as error:
        if args.self_test:
            (args.self_test / "result.txt").write_text(f"failed: {error}", encoding="utf-8")
        else:
            QMessageBox.critical(None, TITLE, str(error))
        return 1
    clean_old_jobs(jobs)
    store = MapStore(cache / "maps")
    threading.Thread(target=store.tidy, daemon=True).start()

    def map_work(request: MapRequest, cancel: threading.Event) -> CoverageMap:
        key = map_key(runner, request)
        saved = store.get(key)
        if saved is not None:
            try:
                return read_map(saved, request)
            except ValueError:
                pass  # damaged, so calculate it again
        text = run_map(runner, request, cancel)
        store.put(key, text)
        return read_map(text, request)

    window = MainWindow(
        lambda request, cancel: predict_circuit(runner, request, cancel),
        places,
        SettingsStore(settings / "settings.json"),
        settings / "sunspots.json",
        map_work=map_work,
        heard=HeardStore(cache / "heard", places),
    )
    window.show()
    if args.self_test:
        return _self_test(app, window, args.self_test)
    return app.exec()


def _lock(folder: Path) -> QLockFile | None:
    """Hold this until the program ends. None if another copy is running."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass  # saving will fail later, with a message
    lock = QLockFile(str(folder / "running.lock"))
    lock.setStaleLockTime(0)  # only the end of the other program frees it
    if lock.tryLock(100) or lock.error() != QLockFile.LockError.LockFailedError:
        return lock
    return None


def _announce() -> object:
    """Let the Windows installer see that the program is open.

    Otherwise it would remove files that are in use, and leave half of them.
    """
    if sys.platform != "win32":
        return None
    import ctypes

    create = ctypes.WinDLL("kernel32").CreateMutexW
    create.restype = ctypes.c_void_p
    return create(None, False, RUNNING)


def _self_test(app: QApplication, window: MainWindow, folder: Path) -> int:
    window.inputs.start.set_location(parse_grid("IO91wm"), Entry.GRID)
    window.inputs.end.set_location(parse_grid("PM95vq"), Entry.GRID)
    check = QTimer(interval=100)

    def look() -> None:
        if window.chart.result is not None and not window.chart.stale:
            coverage = window.coverage
            if window.tabs.currentWidget() is window.group:
                rows = window.group.chart.rows
                if rows and rows[0].result is not None:
                    window.grab().save(str(folder / "group.png"))
                    app.exit(0)
            elif window.tabs.currentWidget() is not coverage:
                window.grab().save(str(folder / "circuit.png"))
                window.tabs.setCurrentWidget(coverage)
            elif coverage.map.result is not None and not coverage.map.stale:
                window.grab().save(str(folder / "map.png"))
                window.group.add_path()
                window.tabs.setCurrentWidget(window.group)

    check.timeout.connect(look)
    check.start()
    QTimer.singleShot(SELF_TEST_SECONDS * 1000, lambda: app.exit(2))
    code = app.exec()
    if app.windowIcon().pixmap(32).isNull():
        code = 3
    # A Windows program without a console cannot print.
    outcome = "passed" if code == 0 else f"failed ({code}): {window.status.text()}"
    (folder / "result.txt").write_text(outcome, encoding="utf-8")
    window.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
