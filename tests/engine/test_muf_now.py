"""The MUF now must equal VOACAP's for the same ionosphere.

Otherwise a difference on the chart would be one of method, not of conditions.
The ionosphere is taken from VOACAP's own MUF for a very short and a 3000 km path.
"""

import statistics
from datetime import UTC, datetime

import pytest

from engine.test_engine import install, wine  # noqa: F401  (fixtures)
from hfpredictor.engine.circuit import predict_circuit
from hfpredictor.engine.runner import EngineRunner
from hfpredictor.model.circuit import HAM_BANDS, Antenna, AntennaKind, CircuitRequest
from hfpredictor.model.location import Location, distance_km
from hfpredictor.model.muf_now import (
    Layer,
    _along,
    _gyrofrequency,
    _HopModel,
    muf_now,
)

WHIP = Antenna(AntennaKind.VERTICAL)
LONDON = Location(51.5, 0)


@pytest.mark.parametrize(
    "end, long_path",
    [
        (Location(41.9, 12.5), False),
        (Location(41, -73), False),
        (Location(35.7, 139.8), False),
        (Location(35.7, 139.8), True),
    ],
    ids=["Rome", "New York", "Tokyo", "Tokyo, long path"],
)
def test_same_ionosphere_same_muf(install, tmp_path, end, long_path):  # noqa: F811
    runner = EngineRunner(install, tmp_path / "jobs")

    def voacap(start, end, long_path=False):
        return predict_circuit(
            runner,
            CircuitRequest(start, end, 12, 2026, 57, HAM_BANDS, WHIP, WHIP, 0.1, 24,
                           long_path=long_path),
        ).muf  # fmt: skip

    known = {}

    class Sky:
        solar_flux = 113

        def __init__(self, hour):
            self.time = datetime(2026, 12, 15, hour, tzinfo=UTC)

        def layer(self, place):
            key = (round(place.latitude, 1), round(place.longitude, 1))
            if key not in known:
                east = Location(0, (place.longitude + 270) % 360 - 180)
                known[key] = [
                    voacap(_along(place, east, km / 2, False), _along(place, east, -km / 2, False))
                    for km in (60, 3000)
                ]
            near, far = (muf[self.time.hour] for muf in known[key])
            return fit(self, place, near, far)

    ratios = [
        muf_now(Sky(hour), LONDON, end, long_path).frequency / muf
        for hour, muf in enumerate(voacap(LONDON, end, long_path))
    ]
    assert distance_km(LONDON, end) > 1000
    assert 0.9 < statistics.median(ratios) < 1.12
    assert statistics.mean(abs(ratio - 1) for ratio in ratios) < 0.13


def fit(sky, place, near, far):
    """The layer for which our formulas give VOACAP's two values."""

    class Fixed:
        time, solar_flux = sky.time, sky.solar_flux
        value = Layer(near - _gyrofrequency(place) / 2, 300, True)

        def layer(self, place):
            return self.value

    trial = Fixed()
    for _ in range(30):
        hop, now = _HopModel(trial, place, 3), trial.value
        height = (now.height_km + 176) * (hop.muf(3000) / far) ** 0.8 - 176
        trial.value = Layer(
            near - (hop.muf(60) - now.critical_frequency), min(max(height, 150), 700), True
        )
    return trial.value
