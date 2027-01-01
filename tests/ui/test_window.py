"""The window, with a stand-in for the engine whose timing is controlled."""

import json
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from data.test_glotec import make_map
from hfpredictor import __version__
from hfpredictor.__main__ import _lock
from hfpredictor.data.places import Place
from hfpredictor.data.space_weather import SpaceWeather
from hfpredictor.data.sunspots import SunspotTable
from hfpredictor.engine.runner import EngineCancelled, EngineFailed
from hfpredictor.model.circuit import (
    HAM_BANDS,
    Antenna,
    AntennaKind,
    Cell,
    CircuitResult,
    Usability,
)
from hfpredictor.model.location import Location, parse_grid
from hfpredictor.ui.charts import Metric, _live_hour
from hfpredictor.ui.inputs import Frequencies, Listener, parse_frequencies
from hfpredictor.ui.location_input import Entry
from hfpredictor.ui.main_window import MainWindow
from hfpredictor.ui.settings_store import SettingsStore

LONDON, TOKYO = parse_grid("IO91wm"), parse_grid("PM95vq")
PLACES = [
    Place("JA Japan", "country", Location(36.4, 138.4, "JA Japan")),
    Place("Aberdeen", "SD, USA", Location(45.5, -98.5, "Aberdeen, SD, USA")),
    Place("Aberdeen", "Scotland", Location(57.2, -2.1, "Aberdeen, Scotland")),
]
NOW = datetime(2026, 12, 31, 14, 5, tzinfo=UTC)
CALM = SpaceWeather(NOW, NOW, 113, 19, 3.0, 0, 0, 0, 0)


def no_internet():
    raise OSError("no internet")


def quiet_map(flux):
    return make_map(NOW)


CELL = Cell("2F2", 8.1, 0.9, 10, -110, -160, 50, 0.95, 2.5, 1.5)


class Engine:
    """Answers at once, or when `go` is set if it is told to wait."""

    def __init__(self):
        self.requests = []
        self.error = None
        self.go = threading.Event()
        self.go.set()
        self.running = threading.Event()
        self.stopped = 0

    def __call__(self, request, cancel):
        self.requests.append(request)
        self.running.set()
        while not self.go.wait(0.002):
            if cancel.is_set():
                self.stopped += 1
                raise EngineCancelled("cancelled")
        if self.error:
            raise self.error
        # The power shows which request an answer belongs to.
        cell = replace(CELL, snr=request.power_kw * 1000)
        bands = len(request.bands)
        return CircuitResult(request, 9560, 32, 336, (12.0,) * 24, ((cell,) * bands,) * 24)


def wait_for(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            texts = [
                w.status.text() for w in QApplication.topLevelWidgets() if hasattr(w, "status")
            ]
            raise AssertionError(f"waited too long; status: {texts}")
        QApplication.processEvents()
        time.sleep(0.002)


@pytest.fixture
def engine():
    return Engine()


@pytest.fixture
def open_window(app, engine, tmp_path):
    windows = []

    def open_it(**options):
        window = MainWindow(
            engine,
            PLACES,
            SettingsStore(tmp_path / "settings.json"),
            tmp_path / "sunspots.json",
            **{"fetch_weather": no_internet, "fetch_map": quiet_map, "clock": lambda: NOW}
            | options,
        )
        window._pause.setInterval(1)
        window.show()
        windows.append(window)
        return window

    yield open_it
    engine.go.set()
    for window in windows:
        window.close()


@pytest.fixture
def window(open_window):
    return open_window()


def set_path(window, start=LONDON, end=TOKYO):
    window.inputs.start.set_location(start, Entry.GRID)
    window.inputs.end.set_location(end, Entry.GRID)


def fresh(window):
    return lambda: window.chart.result is not None and not window.chart.stale


def type_into(end, text):
    """Type as a user does, one key at a time."""
    end.edit.clear()
    for letter in text:
        event = QKeyEvent(QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, letter)
        QApplication.sendEvent(end.edit, event)


# Entering locations


def test_grid_entry(window):
    end = window.inputs.start
    end.kind.setCurrentIndex(end.kind.findData(Entry.GRID))
    type_into(end, "io91WM")
    assert end.location() == LONDON
    assert end.message.text() == "51.52 N  0.13 W   IO91wm"
    type_into(end, "IO91w")
    assert end.location() is None
    assert "2, 4 or 6" in end.message.text()


def test_coordinate_entry(window):
    end = window.inputs.start
    end.kind.setCurrentIndex(end.kind.findData(Entry.COORDINATES))
    type_into(end, "51 30 N 0 7 W")
    assert end.location().latitude == 51.5
    type_into(end, "95, 0")
    assert end.location() is None
    assert "90 S to 90 N" in end.message.text()


def test_place_entry(window):
    end = window.inputs.end
    type_into(end, "jap")
    assert end.location() is None
    assert end._model.stringList() == ["JA Japan, country"]
    end._completer.activated.emit("JA Japan, country")
    assert end.location().name == "JA Japan"


def test_enter_takes_the_first_suggestion(window):
    end = window.inputs.end
    type_into(end, "aberd")
    assert "Choose from the list" in end.message.text()
    end.edit.returnPressed.emit()
    assert end.location().name == "Aberdeen, SD, USA"


def press(widget, key):
    QApplication.sendEvent(
        widget, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    )


@pytest.mark.parametrize("leave", [Qt.Key.Key_Escape, Qt.Key.Key_Tab, Qt.Key.Key_Return])
def test_box_and_location_agree_after_moving_through_the_list(window, leave):
    end = window.inputs.end
    window.activateWindow()
    end.edit.setFocus()
    wait_for(end.edit.hasFocus)
    type_into(end, "aberd")
    wait_for(end._completer.popup().isVisible)
    for _ in range(2):
        press(end._completer.popup(), Qt.Key.Key_Down)
        assert end.edit.text() == end.location().name
    press(end._completer.popup(), leave)
    QApplication.processEvents()
    assert end.edit.text() == end.location().name == "Aberdeen, Scotland"


def test_moving_past_the_end_of_the_list_returns_to_the_typed_text(window):
    end = window.inputs.end
    window.activateWindow()
    end.edit.setFocus()
    wait_for(end.edit.hasFocus)
    type_into(end, "aberd")
    wait_for(end._completer.popup().isVisible)
    for _ in range(3):
        press(end._completer.popup(), Qt.Key.Key_Down)
    assert end.edit.text() == "aberd"
    assert end.location() is None


def test_enter_in_an_empty_box_chooses_nothing(window):
    end = window.inputs.end
    type_into(end, "jap")
    end.edit.clear()
    end.edit.returnPressed.emit()
    assert end.location() is None
    type_into(end, "jap")
    end.set_location(None)
    end.edit.returnPressed.emit()
    assert end.location() is None


def test_place_box_also_understands_grids_and_coordinates(window):
    end = window.inputs.end
    type_into(end, "IO91wm")
    assert end.location() == LONDON
    type_into(end, "10.5, -20")
    assert end.location() == Location(10.5, -20)
    type_into(end, "nowhere")
    assert end.location() is None
    assert "No such place" in end.message.text()


def test_changing_the_kind_keeps_the_exact_location(window):
    end = window.inputs.end
    precise = Location(12.3456789, -98.7654321, "Mast")
    end.set_location(precise, Entry.PLACE)
    for entry, text in ((Entry.GRID, "EK02oi"), (Entry.COORDINATES, "12.3457, -98.7654"),
                        (Entry.PLACE, "Mast")):  # fmt: skip
        end.kind.setCurrentIndex(end.kind.findData(entry))
        assert end.edit.text() == text
        assert end.location() == precise


def test_clearing_removes_the_location(window):
    set_path(window)
    window.inputs.end.edit.clear()
    assert window.inputs.end.location() is None


def test_saved_places_come_first_in_both_ends(window):
    window.saved.save(Location(1, 2, "Aberdeen shack"))
    for end in (window.inputs.start, window.inputs.end):
        end.kind.setCurrentIndex(end.kind.findData(Entry.PLACE))
        type_into(end, "aberdeen")
        assert "Aberdeen shack, saved" in end._model.stringList()
    window.saved.forget("Aberdeen shack")
    assert window.saved.own == []


def test_the_version_is_in_view(window):
    assert window.version.isVisible()
    assert window.version.text() == f"Version {__version__}"


# Predicting


def test_the_month_starts_at_the_windows_own_clock(open_window):
    window = open_window(clock=lambda: datetime(2031, 3, 1, tzinfo=UTC))
    assert (window.inputs.month.currentText(), window.inputs.year.value()) == ("March", 2031)


def test_prediction_appears(window, engine):
    assert "needs a location" not in window.heading.text()
    set_path(window)
    wait_for(fresh(window))
    assert window.heading.text() == "IO91wm → PM95vq"
    assert "Monthly median prediction, December 2026" in window.details.text()
    assert window.best_now.text() == "Best band at 14 UTC: 80 m"
    assert engine.requests[-1].bands == HAM_BANDS
    # It opens on the best band at this hour.
    assert window.selection_title.text() == "80 m (3.6 MHz) at 14 UTC: Good"


def test_missing_location_is_explained(window, engine):
    window.inputs.start.set_location(LONDON)
    wait_for(lambda: "needs a location" in window.status.text())
    assert '"To"' in window.status.text()
    assert engine.requests == []


def test_same_place_is_explained(window, engine):
    set_path(window, LONDON, LONDON)
    wait_for(lambda: "same place" in window.status.text())
    assert engine.requests == []


def test_change_during_a_run_never_shows_the_old_answer(window, engine):
    set_path(window)
    wait_for(fresh(window))
    engine.go.clear()
    shown = []
    original = window.chart.set_result
    window.chart.set_result = lambda result: (shown.append(result), original(result))
    for watts in (200, 300, 400):
        engine.running.clear()
        window.inputs.power.setValue(watts)
        assert window.chart.stale
        wait_for(engine.running.is_set)
        assert window.chart.stale
    engine.go.set()
    wait_for(fresh(window))
    assert [result.cells[0][0].snr for result in shown] == [400]
    assert engine.stopped == 2


def test_answer_already_on_its_way_is_dropped(window, engine):
    """The engine has finished, but the input changes before the window hears it."""
    set_path(window)
    wait_for(fresh(window))
    window.inputs.power.setValue(200)
    window.calculate()
    time.sleep(0.1)  # the answer is now waiting in the main thread's queue
    window.inputs.power.setValue(300)
    window._pause.stop()
    QApplication.processEvents()
    assert window.chart.stale
    assert window.chart.result.request.power_kw == 0.1


def test_bad_input_after_a_result_marks_it_out_of_date(window):
    set_path(window)
    wait_for(fresh(window))
    type_into(window.inputs.end, "PM9")
    wait_for(lambda: "out of date" in window.status.text())
    assert window.chart.stale
    type_into(window.inputs.end, "PM95vq")
    wait_for(fresh(window))


def test_changing_back_needs_no_new_run(window, engine):
    set_path(window)
    wait_for(fresh(window))
    window._pause.setInterval(10_000)
    window.inputs.power.setValue(200)
    window.inputs.power.setValue(100)
    runs = len(engine.requests)
    window.calculate()
    assert not window.chart.stale
    assert len(engine.requests) == runs


def test_engine_failure_is_shown_and_can_be_reported(window, engine, tmp_path, monkeypatch):
    job = tmp_path / "job-1"
    job.mkdir()
    (job / "voacapx.dat").write_text("deck")
    engine.error = EngineFailed("The engine failed (code 2): bad\nmore", job)
    set_path(window)
    wait_for(lambda: "No prediction" in window.status.text())
    assert window.status.text() == "No prediction. The engine failed (code 2): bad"
    assert window.report_button.isVisible()
    target = tmp_path / "report.zip"
    monkeypatch.setattr("hfpredictor.ui.main_window.ask_save_name", lambda *a: str(target))
    window.report_button.click()
    assert target.stat().st_size > 0
    engine.error = None
    window.inputs.power.setValue(50)
    assert not window.report_button.isVisible()
    wait_for(fresh(window))


def test_closing_during_a_run_stops_it(window, engine):
    engine.go.clear()
    set_path(window)
    wait_for(engine.running.is_set)
    start = time.monotonic()
    window.close()
    assert time.monotonic() - start < 2
    assert engine.stopped == 1


def test_every_control_during_a_run(window, engine):
    set_path(window)
    wait_for(fresh(window))
    engine.go.clear()
    inputs = window.inputs
    for action in (
        window.swl_button.click, window.ham_button.click, inputs.swap.click,
        lambda: inputs.path.setCurrentIndex(1), lambda: inputs.month.setCurrentIndex(10),
        lambda: inputs.bands.setCurrentIndex(1), lambda: inputs.noise.setValue(155),
        lambda: inputs.radio_mode.setCurrentIndex(2),
        *(button.click for button in window.metric_buttons.values()),
        lambda: window.chart.select(3, 2),
    ):  # fmt: skip
        action()
        wait_for(lambda: not window._pause.isActive())
        window.grab()
    engine.go.set()
    wait_for(fresh(window))
    assert window.chart.result.request == inputs.request()


# Inputs


def test_mode_sets_what_is_needed(window):
    window.inputs.radio_mode.setCurrentText("SSB")
    assert window.inputs.required_snr.value() == 45


def test_ham_and_swl_keep_their_own_inputs(window):
    set_path(window)
    window.inputs.power.setValue(5)
    window.swl_button.click()
    request_start = window.inputs.start.location()
    assert (request_start, window.inputs.end.location()) == (None, LONDON)
    assert window.inputs.required_snr.value() == 67
    assert window.inputs.receive_antenna.antenna() == Antenna(AntennaKind.WHIP)
    window.inputs.start.set_location(TOKYO)
    window.ham_button.click()
    assert (window.inputs.start.location(), window.inputs.end.location()) == (LONDON, TOKYO)
    assert window.inputs.power.value() == 5
    window.swl_button.click()
    assert window.inputs.start.location() == TOKYO


def test_sunspots_show_both_numbers(window):
    window.inputs.year.setValue(2026)
    window.inputs.month.setCurrentIndex(11)
    assert window.inputs.sunspot_label.text().startswith("Sunspots: 81 (57 used)")
    set_path(window)
    assert window.inputs.request().sunspots == 57
    window.inputs.year.setValue(2060)
    with pytest.raises(ValueError, match="Type one"):
        window.inputs.request()
    window.inputs.predicted.setChecked(False)
    window.inputs.typed_sunspots.setValue(100)
    assert window.inputs.request().sunspots == 70


@pytest.mark.parametrize("text, count", [("9.65", 1), ("9.65, 11.7;15 15", 3), ("14.074", 1)])
def test_typed_frequencies(text, count):
    assert len(parse_frequencies(text)) == count


@pytest.mark.parametrize(
    "text", ["", "abc", "1.8", "50", "nan", "9,65", " ".join(map(str, range(3, 20)))]
)
def test_bad_typed_frequencies(text):
    with pytest.raises(ValueError):
        parse_frequencies(text)


def test_scrolling_does_not_change_values(window):
    box = window.inputs.power
    event = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip
    window.inputs.start.edit.setFocus()
    QApplication.sendEvent(box, event)
    assert box.value() == 100


def test_update_success_and_failure(open_window):
    table = SunspotTable("test", "2027-01-01", {"2026-12": 120.0})
    outcomes = [OSError("no internet"), table]

    def update(path):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    window = open_window(update=update)
    window.inputs.year.setValue(2026)
    window.inputs.month.setCurrentIndex(11)
    button = window.inputs.update_button
    button.click()
    assert not button.isEnabled()
    wait_for(button.isEnabled)
    assert "failed" in button.text()
    assert "81 (57 used)" in window.inputs.sunspot_label.text()
    button.click()
    wait_for(button.isEnabled)
    assert "120 (84 used)" in window.inputs.sunspot_label.text()


# Space weather


def test_nothing_is_fetched_until_asked(open_window):
    calls = []
    window = open_window(fetch_weather=lambda: calls.append(1) or CALM)
    set_path(window)
    wait_for(fresh(window))
    assert calls == []
    assert window.space_weather.values.text() == "Not fetched"
    window.space_weather.button.click()
    wait_for(window.space_weather.button.isEnabled)
    assert calls == [1]
    assert "Solar flux 113   A 19   K 3.0" in window.space_weather.values.text()
    assert window.space_weather.advice.text() == ""


def test_space_weather_never_changes_the_prediction(open_window, engine):
    window = open_window(fetch_weather=lambda: replace(CALM, blackout=3, storm=4))
    set_path(window)
    wait_for(fresh(window))
    runs, request = len(engine.requests), window.inputs.request()
    window.space_weather.button.click()
    wait_for(window.space_weather.button.isEnabled)
    advice = window.space_weather.advice.text()
    assert "Strong radio blackout" in advice and "Severe geomagnetic storm" in advice
    assert "without this" in advice
    assert len(engine.requests) == runs and window.inputs.request() == request
    assert not window.chart.stale


def test_failed_fetch_keeps_the_last_numbers_until_they_are_old(open_window):
    outcomes, now = [CALM], [NOW]

    def fetch():
        if not outcomes:
            raise OSError("no internet")
        return outcomes.pop()

    window = open_window(fetch_weather=fetch, clock=lambda: now[0])
    bar = window.space_weather
    for _ in range(2):
        bar.button.click()
        wait_for(bar.button.isEnabled)
    assert "no internet" in bar.advice.text() and "last ones" in bar.advice.text()
    assert "Solar flux 113" in bar.values.text() and "old" not in bar.values.text()
    now[0] += timedelta(hours=7)
    window._clock_moved()
    assert "(old)" in bar.values.text() and "2026-12-31 14:05" in bar.values.toolTip()


def test_an_old_blackout_does_not_look_current(open_window):
    now = [NOW]
    weather = replace(CALM, blackout=3, storm_expected=4)
    window = open_window(fetch_weather=lambda: weather, clock=lambda: now[0])
    bar = window.space_weather
    bar.button.click()
    wait_for(bar.button.isEnabled)
    assert "wide blackout" in bar.advice.text() and "severe" in bar.advice.text()
    now[0] += timedelta(hours=2)
    window._clock_moved()
    assert bar.advice.text() == "The blackout and storm levels are old. Get them again."


def test_no_scroll_bars_at_the_usual_size(window):
    set_path(window)
    wait_for(fresh(window))
    for _ in range(5):
        QApplication.processEvents()
    scroll = window.tabs.widget(0)
    sizes = f"{window.size()} on {window.screen().availableSize()}, {window.font().family()}"
    assert scroll.horizontalScrollBar().maximum() == 0, sizes
    if window.height() >= 780:  # a small screen gives less
        assert scroll.verticalScrollBar().maximum() == 0, sizes


def test_news_never_resizes_the_window(open_window):
    everything = replace(CALM, blackout=5, radiation=5, storm=4, storm_expected=5)
    window = open_window(fetch_weather=lambda: everything)
    set_path(window)
    wait_for(fresh(window))
    window.resize(window.minimumSizeHint())
    for _ in range(5):  # let wrapped lines settle first
        QApplication.processEvents()
    before, least = window.size(), window.minimumSizeHint().height()
    window.space_weather.button.click()
    wait_for(window.space_weather.button.isEnabled)
    for _ in range(5):
        QApplication.processEvents()
    assert window.size() == before
    assert window.minimumSizeHint().height() == least <= 600


def test_keep_updated_is_remembered_and_never_doubles(open_window):
    go, calls = threading.Event(), []

    def fetch():
        calls.append(1)
        go.wait(5)
        return CALM

    first = open_window(fetch_weather=fetch)
    first.space_weather.keep.setChecked(True)
    first.space_weather.refresh()  # the timer, while the first is still running
    wait_for(lambda: calls)
    first.close()  # must not wait for the internet
    assert calls == [1] and not first.space_weather._timer.isActive()
    go.set()
    second = open_window(fetch_weather=fetch)
    assert second.space_weather.keep.isChecked()
    wait_for(second.space_weather.button.isEnabled)
    assert len(calls) == 2


# Keeping


def test_inputs_come_back(open_window):
    first = open_window()
    set_path(first)
    first.inputs.transmit_antenna.set_antenna(Antenna(AntennaKind.YAGI, 18, 4, bearing=90.0))
    first.inputs.bands.setCurrentIndex(first.inputs.bands.findData(Frequencies.TYPED))
    first.inputs.typed_bands.setText("9.65 11.7")
    first.saved.save(Location(1, 2, "Zürich"))
    first.swl_button.click()
    first.ham_button.click()
    expected = first.inputs.request()
    first.close()
    second = open_window()
    assert second.inputs.request() == expected
    assert second.saved.own == [Location(1, 2, "Zürich")]
    second.swl_button.click()
    second.close()
    third = open_window()
    assert third.inputs.listener is Listener.SWL and third.swl_button.isChecked()


@pytest.mark.parametrize("content", ["", "{", "[1]", "null", "\x00\xff"])
def test_damaged_settings_are_set_aside(open_window, tmp_path, content):
    (tmp_path / "settings.json").write_text(content, encoding="latin-1")
    window = open_window()
    assert window.inputs.power.value() == 100
    assert (tmp_path / "settings.damaged").read_text(encoding="latin-1") == content


def test_settings_that_cannot_be_read_are_not_overwritten(open_window, tmp_path, monkeypatch):
    file = tmp_path / "settings.json"
    file.write_text('{"saved": []}')

    read_text = Path.read_text

    def locked(path, *args, **kwargs):
        if path == file:
            raise PermissionError("in use")
        return read_text(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr("pathlib.Path.read_text", locked)
        window = open_window()
    window._save()
    window.close()
    assert file.read_text() == '{"saved": []}'
    assert "could not be read" in window.statusBar().currentMessage()


def test_second_copy_is_noticed(app, tmp_path):
    first = _lock(tmp_path / "new")
    assert first is not None
    assert _lock(tmp_path / "new") is None
    first.unlock()
    assert _lock(tmp_path / "new") is not None


def test_wrong_values_in_settings_are_ignored_one_by_one(open_window, tmp_path):
    current = {
        "start": {"lat": 999, "lon": 0, "name": "x", "entry": "GRID"}, "end": 5, "power": "lots",
        "mode": "Morse", "transmit_antenna": {"kind": "LASER"}, "noise": 155, "ground": None,
        "receive_antenna": {"kind": "YAGI", "height_m": "tall"}, "reliability": 10**30,
    }  # fmt: skip
    content = {
        "inputs": {"current": current, "other": 3},
        "saved": [1, {"name": "x"}],
        "size": [1, "a"],
    }
    (tmp_path / "settings.json").write_text(json.dumps(content))
    window = open_window()
    assert (window.inputs.noise.value(), window.inputs.power.value()) == (155, 100)


# The chart


def test_the_chosen_button_stands_out(window):
    def drawn(metric):
        return window.metric_buttons[metric].grab().toImage().pixelColor(6, 6).name()

    window.metric_buttons[Metric.ANGLE].click()
    highlight = QApplication.palette().highlight().color().name()
    assert drawn(Metric.ANGLE) == highlight != drawn(Metric.SNR)


def test_best_band_agrees_with_the_colours_at_a_low_limit(window, engine):
    set_path(window)
    window.inputs.reliability.setValue(30)
    wait_for(fresh(window))
    result = window.chart.result
    weak = replace(CELL, reliability=0.35)
    for reliability, best in ((0.35, 0), (0.29, None)):
        cells = ((replace(weak, reliability=reliability),) * 9,) * 24
        assert replace(result, cells=cells).best_band(3) == best
    assert not window.legend[Usability.MARGINAL].isVisible()
    assert window.legend[Usability.UNLIKELY].text() == "Unlikely: under 30%"


def test_too_weak_to_print_is_shown_in_words(window):
    set_path(window)
    wait_for(fresh(window))
    nothing = float("-inf")
    cell = replace(CELL, snr=nothing, signal=nothing, field_strength=nothing, reliability=0.0)
    window.chart.result = replace(window.chart.result, cells=((cell,) * 9,) * 24)
    window.chart.select(1, 1)
    window.grab()
    assert window.values["Signal"].text() == "below -999 dBW"
    assert Metric.SNR.text(cell) == "–"


def test_chart_text_is_the_engine_value():
    cell = replace(CELL, snr=-12, reliability=0.07, signal=-131, angle=3.1)
    assert [metric.text(cell) for metric in Metric] == ["-12", "7", "-131", "3.1"]


def test_keyboard_and_mouse_select_the_same_cells(window):
    set_path(window)
    wait_for(fresh(window))
    chart = window.chart
    for hour, band in ((0, 0), (23, 8), (12, 4)):
        assert chart.cell_at(chart.cell_rect(hour, band).center()) == (hour, band)
    assert chart.cell_at(QPointF(3, 3)) is None
    chart.select(23, 8)
    for key in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_Up):
        QApplication.sendEvent(
            chart, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
        )
    assert chart.selection == (0, 7)
    assert "12 m (24.93 MHz) at 00 UTC: Good" == window.selection_title.text()


def test_selection_survives_fewer_bands(window):
    set_path(window)
    wait_for(fresh(window))
    window.chart.select(5, 8)
    window.inputs.bands.setCurrentIndex(window.inputs.bands.findData(Frequencies.TYPED))
    window.inputs.typed_bands.setText("14.1")
    wait_for(fresh(window))
    assert window.chart.selection == (5, 0)
    window.grab()


def test_legend_covers_each_level(window):
    set_path(window)
    wait_for(fresh(window))
    assert all(window.legend[level].text().startswith(level.value) for level in Usability)


# MUF now


def live_window(open_window, time=NOW, month=12, **options):
    options = {"fetch_weather": lambda: CALM, "fetch_map": lambda flux: make_map(time)} | options
    window = open_window(**options)
    window.inputs.month.setCurrentIndex(month - 1)
    set_path(window)
    wait_for(fresh(window))
    return window


def test_muf_now_appears_only_when_asked(open_window):
    window = live_window(open_window)
    assert window.muf_chart.live == [] and window.live.text() == ""
    window.space_weather.button.click()
    wait_for(lambda: window.muf_chart.live)
    assert window.live.text().startswith("MUF now")
    assert "(14:05 UTC)" in window.live.text()
    assert window._live_swatch.isVisibleTo(window)
    window.grab()


def test_muf_now_goes_with_the_path(open_window):
    window = live_window(open_window)
    window.space_weather.button.click()
    wait_for(lambda: window.muf_chart.live)
    before = window.muf_chart.live[-1].frequency
    window.inputs.end.set_location(parse_grid("IO92"), Entry.GRID)
    assert window.muf_chart.stale and not window.live.isEnabled()
    wait_for(fresh(window))
    assert window.muf_chart.live[-1].frequency < before / 2
    assert window.live.isEnabled()


def test_muf_now_vanishes_when_old_or_for_another_month(open_window):
    clock = [NOW]
    window = live_window(open_window, clock=lambda: clock[0])
    window.space_weather.button.click()
    wait_for(lambda: window.muf_chart.live)
    window.inputs.month.setCurrentIndex(5)
    wait_for(fresh(window))
    assert window.muf_chart.live == [] and window.live.text() == ""
    window.inputs.month.setCurrentIndex(11)
    wait_for(fresh(window))
    assert window.muf_chart.live
    clock[0] = NOW + timedelta(hours=3)
    window._clock_moved()
    assert window.muf_chart.live == [] and window.live.text() == ""


def test_muf_now_grows_into_a_line(open_window):
    times = [NOW - timedelta(minutes=30), NOW - timedelta(minutes=30), NOW]
    window = live_window(open_window, fetch_map=lambda flux: make_map(times.pop(0)))
    for left in (2, 1, 0):
        window.space_weather.button.click()
        wait_for(lambda left=left: len(times) == left and not window.space_weather._busy)
    assert len(window.muf_chart.live) == 2  # the same map twice is one point
    window.grab()


def test_a_missing_map_does_not_hide_the_weather(open_window):
    def fail(flux):
        raise ValueError("no maps today")

    window = live_window(open_window, fetch_map=fail)
    window.space_weather.button.click()
    wait_for(lambda: "no maps today" in window.space_weather.advice.text())
    assert "Solar flux 113" in window.space_weather.values.text()
    assert window.live.text() == ""


def test_few_measurements_are_mentioned(open_window):
    window = live_window(open_window, fetch_map=lambda flux: make_map(NOW, quality=0))
    window.space_weather.button.click()
    wait_for(lambda: "few measurements" in window.live.text())


def test_muf_now_never_changes_the_prediction(open_window, engine):
    window = live_window(open_window)
    wait_for(fresh(window))
    count, muf = len(engine.requests), window.chart.result.muf
    window.space_weather.button.click()
    wait_for(lambda: window.muf_chart.live)
    assert len(engine.requests) == count and window.chart.result.muf == muf


def live_points(window, *times):
    return [replace(window.muf_chart.live[-1], time=time) for time in times]


def test_live_values_stay_on_the_chart_and_can_be_hovered(open_window, monkeypatch):
    window = live_window(open_window)
    window.space_weather.button.click()
    wait_for(lambda: window.muf_chart.live)
    shown = []
    monkeypatch.setattr(
        "hfpredictor.ui.charts.QToolTip.showText", lambda where, text, widget: shown.append(text)
    )
    chart = window.muf_chart
    for hour, minute in ((14, 45), (14, 5), (23, 59), (0, 0)):
        chart.set_live(live_points(window, NOW.replace(hour=hour, minute=minute)))
        x = chart._x(_live_hour(chart.live[0]))
        assert x + 7 < chart.width()
        none, keys = Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
        point = QPointF(x, 20)
        chart.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, point, point, none, none, keys))
        assert f"{hour:02d}:{minute:02d}" in shown[-1]


def test_single_earlier_values_are_drawn(open_window):
    window = live_window(open_window)
    window.space_weather.button.click()
    wait_for(lambda: window.muf_chart.live)
    chart = window.muf_chart
    now = live_points(window, NOW)
    chart.set_live(now)
    alone = chart.grab().toImage()
    chart.set_live(live_points(window, NOW - timedelta(hours=4)) + now)
    assert chart.grab().toImage() != alone


def test_muf_now_is_not_shown_for_another_year(open_window):
    window = live_window(open_window)
    window.space_weather.button.click()
    wait_for(lambda: window.muf_chart.live)
    window.inputs.year.setValue(2030)
    wait_for(fresh(window))
    assert window.muf_chart.live == []


@pytest.mark.parametrize("away", [timedelta(hours=-3), timedelta(days=365)])
def test_a_map_with_a_wrong_date_is_explained_and_not_kept(open_window, away):
    times = [NOW + away, NOW]
    window = live_window(open_window, fetch_map=lambda flux: make_map(times.pop(0)))
    window.space_weather.button.click()
    wait_for(lambda: "newest map is from" in window.space_weather.advice.text())
    assert window.muf_chart.live == []
    window.space_weather.button.click()
    wait_for(lambda: window.muf_chart.live)
    assert "newest map" not in window.space_weather.advice.text()


def test_weather_does_not_wait_for_the_map(open_window):
    go = threading.Event()

    def slow(flux):
        go.wait(5)
        return make_map(NOW)

    window = live_window(open_window, fetch_map=slow)
    window.space_weather.button.click()
    wait_for(lambda: "Solar flux 113" in window.space_weather.values.text())
    assert not window.space_weather.button.isEnabled()
    go.set()
    wait_for(lambda: window.muf_chart.live and window.space_weather.button.isEnabled())


def test_the_map_does_not_need_the_weather(open_window):
    window = live_window(open_window, fetch_weather=no_internet)
    window.space_weather.button.click()
    wait_for(lambda: window.muf_chart.live)
    assert "no internet" in window.space_weather.advice.text()


def test_muf_now_does_not_widen_the_window(open_window):
    window = live_window(open_window, fetch_map=lambda flux: make_map(NOW, quality=0))
    before = window.tabs.minimumSizeHint().width()
    content = window.live.parentWidget()
    narrow = content.minimumSizeHint().width()
    window.space_weather.button.click()
    wait_for(lambda: window.live.text())
    QApplication.processEvents()
    assert content.minimumSizeHint().width() <= narrow + 90  # the swatch and one word
    assert window.tabs.minimumSizeHint().width() == before
