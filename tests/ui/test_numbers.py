"""What the window shows is what the engine printed."""

import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from hfpredictor.engine import circuit
from hfpredictor.engine.runner import EngineInstall, EngineRunner
from hfpredictor.model.location import parse_grid
from hfpredictor.ui.charts import Metric
from hfpredictor.ui.main_window import MainWindow
from hfpredictor.ui.settings_store import SettingsStore

TARGET, PROGRAM = ("windows", "voacapl.exe") if sys.platform == "win32" else ("linux", "voacapl")
BUILT = Path(__file__).resolve().parents[2] / "build" / "engine" / TARGET


@pytest.mark.skipif(not (BUILT / PROGRAM).exists(), reason="engine not built")
def test_numbers_on_screen_equal_the_engine_output(app, tmp_path, monkeypatch):
    raw = []
    original = circuit.read_circuit
    monkeypatch.setattr(
        circuit, "read_circuit", lambda text, request: (raw.append(text), original(text, request))[1]
    )
    runner = EngineRunner(EngineInstall(BUILT / PROGRAM, BUILT / "data"), tmp_path / "jobs")
    window = MainWindow(
        lambda request, cancel: circuit.predict_circuit(runner, request, cancel),
        [],
        SettingsStore(tmp_path / "settings.json"),
        tmp_path / "sunspots.json",
        clock=lambda: datetime(2026, 12, 31, 9, tzinfo=UTC),
    )
    window.inputs.start.set_location(parse_grid("FN31pr"))
    window.inputs.end.set_location(parse_grid("JN58td"))
    deadline = time.monotonic() + 20
    while window.chart.result is None:
        assert time.monotonic() < deadline
        QApplication.processEvents()
        time.sleep(0.005)

    # Read the output again by words instead of columns.
    printed = {"SNR": [], "REL": [], "S DBW": [], "TANGLE": []}
    for line in raw[-1].splitlines():
        for label, rows in printed.items():
            if line.rstrip().endswith(f" {label}") and line[60:].split(maxsplit=1)[-1].strip() == label:
                rows.append(line.split()[1:10])
    result = window.chart.result
    for metric, label in zip(Metric, printed, strict=True):
        assert len(printed[label]) == 24
        for hour in range(24):
            row = printed[label][(hour - 1) % 24]  # the engine starts at 01 UTC
            shown = [metric.text(cell) for cell in result.cells[hour]]
            if metric is Metric.RELIABILITY:
                row = [f"{float(value) * 100:.0f}" for value in row]
            assert shown == row
    window.close()
