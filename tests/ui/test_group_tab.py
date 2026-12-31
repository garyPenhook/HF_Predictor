"""The group chart: many paths at one hour."""

import json
from datetime import timedelta

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from hfpredictor.engine.runner import EngineFailed
from hfpredictor.model.circuit import HAM_BANDS, Antenna, AntennaKind
from hfpredictor.model.location import parse_grid
from hfpredictor.ui.charts import Metric
from hfpredictor.ui.group_tab import MAX_PATHS
from hfpredictor.ui.inputs import Frequencies, Listener, request_from_state
from ui.test_window import (  # noqa: F401  (fixtures)
    LONDON,
    NOW,
    TOKYO,
    engine,
    fresh,
    open_window,
    set_path,
    wait_for,
)

SYDNEY = parse_grid("QF56od")


@pytest.fixture
def window(open_window):  # noqa: F811
    return show(open_window())


def show(window):
    window.group._pause.setInterval(1)
    set_path(window)
    window.tabs.setCurrentWidget(window.group)
    return window


def done(window):
    chart = window.group.chart
    return lambda: chart.rows and all(row.result or row.problem for row in chart.rows)


def add(window, end=TOKYO, power=100):
    window.inputs.power.setValue(power)
    window.inputs.end.set_location(end)
    window.group.add_path()
    wait_for(done(window))


def names(window):
    return [row.name for row in window.group.chart.rows]


def test_paths_keep_their_own_settings(window):
    add(window, TOKYO, 100)
    window.inputs.bands.setCurrentIndex(window.inputs.bands.findData(Frequencies.TYPED))
    window.inputs.typed_bands.setText("14.1, 9.65")
    window.inputs.transmit_antenna.set_antenna(Antenna(AntennaKind.YAGI, height_m=20))
    add(window, SYDNEY, 400)
    first, second = (row.result.request for row in window.group.chart.rows)
    assert (first.power_kw, second.power_kw) == (0.1, 0.4)
    assert first.bands == HAM_BANDS and len(second.bands) == 2
    assert second.transmit_antenna.kind is AntennaKind.YAGI
    assert names(window) == ["IO91wm → PM95vq", "IO91wm → QF56od"]
    frequencies = [band.frequency for band in window.group.chart.columns]
    assert frequencies == sorted(frequencies) and 9.65 in frequencies
    assert not window.group.chart.grab().isNull()


@pytest.mark.parametrize("listener", list(Listener))
def test_a_saved_path_asks_for_the_same_as_the_panel(window, listener):
    window.inputs.set_listener(listener)
    set_path(window)
    window.inputs.path.setCurrentIndex(1)
    window.inputs.ground.setCurrentIndex(1)
    window.inputs.noise.setValue(155)
    window.inputs.transmit_antenna.set_antenna(Antenna(AntennaKind.YAGI, bearing=45))
    state = json.loads(json.dumps(window.inputs.path_state()))
    wanted = window.inputs.request()
    assert request_from_state(state, *window.inputs.month_and_sunspots()) == wanted


def test_month_and_sunspots_are_shared(window, engine):  # noqa: F811
    add(window)
    window.inputs.month.setCurrentIndex(5)
    assert window.group.chart.rows[0].result is None  # never the old month's numbers
    wait_for(done(window))
    assert window.group.chart.rows[0].result.request.month == 6


def test_other_changes_on_the_left_do_not_recalculate(window, engine):  # noqa: F811
    add(window)
    wait_for(fresh(window))
    before = window.group._service.number
    window.inputs.power.setValue(5)
    assert window.group._service.number == before
    assert window.group.chart.rows[0].result.request.power_kw == 0.1


def test_nothing_is_calculated_while_hidden(window, engine):  # noqa: F811
    window.tabs.setCurrentIndex(0)
    wait_for(fresh(window))
    count = len(engine.requests)
    window.group.add_path()
    wait_for(lambda: True)
    assert len(engine.requests) == count and window.group.chart.rows[0].result is None
    window.tabs.setCurrentWidget(window.group)
    wait_for(done(window))


def test_at_most_eighteen(window):
    for _ in range(MAX_PATHS + 2):
        window.group.add_path()
    assert len(window.group.chart.rows) == MAX_PATHS
    assert not window.group.add_button.isEnabled()
    window.group.remove_path()
    assert window.group.add_button.isEnabled()


def test_it_follows_the_clock(open_window):  # noqa: F811
    clock = [NOW]
    window = show(open_window(clock=lambda: clock[0]))
    group = window.group
    assert group.hour == 14 and group.position.text() == "14 UTC, now"
    clock[0] = NOW + timedelta(hours=1)
    window._clock_moved()
    assert group.hour == 15 and group.ahead.value() == 0


def test_looking_ahead_keeps_the_hour_until_it_comes(open_window):  # noqa: F811
    clock = [NOW]
    window = show(open_window(clock=lambda: clock[0]))
    group = window.group
    group.ahead.setValue(12)
    assert group.chart.hour == 2 and "12 hours ahead" in group.position.text()
    clock[0] = NOW + timedelta(hours=11)
    window._clock_moved()
    assert group.position.text() == "02 UTC, 1 hour ahead"
    for hours, shown in ((12, "02 UTC, now"), (13, "03 UTC, now")):
        clock[0] = NOW + timedelta(hours=hours)
        window._clock_moved()
        assert group.position.text() == shown
    group.ahead.setValue(5)
    group.now_button.click()
    assert group.hour == 3


def test_the_computer_may_sleep_past_the_chosen_hour(open_window):  # noqa: F811
    clock = [NOW]
    window = show(open_window(clock=lambda: clock[0]))
    for hours in (4, 25, 26):
        clock[0] = NOW
        window.group._now = None
        window._clock_moved()
        window.group.ahead.setValue(2)
        clock[0] = NOW + timedelta(hours=hours)
        window._clock_moved()
        assert window.group.position.text() == f"{(14 + hours) % 24:02d} UTC, now"


def test_opening_a_path_keeps_the_sunspot_multiplier(window):
    window.inputs.set_listener(Listener.SWL)
    set_path(window)
    add(window)
    window.inputs.set_listener(Listener.HAM)
    window.inputs.scale.setCurrentText("None")
    if window.inputs.scale.currentText() != "None":
        window.inputs.scale.setCurrentIndex(window.inputs.scale.count() - 1)
    chosen = window.inputs.scale.currentText()
    wait_for(done(window))
    row, changes = window.group.chart.rows[0].result, []
    window.inputs.changed.connect(lambda: changes.append(1))
    window.group.open_path()
    assert window.inputs.scale.currentText() == chosen and len(changes) == 1
    assert window.inputs.request() == row.request


def test_a_new_path_scrolls_into_view(window):
    window.resize(900, 420)
    for _ in range(MAX_PATHS):
        window.group.add_path()
    bar = window.group._scroll.verticalScrollBar()
    wait_for(lambda: bar.maximum() > 0 and bar.value() >= bar.maximum() - 5)


def test_a_failed_path_does_not_stop_the_others(window, engine):  # noqa: F811
    add(window)
    engine.error = EngineFailed("it broke")
    add(window, SYDNEY)
    rows = window.group.chart.rows
    assert rows[0].result and "it broke" in rows[1].problem
    engine.error = None
    window.group.again.click()
    wait_for(lambda: window.group.chart.rows[1].result)
    assert not window.group.again.isVisible()


def test_open_in_the_circuit_tab(window):
    window.inputs.set_listener(Listener.SWL)
    set_path(window)
    add(window, power=5000)
    window.inputs.set_listener(Listener.HAM)
    window._show_listener()
    window.inputs.month.setCurrentIndex(3)
    event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    window.group.chart.keyPressEvent(event)
    assert window.tabs.currentIndex() == 0
    assert window.inputs.listener is Listener.SWL and window.swl_button.isChecked()
    assert window.inputs.power.value() == 5000 and window.inputs.month.currentIndex() == 3
    # Changing it there leaves the group's own path alone.
    window.inputs.power.setValue(1)
    assert window.group.group.paths[0].inputs["power"] == 5000


def test_move_replace_rename_remove(window, monkeypatch):
    add(window, TOKYO)
    add(window, SYDNEY)
    group = window.group
    group.move_path(-1)
    assert names(window) == ["IO91wm → QF56od", "IO91wm → PM95vq"] and group.chart.selection == 0
    group.move_path(-1)  # already first
    monkeypatch.setattr(group, "_ask_name", lambda title, name: "Home")
    group._rename_path()
    assert names(window)[0] == "Home"
    window.inputs.end.set_location(TOKYO)
    group.replace_path()
    assert names(window) == ["IO91wm → PM95vq"] * 2
    group.remove_path()
    group.remove_path()
    assert names(window) == [] and not group.path_button.isEnabled()
    assert not group.chart.grab().isNull()


def test_groups_are_kept(window, open_window, monkeypatch):  # noqa: F811
    add(window)
    group = window.group
    monkeypatch.setattr(group, "_ask_name", lambda title, name: "Contest")
    group._copy_group()
    group.remove_path()
    assert names(window) == [] and len(group.groups[0].paths) == 1  # a copy of its own
    group._new_group()
    assert len(group.groups) == 3
    group.group_box.setCurrentIndex(0)
    group.metric_buttons[Metric.RELIABILITY].click()
    window.close()
    again = show(open_window())
    assert [one.name for one in again.group.groups] == ["My group", "Contest", "Contest"]
    assert names(again) == ["IO91wm → PM95vq"]
    assert again.group.chart.shown is Metric.RELIABILITY


def test_deleting_a_group_asks_first(window, monkeypatch):
    group = window.group
    assert not group.delete_action.isEnabled()  # the last one stays
    monkeypatch.setattr(group, "_ask_name", lambda title, name: "Second")
    group._new_group()
    monkeypatch.setattr(group, "_confirm", lambda question: False)
    group._delete_group()
    assert len(group.groups) == 2
    monkeypatch.setattr(group, "_confirm", lambda question: True)
    group._delete_group()
    assert [one.name for one in group.groups] == ["My group"]


@pytest.mark.parametrize(
    "state", [None, 3, {}, {"groups": 1}, {"groups": [1, {"paths": 2}]}, {"metric": []}]
)
def test_damaged_groups(window, state):
    window.group.restore(state)
    assert window.group.groups


def test_a_damaged_path_is_shown_and_kept(window):
    good = window.inputs.path_state()
    bad = [good | {"power": "much"}, good | {"power": -1}, good | {"end": None}, {}]
    paths = [{"name": str(n), "inputs": inputs} for n, inputs in enumerate([*bad, good])]
    window.group.restore({"groups": [{"name": "G", "paths": paths}]})
    wait_for(done(window))
    rows = window.group.chart.rows
    assert all(row.problem for row in rows[:4]) and rows[4].result
    assert len(window.group.state()["groups"][0]["paths"]) == 5


def test_an_unusable_path_is_not_added(window):
    window.inputs.end.set_location(None)
    window.group.add_path()
    assert not window.group.group.paths and "needs a location" in window.group.status.text()


def test_hover_text(window):
    add(window)
    chart = window.group.chart
    text = chart.text_at(chart.cell_rect(0, 4).center())
    assert "20 m (14.1 MHz), 14 UTC: Good" in text and "100 dB" in text
