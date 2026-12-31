"""The coverage map tab, with a stand-in for the engine whose timing is controlled."""

import json
import time
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPointF, QSize, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QToolTip

from hfpredictor.engine.runner import EngineCancelled, EngineFailed
from hfpredictor.model.circuit import AntennaKind
from hfpredictor.model.coverage import GRID, CoverageMap, Direction, MapPoint, sun_overhead
from hfpredictor.model.location import Location, distance_km
from hfpredictor.ui.coverage_tab import Steps
from hfpredictor.ui.theme import theme_for
from hfpredictor.ui.world_map import MapMetric, Projection, _Round, describe_stations, field_image
from ui.test_window import (  # noqa: F401  (fixtures)
    LONDON,
    NOW,
    TOKYO,
    Engine,
    engine,
    open_window,
    set_path,
    wait_for,
)


class MapEngine(Engine):
    def __call__(self, request, cancel):
        self.requests.append(request)
        self.running.set()
        while not self.go.wait(0.002):
            if cancel.is_set():
                self.stopped += 1
                raise EngineCancelled("cancelled")
        if self.error:
            raise self.error
        point = MapPoint(12.0, "F2F2", 8.0, -120, request.power_kw * 1000, 0.95)
        return CoverageMap(request, (point,) * GRID * GRID)


@pytest.fixture
def maps():
    maps = MapEngine()
    yield maps
    maps.go.set()


@pytest.fixture
def window(open_window, maps):  # noqa: F811
    window = open_window(map_work=maps)
    set_path(window)
    window.tabs.setCurrentWidget(window.coverage)
    return window


@pytest.fixture
def tab(window):
    return window.coverage


def wait(seconds):
    end = time.monotonic() + seconds
    wait_for(lambda: time.monotonic() > end)


def fresh(tab):
    return lambda: tab.map.result is not None and not tab.map.stale


def done(tab):
    return lambda: fresh(tab)() and tab.save_animation.isEnabled()


def test_the_present_hour_comes_first_and_the_rest_follow(tab, maps):
    wait_for(done(tab))
    assert tab.map.result.request.hour == NOW.hour
    assert maps.requests[0].hour == NOW.hour
    assert sorted(request.hour for request in maps.requests) == list(range(24))
    assert not tab.progress.isVisible()


def test_nothing_is_calculated_until_the_tab_is_opened(open_window, maps):  # noqa: F811
    window = open_window(map_work=maps)
    set_path(window)
    wait(0.4)
    assert not maps.requests


def test_a_change_during_a_run_never_shows_the_old_map(window, tab, maps):
    wait_for(done(tab))
    maps.go.clear()
    maps.running.clear()
    window.inputs.power.setValue(200)
    assert tab.map.stale
    assert not tab.save_picture.isEnabled()
    wait_for(maps.running.is_set)
    window.inputs.power.setValue(300)
    assert tab.map.stale
    maps.go.set()
    wait_for(fresh(tab))
    assert tab.map.result.request.power_kw == 0.3
    wait_for(done(tab))
    assert {found.request.power_kw for found in tab._maps.values()} == {0.3}


def test_a_map_already_on_its_way_is_dropped(window, tab, maps):
    wait_for(done(tab))
    old = tab.map.result
    maps.go.clear()
    window.inputs.power.setValue(200)
    wait_for(lambda: tab._frames)
    from hfpredictor.service.predictor import Answer

    late = replace(old, request=replace(old.request, power_kw=0.2, noise=150))
    tab._show_answer(Answer(tab._service.number - 1, result=late))
    assert tab.map.stale
    assert late.request not in tab._maps


def test_typing_is_not_calculated_at_every_key(window, tab, maps):
    wait_for(done(tab))
    maps.requests.clear()
    for power in range(200, 210):
        window.inputs.power.setValue(power)
        wait(0.005)
    wait_for(done(tab))
    assert {request.power_kw for request in maps.requests} == {0.209}


def test_cancel_and_continue(tab, maps):
    maps.go.clear()
    wait_for(maps.running.is_set)
    tab.stop.click()
    wait_for(lambda: maps.stopped)
    maps.go.set()
    assert tab.stop.text() == "Continue"
    assert not tab.progress.isVisible()
    tab.stop.click()
    wait_for(done(tab))
    assert not tab.stop.isVisible()


def test_failure_is_shown_and_can_be_tried_again(tab, maps):
    maps.error = EngineFailed("no space left\nmore")
    wait_for(lambda: "no space left" in tab.status.text())
    assert tab.stop.text() == "Try again"
    maps.error = None
    tab.stop.click()
    wait_for(done(tab))


def test_play_waits_for_the_first_missing_map(tab, maps):
    wait_for(done(tab))
    del tab._maps[tab._frames[16]]
    tab._player.setInterval(1)
    tab.play.click()
    wait_for(lambda: tab.slider.value() == 15)
    wait(0.03)
    assert tab.slider.value() == 15
    assert not tab.map.stale
    tab.play.click()


def test_play_goes_round(tab):
    wait_for(done(tab))
    tab.slider.setValue(23)
    tab._advance()
    assert tab.slider.value() == 0
    tab.back.click()
    assert tab.slider.value() == 23


def test_step_through_bands(tab):
    wait_for(done(tab))
    tab.steps.setCurrentIndex(tab.steps.findData(Steps.BANDS))
    wait_for(done(tab))
    assert tab.slider.maximum() == tab.band.count() - 1
    assert tab.map.result.request.band.name == "20 m"
    assert {request.hour for request in tab._frames} == {NOW.hour}
    tab.band.setCurrentIndex(0)
    assert tab.map.result.request.band.name == "80 m"
    assert not tab.map.stale
    tab.forward.click()
    assert tab.band.currentData().name == "60 m"
    assert tab.map.result.request.band.name == "60 m"


def test_the_clock_moves_the_map_unless_an_hour_was_chosen(tab):
    wait_for(done(tab))
    tab.set_now(15)
    assert tab.map.result.request.hour == 15
    tab.slider.setValue(3)
    tab.set_now(16)
    assert tab.map.result.request.hour == 3
    tab.slider.setValue(16)  # back at the present hour, so it follows again
    tab.set_now(17)
    assert tab.map.result.request.hour == 17


def test_a_click_sets_the_other_end(window, tab):
    wait_for(done(tab))
    beam = tab.map.result.request.transmit_antenna.bearing
    area = tab.map._map_rect(tab.map.size())
    point = tab.map._place(area, -33, 18)
    left = Qt.MouseButton.LeftButton
    kind, keys = QEvent.Type.MouseButtonPress, Qt.KeyboardModifier.NoModifier
    QApplication.sendEvent(tab.map, QMouseEvent(kind, point, point, left, left, keys))
    end = window.inputs.end.location()
    assert distance_km(end, Location(-33, 18)) < 150
    assert window.inputs.start.location() == LONDON
    assert tab.map.other_end == end
    wait_for(done(tab))
    assert tab.map.result.request.transmit_antenna.bearing != beam


def test_directions_for_hams_and_listeners(window, tab):
    assert tab.direction is Direction.HEARD
    window.swl_button.click()
    assert tab.direction is Direction.HEAR
    set_path(window)
    wait_for(done(tab))
    request = tab.map.result.request
    assert request.direction is Direction.HEAR
    assert request.station == Location(TOKYO.latitude, TOKYO.longitude)  # "You" is the far end
    window.inputs.set_other_end(tab.direction, Location(10, 20))
    assert window.inputs.start.location() == Location(10, 20)
    tab.direction_buttons[Direction.HEARD].click()
    window.ham_button.click()
    assert tab.direction is Direction.HEARD
    window.inputs.set_other_end(tab.direction, Location(10, 20))
    assert window.inputs.end.location() == Location(10, 20)


def test_own_antenna_needs_a_direction_only_if_it_has_one(window, tab, maps):
    wait_for(done(tab))
    window.inputs.end.set_location(None)
    wait_for(lambda: "Click the map" in tab.status.text())
    assert tab.map.stale
    window.inputs.transmit_antenna.kind.setCurrentIndex(
        window.inputs.transmit_antenna.kind.findData(AntennaKind.VERTICAL)
    )
    wait_for(done(tab))
    assert "Quarter-wave vertical" in describe_stations(tab.map.result.request)


def test_missing_station_is_explained(window, tab):
    wait_for(done(tab))
    window.inputs.start.set_location(None)
    wait_for(lambda: "needs a location" in tab.status.text())
    assert tab.map.stale


def test_every_control_during_a_run(window, tab, maps):
    maps.go.clear()
    wait_for(maps.running.is_set)
    for button in [*tab.metric_buttons.values(), *tab.direction_buttons.values()]:
        button.click()
    for box in (tab.band, tab.projection, tab.steps, tab.speed):
        for index in range(box.count()):
            box.setCurrentIndex(index)
    for button in (tab.play, tab.back, tab.forward, tab.play):
        button.click()
    tab.map._place(tab.map._map_rect(tab.map.size()), 1, 1)
    window.grab()
    assert not tab.save_picture.isEnabled()
    maps.go.set()
    wait_for(done(tab))
    assert tab.map.result.request == tab.current


def test_closing_during_a_run_stops_every_engine(window, tab, maps):
    maps.go.clear()
    wait_for(lambda: len(maps.requests) >= 1)
    window.close()
    assert maps.stopped == len(maps.requests)


def test_choices_come_back(open_window, maps, window, tab):  # noqa: F811
    tab.direction_buttons[Direction.HEAR].click()
    tab.metric_buttons[MapMetric.MUF].click()
    tab.projection.setCurrentIndex(1)
    tab.band.setCurrentIndex(2)
    window.close()
    again = open_window(map_work=maps).coverage
    assert again.direction is Direction.HEAR
    assert again.map.quantity is MapMetric.MUF
    assert again.metric_buttons[MapMetric.MUF].isChecked()
    assert again.map.projection is Projection.ROUND
    assert again.band.currentData().name == "40 m"


@pytest.mark.parametrize(
    "saved",
    [None, 3, [], {"directions": 4, "metric": [], "projection": {}, "frequency": "x"},
     {"directions": {"HAM": "UP", "SWL": []}, "metric": "x", "frequency": float("nan")}],
)  # fmt: skip
def test_damaged_choices_are_ignored(open_window, tmp_path, maps, saved):  # noqa: F811
    (tmp_path / "settings.json").write_text(json.dumps({"version": 1, "coverage": saved}))
    tab = open_window(map_work=maps).coverage
    assert tab.direction is Direction.HEARD
    assert tab.band.currentData().name == "20 m"


def test_picture_and_animation(tab, tmp_path, monkeypatch):
    wait_for(done(tab))
    monkeypatch.setattr(tab, "_ask_name", lambda ending, kinds: str(tmp_path / f"map.{ending}"))
    tab.save_picture.click()
    assert Image.open(tmp_path / "map.png").size == (1080, 604)
    tab.save_animation.click()
    assert not tab.save_animation.isEnabled()  # one at a time
    wait_for(lambda: tab.status.text().startswith("Saved"))
    assert Image.open(tmp_path / "map.gif").n_frames == 24
    assert tab.save_animation.isEnabled()


def test_animation_that_cannot_be_written(tab, tmp_path, monkeypatch):
    wait_for(done(tab))
    monkeypatch.setattr(tab, "_ask_name", lambda *_: str(tmp_path / "none" / "map.gif"))
    tab.save_animation.click()
    wait_for(lambda: "could not be saved" in tab.status.text())
    assert tab.save_animation.isEnabled()


@pytest.mark.parametrize("latitude", [-90, -30, 0, 51.5, 90])
def test_round_map_there_and_back(latitude):
    centre = Location(latitude, 170)
    projection = _Round(centre)
    for place in (Location(10, 20), Location(-60, -175), Location(80, 0), Location(51, 169)):
        x, y = projection.place(place.latitude, place.longitude)
        assert distance_km(Location(*projection.find(x, y)), place) < 1
        assert (x * x + y * y) ** 0.5 * 20015 == pytest.approx(distance_km(centre, place), abs=5)
    assert projection.find(0.8, 0.8) is None


def test_values_are_painted_where_they_belong(tab):
    wait_for(done(tab))
    request = tab.map.result.request
    weak, strong = MapPoint(1, "", 1, -200, -99, 0), MapPoint(1, "", 1, -50, 99, 1)
    # Strong at 30 N 60 E only: row 40 from the south, column 40 from the west.
    points = [weak] * GRID * GRID
    points[40 * GRID + 40] = strong
    result = CoverageMap(request, tuple(points))
    assert result.nearest(30, 60) is strong
    image = tab.map.picture(QSize(968, 562), theme_for(tab.palette()), result)
    area = tab.map._map_rect(QSize(968, 562))

    def colour(latitude, longitude):
        point = tab.map._place(area, latitude, longitude)
        return image.pixelColor(point.toPoint())

    assert colour(30, 60).lightness() < 100
    for place in ((36, 60), (24, 60), (30, 72), (24, 48), (-30, 60), (30, -60)):
        assert colour(*place).lightness() > 200, place
    assert len(field_image(result, MapMetric.SNR)) == 720 * 360


def test_hover_text(tab):
    wait_for(done(tab))
    text = tab.map.describe(Location(TOKYO.latitude, TOKYO.longitude))
    assert "9,561 km" in text
    assert "bearing 32°" in text
    assert "95% of days" in text


def test_positions_outside_the_map_do_nothing(tab):
    wait_for(done(tab))
    assert tab.map.location_at(QPointF(-5, -5)) is None
    tab.projection.setCurrentIndex(1)
    area = tab.map._map_rect(tab.map.size())
    assert tab.map.location_at(area.topLeft() + QPointF(3, 3)) is None


def test_the_sun():
    assert sun_overhead(6, 12) == pytest.approx((23.3, 0), abs=0.3)
    assert sun_overhead(12, 18) == pytest.approx((-23.3, -90), abs=0.3)
    assert sun_overhead(3, 0)[1] == -180


def test_whole_window_still_fits(window):
    window.resize(window.minimumSizeHint())
    assert window.width() <= 1280 and window.height() <= 760


def test_hover_text_follows_the_map(window, tab, maps, monkeypatch):
    shown = []
    monkeypatch.setattr(QToolTip, "showText", lambda where, text, widget: shown.append(text))
    wait_for(done(tab))
    first = tab.map.result
    changed = replace(first.points[0], snr=-77)
    tab._maps[tab._frames[3]] = CoverageMap(tab._frames[3], (changed,) * GRID * GRID)
    point = tab.map._place(tab.map._map_rect(tab.map.size()), 10, 20)
    none, keys = Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
    move = QMouseEvent(QEvent.Type.MouseMove, point, point, none, none, keys)
    QApplication.sendEvent(tab.map, move)
    assert "100 dB" in shown[-1]
    tab.slider.setValue(3)
    assert "-77 dB" in shown[-1]
    maps.go.clear()
    window.inputs.power.setValue(200)
    assert shown[-1].startswith("Out of date")
    QApplication.sendEvent(tab.map, QEvent(QEvent.Type.Leave))
    count = len(shown)
    maps.go.set()
    wait_for(done(tab))
    assert len(shown) == count


@pytest.mark.parametrize("ending", ["png", "gif"])
def test_the_save_dialog_knows_the_real_name(tab, tmp_path, monkeypatch, ending):
    """Otherwise it could replace a file without asking."""
    seen = []

    def choose(dialog):
        # The system's own dialog returns nothing unless it is really opened.
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
        dialog.selectFile(str(tmp_path / "map"))
        seen.append((dialog.defaultSuffix(), dialog.acceptMode()))
        seen.append(dialog.testOption(QFileDialog.Option.DontConfirmOverwrite))
        return 1

    monkeypatch.setattr(QFileDialog, "exec", choose)
    name = tab._ask_name(ending, f"Map (*.{ending})")
    assert Path(name) == tmp_path / f"map.{ending}"
    assert seen == [(ending, QFileDialog.AcceptMode.AcceptSave), False]
