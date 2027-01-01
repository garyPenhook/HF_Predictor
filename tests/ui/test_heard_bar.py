"""Marks for signals really heard, on the Circuit chart."""

from datetime import timedelta

import pytest

from data.test_heard import PLACES, Network, no_network
from hfpredictor.data.heard import HeardStore
from hfpredictor.model.location import parse_grid
from ui.test_window import (  # noqa: F401  (fixtures)
    NOW,
    engine,
    fresh,
    open_window,
    set_path,
    wait_for,
)

HALIFAX, MUNICH = parse_grid("FN84"), parse_grid("JN58")


@pytest.fixture
def heard_window(open_window, tmp_path):  # noqa: F811
    def open_it(network=None, **options):
        store = HeardStore(tmp_path / "heard", PLACES, network or Network())
        window = open_window(heard=store, **options)
        window.inputs.month.setCurrentIndex(11)
        set_path(window, HALIFAX, MUNICH)
        wait_for(lambda: fresh(window)() and window.heard.button.isEnabled())
        return window

    return open_it


def get(window):
    window.heard.button.click()
    wait_for(window.heard.button.isEnabled)


def test_nothing_is_fetched_until_asked(heard_window):
    network = Network()
    window = heard_window(network)
    assert not network.asked and window.chart.heard is None
    get(window)
    assert window.chart.heard.counts == {(13, 4): 3}
    assert "12-28, 12-29, 12-30" in window.heard.text.text()
    window.chart.select(13, 4)
    assert "heard on 3 of 3 days" in window.selection_title.text()
    window.chart.select(12, 4)
    assert "heard" not in window.selection_title.text()


def test_marks_change_the_picture_only_where_heard(heard_window):
    window = heard_window()
    # The text below the chart grows a line with the reports, which would make the chart lower.
    window.chart.setFixedSize(window.chart.size())
    before = window.chart.grab().toImage()
    get(window)
    after = window.chart.grab().toImage()
    assert before != after
    window.chart.set_heard(None)
    assert window.chart.grab().toImage() == before


def test_marks_go_with_the_path(heard_window):
    window = heard_window()
    get(window)
    window.inputs.end.set_location(parse_grid("QF56"))
    wait_for(fresh(window))
    assert window.chart.heard.counts == {}
    assert "does not mean closed" in window.heard.text.text()
    window.inputs.end.set_location(parse_grid("FN42"))
    wait_for(fresh(window))
    assert window.chart.heard is None and "too near" in window.heard.text.text()


@pytest.mark.parametrize("swl", [False, True])
def test_a_path_without_receivers_is_explained(heard_window, swl):
    window = heard_window()
    get(window)
    if swl:  # there the ends have other titles
        window.swl_button.click()
        window.inputs.bands.setCurrentIndex(0)
    window.inputs.start.set_location(MUNICH)
    window.inputs.end.set_location(parse_grid("QF56"))
    wait_for(fresh(window))
    text = window.heard.text.text()
    place = window.heading.text().split(" → ")[1]
    assert f"no receiver near {place}, the nearest is 16," in text
    assert "miles) away in JN58" in text and "does not mean closed" in text
    window.inputs.start.set_location(parse_grid("PM95"))
    wait_for(fresh(window))
    assert "no receiver near either end" in window.heard.text.text()


def test_not_for_another_month_or_the_long_path(heard_window):
    window = heard_window()
    get(window)
    window.inputs.month.setCurrentIndex(5)
    wait_for(fresh(window))
    assert window.chart.heard is None and "this month" in window.heard.text.text()
    window.inputs.month.setCurrentIndex(11)
    window.inputs.path.setCurrentIndex(window.inputs.path.findData(True))
    wait_for(fresh(window))
    assert window.chart.heard is None and "long path" in window.heard.text.text()


def test_broadcast_bands_have_no_reports(heard_window):
    window = heard_window()
    get(window)
    window.inputs.bands.setCurrentIndex(1)
    wait_for(fresh(window))
    assert window.chart.heard is None and "amateur bands" in window.heard.text.text()


def test_kept_reports_return_without_the_network(heard_window):
    window = heard_window()
    get(window)
    window.close()
    again = heard_window(no_network)
    assert again.chart.heard.counts == {(13, 4): 3}


def test_old_reports_disappear(heard_window):
    clock = [NOW]
    window = heard_window(clock=lambda: clock[0])
    get(window)
    clock[0] = NOW + timedelta(days=9)
    window._clock_moved()
    assert window.chart.heard is None


def test_failure_is_explained_and_can_be_repeated(heard_window):
    window = heard_window(no_network)
    get(window)
    assert "no network" in window.heard.text.text()
    assert window.heard.button.isEnabled() and window.heard.button.text() == "Get heard reports"


def test_reports_never_change_the_prediction(heard_window, engine):  # noqa: F811
    window = heard_window()
    count = len(engine.requests)
    get(window)
    assert len(engine.requests) == count


def test_the_tab_still_fits(heard_window):
    window = heard_window()
    get(window)
    scroll = window.tabs.currentWidget()
    assert not scroll.verticalScrollBar().isVisible()
    assert not scroll.horizontalScrollBar().isVisible()
