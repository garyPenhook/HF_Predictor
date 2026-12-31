"""World maps: input, reader, and agreement with the Circuit tab."""

from dataclasses import replace

import pytest

from engine.test_engine import install, wine  # noqa: F401  (fixtures)
from hfpredictor.engine.circuit import predict_circuit
from hfpredictor.engine.coverage import map_key, read_map, run_map
from hfpredictor.engine.deck import map_deck
from hfpredictor.engine.runner import EngineRunner
from hfpredictor.model.circuit import HAM_BANDS, Antenna, AntennaKind, CircuitRequest, Ground
from hfpredictor.model.coverage import Direction, MapRequest
from hfpredictor.model.location import Location

ME = Location(51.52, -0.13)
YAGI = Antenna(AntennaKind.YAGI)
REQUEST = MapRequest(
    direction=Direction.HEARD,
    station=ME,
    hour=9,
    band=HAM_BANDS[4],
    month=12,
    sunspots=57,
    transmit_antenna=replace(YAGI, bearing=32.0),
    receive_antenna=YAGI,
    power_kw=0.1,
    required_snr=24,
)


@pytest.fixture
def engine(install, tmp_path):  # noqa: F811
    return EngineRunner(install, tmp_path / "jobs")


@pytest.mark.parametrize("direction", Direction)
@pytest.mark.parametrize("long_path", [False, True], ids=["short", "long"])
def test_map_agrees_with_the_circuit_tab(engine, direction, long_path):
    """Yagis at both ends, so a wrong direction shows at once."""
    heard = direction is Direction.HEARD
    for place in (Location(36, 138), Location(-36, -60), Location(42, -72), Location(-6, 0)):
        circuit = CircuitRequest(
            transmitter=ME if heard else place,
            receiver=place if heard else ME,
            month=12,
            year=2026,
            sunspots=57,
            bands=HAM_BANDS,
            transmit_antenna=YAGI,
            receive_antenna=YAGI,
            power_kw=0.1,
            required_snr=24,
            long_path=long_path,
        )
        result = predict_circuit(engine, circuit)
        own = replace(YAGI, bearing=result.bearing if heard else result.return_bearing)
        request = replace(
            REQUEST,
            direction=direction,
            long_path=long_path,
            transmit_antenna=own if heard else YAGI,
            receive_antenna=YAGI if heard else own,
        )
        point = read_map(run_map(engine, request), request).nearest(place.latitude, place.longitude)
        cell = result.cells[9][4]
        assert point.snr == pytest.approx(cell.snr, abs=0.65)
        assert point.signal == pytest.approx(cell.signal, abs=0.65)
        assert point.reliability == pytest.approx(cell.reliability, abs=0.0151)
        assert point.muf == pytest.approx(result.muf[9], abs=0.11)


@pytest.mark.parametrize("kind", AntennaKind)
@pytest.mark.parametrize("direction", Direction)
def test_each_antenna_and_midnight(engine, kind, direction):
    antenna = Antenna(kind, gain_dbi=-12.5, bearing=200.0)
    request = replace(
        REQUEST, direction=direction, transmit_antenna=antenna, receive_antenna=antenna, hour=0
    )
    result = read_map(run_map(engine, request), request)
    assert len({point.snr for point in result.points}) > 100


def test_extreme_inputs_are_accepted(engine):
    request = replace(
        REQUEST, station=Location(-90, 180), power_kw=2000, sunspots=300, required_snr=-30,
        noise=200, minimum_angle=40, required_reliability=99, long_path=True,
    )  # fmt: skip
    assert read_map(run_map(engine, request), request)


def test_every_input_changes_the_key(tmp_path):
    class Engine:
        fingerprint = "one"

    changes = [
        {"direction": Direction.HEAR, "receive_antenna": REQUEST.transmit_antenna},
        {"station": Location(51.53, -0.13)},
        {"hour": 10},
        {"band": HAM_BANDS[3]},
        {"month": 11},
        {"sunspots": 58},
        {"transmit_antenna": replace(YAGI, bearing=33.0)},
        {"transmit_antenna": replace(YAGI, bearing=32.0, height_m=11)},
        {"receive_antenna": replace(YAGI, elements=4)},
        {"receive_antenna": Antenna(AntennaKind.FIXED, gain_dbi=1)},
        {"receive_antenna": Antenna(AntennaKind.FIXED, gain_dbi=2)},
        {"power_kw": 0.2},
        {"required_snr": 25},
        {"noise": 146},
        {"minimum_angle": 3.1},
        {"required_reliability": 91},
        {"long_path": True},
        {"ground": Ground.POOR},
    ]
    keys = {map_key(Engine, replace(REQUEST, **change)) for change in changes}
    keys.add(map_key(Engine, REQUEST))
    Engine.fingerprint = "two"
    keys.add(map_key(Engine, REQUEST))
    assert len(keys) == len(changes) + 2


def test_an_antenna_without_a_direction_is_refused():
    with pytest.raises(ValueError, match="direction"):
        replace(REQUEST, transmit_antenna=YAGI)
    # At the other stations it means "pointed at me".
    assert map_deck(replace(REQUEST, receive_antenna=YAGI))


def test_damaged_maps_are_refused(engine):
    text = run_map(engine, REQUEST)
    lines = text.splitlines(keepends=True)
    for damaged in (
        "",
        "".join(lines[:-1]),
        "".join(lines[:100] + lines[101:] + lines[100:101]),
        text.replace(" 09ut", " 10ut"),
        "".join([*lines[:50], lines[50].replace(lines[50][86:92], "******"), *lines[51:]]),
    ):
        with pytest.raises(ValueError):
            read_map(damaged, REQUEST)
