"""Input cards and output reader."""

import sys
import threading
import time
from dataclasses import replace

import pytest

from engine.test_runner import FAKE, accept
from engine.test_engine import REFERENCE, install, wine  # noqa: F401  (fixtures)
from hfpredictor.engine.circuit import predict_circuit, read_circuit
from hfpredictor.engine.deck import antenna_files, circuit_deck
from hfpredictor.engine.runner import (
    EngineCancelled,
    EngineInstall,
    EngineJob,
    EngineRunner,
    RunKind,
)
from hfpredictor.model.circuit import (
    HAM_BANDS,
    Antenna,
    AntennaKind,
    Band,
    CircuitRequest,
    Ground,
    Usability,
)
from hfpredictor.model.location import Location

DIPOLE = Antenna(AntennaKind.DIPOLE)
REQUEST = CircuitRequest(
    transmitter=Location(51.52, -0.13),
    receiver=Location(-34.61, -58.37),
    month=12,
    year=2026,
    sunspots=52.7,
    bands=HAM_BANDS,
    transmit_antenna=DIPOLE,
    receive_antenna=DIPOLE,
    power_kw=0.1,
    required_snr=24,
)


def card(deck, name):
    (line,) = [line for line in deck.splitlines() if line.startswith(name)]
    return line


def test_cards_match_the_engine_columns():
    deck = circuit_deck(REQUEST, (225.1, 35.0))
    assert card(deck, "CIRCUIT") == "CIRCUIT   51.52N     0.13W    34.61S    58.37W  S     0"
    assert card(deck, "MONTH") == "MONTH      202612.00"
    assert card(deck, "SUNSPOT") == "SUNSPOT    52.7"
    assert card(deck, "SYSTEM") == "SYSTEM       1. 145. 3.00  90. 24.0 3.00 0.10"
    assert card(deck, "FREQ").startswith("FREQUENCY $ 3.600 5.360 7.10010.120")
    assert card(deck, "ANTENNA       1") == (
        "ANTENNA       1    1    2   30     0.000[./tx.voa             ]225.1    0.1000"
    )


def test_long_path_sets_both_the_letter_and_the_number():
    deck = circuit_deck(replace(REQUEST, long_path=True), (0, 0))
    assert card(deck, "CIRCUIT").endswith("W  L     1")


@pytest.mark.parametrize(
    "change",
    [
        {"required_snr": -30, "power_kw": 2000, "sunspots": 300, "minimum_angle": 40},
        {"required_snr": 99, "power_kw": 0.0001, "sunspots": 0, "noise": 200},
        {"transmitter": Location(-89.999, -179.999), "receiver": Location(0.001, 179.999)},
        {"transmit_antenna": Antenna(AntennaKind.FIXED, gain_dbi=-30, bearing=359.99)},
    ],
)
def test_extreme_values_keep_the_columns(change):
    normal = circuit_deck(REQUEST, (0, 0)).splitlines()
    extreme = circuit_deck(replace(REQUEST, **change), (359.96, 0)).splitlines()
    assert [len(line) for line in extreme] == [len(line) for line in normal]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"receiver": Location(51.52, -0.13)}, "same place"),
        ({"power_kw": 0}, "Power"),
        ({"sunspots": float("nan")}, "Sunspot"),
        ({"bands": ()}, "number of frequencies"),
        ({"bands": (Band("160 m", 1.85),)}, "Frequency"),
        ({"bands": HAM_BANDS + HAM_BANDS}, "number of frequencies"),
    ],
)
def test_impossible_requests_are_refused(change, message):
    with pytest.raises(ValueError, match=message):
        replace(REQUEST, **change)


def test_method_follows_the_distance():
    near = replace(REQUEST, receiver=Location(40, 0))
    assert (near.method, replace(near, long_path=True).method, REQUEST.method) == (20, 30, 30)


def test_supplied_antennas_need_no_file():
    request = replace(REQUEST, receive_antenna=Antenna(AntennaKind.WHIP))
    assert list(antenna_files(request)) == ["tx.voa"]
    assert "[default/swwhip.voa   ]" in circuit_deck(request, (0, 0))


UPSTREAM = (REFERENCE / "upstream-circuit.out").read_text(encoding="ascii")
UPSTREAM_BANDS = tuple(
    Band(str(f), f) for f in (6.07, 7.20, 9.70, 11.85, 13.70, 15.35, 17.73, 21.65, 25.89)
)
UPSTREAM_REQUEST = replace(REQUEST, bands=UPSTREAM_BANDS)


def test_reads_upstream_output():
    result = read_circuit(UPSTREAM, UPSTREAM_REQUEST)
    assert (result.distance_km, result.bearing, result.return_bearing) == (2440.5, 57.41, 254.73)
    assert result.muf[1] == 16.2
    cell = result.cells[1][0]
    assert (cell.mode, cell.angle, cell.snr, cell.reliability) == ("1F2", 7.8, 106, 1.0)
    assert (cell.signal, cell.noise, cell.transmit_gain) == (-43, -149, 10)
    last = result.cells[1][8]
    assert (last.snr, last.reliability, last.field_strength) == (-3, 0.0, -58)


def test_hour_24_is_shown_as_00():
    lines = UPSTREAM.splitlines()
    (row,) = [line for line in lines if line.startswith("  24.0") or line.startswith(" 24.0")]
    assert read_circuit(UPSTREAM, UPSTREAM_REQUEST).muf[0] == float(row[6:11])


@pytest.mark.parametrize(
    "damage",
    [
        lambda text: text[: len(text) // 2],
        lambda text: "",
        lambda text: text.replace("-  SNR", "-  XXX", 1),
        lambda text: text.replace("AZIMUTHS", "        "),
        lambda text: text.replace("  113  106", "*****  106", 1).replace("  106  109", "*****  109", 1),
        lambda text: text.replace("  2.0 15", "  1.0 15", 1),
    ],
)
def test_damaged_output_is_refused(damage):
    damaged = damage(UPSTREAM)
    assert damaged != UPSTREAM
    with pytest.raises((ValueError, KeyError)):
        read_circuit(damaged, UPSTREAM_REQUEST)


def test_wrong_frequencies_are_refused():
    with pytest.raises(ValueError, match="expected"):
        read_circuit(UPSTREAM, replace(UPSTREAM_REQUEST, bands=HAM_BANDS))


def test_usability_rule():
    cell = read_circuit(UPSTREAM, UPSTREAM_REQUEST).cells[1][0]
    levels = [replace(cell, reliability=r).usability(90) for r in (0.9, 0.89, 0.5, 0.49)]
    good, marginal, unlikely = Usability
    assert levels == [good, marginal, marginal, unlikely]


# With the real engines


@pytest.fixture
def engine(install, tmp_path):  # noqa: F811
    return EngineRunner(install, tmp_path / "jobs")


@pytest.mark.parametrize("kind", AntennaKind)
def test_each_antenna_runs(engine, kind):
    antenna = Antenna(kind, height_m=15, gain_dbi=6)
    result = predict_circuit(
        engine, replace(REQUEST, transmit_antenna=antenna, receive_antenna=antenna)
    )
    if kind is AntennaKind.FIXED:
        assert {c.transmit_gain for h in result.cells for c in h} == {6.0}
        assert {c.receive_gain for h in result.cells for c in h} == {6.0}


def test_directions_and_ground_reach_the_engine(engine):
    ahead = predict_circuit(engine, REQUEST)
    # Turned 90 degrees from the engine's own bearing, a dipole is far weaker.
    side = Antenna(AntennaKind.DIPOLE, bearing=(ahead.bearing + 90) % 360)
    turned = predict_circuit(engine, replace(REQUEST, transmit_antenna=side))
    assert turned.cells[0][4].transmit_gain < ahead.cells[0][4].transmit_gain - 10
    assert turned.cells[0][4].receive_gain == ahead.cells[0][4].receive_gain
    poor = predict_circuit(engine, replace(REQUEST, ground=Ground.POOR))
    assert poor.cells != ahead.cells


def test_a_signal_too_weak_to_print_does_not_spoil_the_rest(engine):
    request = replace(
        REQUEST,
        receiver=Location(40, 0),
        month=6,
        sunspots=150,
        bands=tuple(Band(str(f), f) for f in (2, 2.5, 3, 3.5)),
        minimum_angle=40,
        long_path=True,
    )
    result = predict_circuit(engine, request)
    weak = [c for hour in result.cells for c in hour if c.snr == float("-inf")]
    assert weak and all(c.usability(90) is Usability.UNLIKELY for c in weak)


def test_long_path_is_really_long(engine):
    short = predict_circuit(engine, REQUEST)
    long = predict_circuit(engine, replace(REQUEST, long_path=True))
    assert short.distance_km + long.distance_km == pytest.approx(40030, abs=30)
    assert long.bearing == pytest.approx((short.bearing + 180) % 360, abs=0.1)


@pytest.mark.parametrize(
    "one, two",
    [
        ((90, 0), (-90, 0)),
        ((10, 179.9), (-10, -179.9)),
        ((40, -75), (-40, 105)),
        ((51, 0), (51.05, 0)),
        ((0, 0), (0, -1)),
    ],
    ids=["poles", "date line", "opposite sides", "near", "equator"],
)
def test_awkward_paths(engine, one, two):
    for long_path in (False, True):
        predict_circuit(
            engine,
            replace(
                REQUEST, transmitter=Location(*one), receiver=Location(*two), long_path=long_path
            ),
        )


def test_cancel_stops_a_run_quickly(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "engine-version.txt").write_text("1")
    runner = EngineRunner(EngineInstall(FAKE, data, (sys.executable,)), tmp_path / "jobs")
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    start = time.monotonic()
    with pytest.raises(EngineCancelled):
        runner.run(EngineJob(RunKind.CIRCUIT, "sleep 30\n", accept), cancel)
    assert time.monotonic() - start < 5
    assert list((tmp_path / "jobs").iterdir()) == []
