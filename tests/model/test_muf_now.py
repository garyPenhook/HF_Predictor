"""The MUF of a path from a map of the ionosphere."""

import math
from datetime import UTC, datetime

import pytest

from hfpredictor.model.location import Location, distance_km
from hfpredictor.model.muf_now import Layer, _along, e_layer, muf_now

LONDON, TOKYO, NEW_YORK = Location(51.5, 0), Location(35.7, 139.8), Location(41, -73)


class Sky:
    solar_flux = 113

    def __init__(self, hour=0, month=12, where=lambda place: 8.0, measured=True):
        self.time = datetime(2026, month, 15, hour, tzinfo=UTC)
        self.where = where
        self.measured = measured

    def layer(self, place):
        return Layer(self.where(place), 300, self.measured)


def test_straight_up_is_the_critical_frequency():
    # Plus half the gyrofrequency, for the extraordinary wave
    result = muf_now(Sky(), LONDON, Location(51.5, 0.1), False)
    assert 8.3 < result.frequency < 8.9


def test_3000_km_is_the_known_factor():
    end = _along(LONDON, NEW_YORK, 3000, False)
    assert muf_now(Sky(), LONDON, end, False).frequency == pytest.approx(8 * 1490 / 476, rel=0.05)


def test_higher_with_distance_up_to_one_hop():
    values = [
        muf_now(Sky(), LONDON, _along(LONDON, NEW_YORK, km, False), False).frequency
        for km in range(100, 3300, 200)
    ]
    assert values == sorted(values)


def test_the_weaker_end_decides():
    west_is_weak = Sky(where=lambda place: 4.0 if place.longitude < -40 else 10.0)
    both = Sky(where=lambda place: 4.0)
    weak = muf_now(west_is_weak, LONDON, NEW_YORK, False).frequency
    assert weak == pytest.approx(muf_now(both, LONDON, NEW_YORK, False).frequency, rel=0.05)
    assert weak == pytest.approx(muf_now(west_is_weak, NEW_YORK, LONDON, False).frequency)


def test_long_path_leaves_the_other_way():
    asked = []

    def where(place):
        asked.append(place)
        return 8.0

    muf_now(Sky(where=where), LONDON, TOKYO, True)
    # The long way from London to Tokyo starts south west, over the Atlantic.
    first = min(asked[1:], key=lambda place: distance_km(place, LONDON))
    assert first.latitude < 45 and first.longitude < -5


def test_estimates_are_marked():
    assert muf_now(Sky(), LONDON, TOKYO, False).measured
    assert not muf_now(Sky(measured=False), LONDON, TOKYO, False).measured


@pytest.mark.parametrize("long_path", [False, True])
@pytest.mark.parametrize(
    "start, end",
    [
        (Location(90, 0), Location(-90, 0)),
        (Location(90, 0), LONDON),
        (Location(0, 0), Location(0, 180)),
        (Location(0, 0), Location(0, 0.001)),
        (LONDON, LONDON),
        (Location(-90, 180), Location(-89.9, 180)),
    ],
)
def test_awkward_paths(start, end, long_path):
    for hour in range(0, 24, 6):
        for angle in (0.1, 40):
            frequency = muf_now(Sky(hour), start, end, long_path, angle).frequency
            assert 2 < frequency < 60 and math.isfinite(frequency)


def test_points_along_a_path():
    distance = distance_km(LONDON, TOKYO)
    for part in (0, 0.3, 1):
        point = _along(LONDON, TOKYO, part * distance, False)
        assert distance_km(LONDON, point) == pytest.approx(part * distance, abs=30)
    back = _along(LONDON, TOKYO, 40030 - distance, True)
    assert distance_km(back, TOKYO) < 30


def test_e_layer_follows_the_sun():
    noon, night = e_layer(Sky(12, 6), LONDON), e_layer(Sky(0, 12), LONDON)
    assert 3.2 < noon < 3.9  # usual summer noon values in Britain
    assert 0.4 < night < 0.8
    assert noon > e_layer(Sky(17, 6), LONDON) > night
    # With a weak F2 layer the E layer carries paths of about 1500 km.
    weak = Sky(12, 6, where=lambda place: 3.0)
    assert muf_now(weak, LONDON, Location(41.9, 12.5), False).frequency > 4 * noon


def test_the_e_layer_respects_the_lowest_angle():
    sky = Sky(12, 6, where=lambda place: 3.0)
    rome = Location(41.9, 12.5)
    at_3, at_20 = (muf_now(sky, LONDON, rome, False, angle).frequency for angle in (3, 20))
    assert at_20 < 0.7 * at_3


def test_two_e_hops_use_their_real_length():
    sky = Sky(12, 6, where=lambda place: 3.0)
    one, two = (
        muf_now(sky, LONDON, _along(LONDON, Location(41.9, 12.5), km, False), False).frequency
        for km in (1700, 2100)
    )
    assert two < 0.85 * one
