"""NOAA's map of the ionosphere: reading it, and the layer above any place."""

import json
from array import array
from datetime import UTC, datetime, timedelta

import pytest

from hfpredictor.data.glotec import (
    COLUMNS,
    LIST_URL,
    ROWS,
    IonosphereMap,
    fetch_ionosphere,
    read_ionosphere,
)
from hfpredictor.model.location import Location

TIME = datetime(2026, 12, 31, 21, 25, tzinfo=UTC)
# The end of NOAA's real list, cut in the middle of an entry
LIST = (
    b'time_tag": "2026-12-31T21:05:00Z"}, {"url": "/products/glotec/geojson_2d_urt/'
    b'glotec_icao_20261231T211500Z.geojson", "time_tag": "2026-12-31T21:15:00Z"}, {"url": '
    b'"/products/glotec/geojson_2d_urt/glotec_icao_20261231T212500Z.geojson", '
    b'"time_tag": "2026-12-31T21:25:00Z"}]'
)


def make_map(time=TIME, foF2=8.0, height=300.0, quality=5, flux=113.0):  # noqa: N803
    size = ROWS * COLUMNS
    density = (foF2 / 8.98e-6) ** 2
    return IonosphereMap(
        time,
        flux,
        array("d", [density]) * size,
        array("d", [height]) * size,
        array("d", [quality]) * size,
    )


def file(**changes):
    """In NOAA's layout. The density rises to the north, the height to the east."""
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-177.5 + 5 * x, -88.75 + 2.5 * y]},
            "properties": {
                "tec": 8.2,
                "anomaly": -0.2,
                "hmF2": 250.0 + x,
                "NmF2": 1e11 * (1 + y),
                "quality_flag": 5 if y > 30 else 0,
            },
        }
        for y in range(ROWS)
        for x in range(COLUMNS)
    ]
    return {
        "type": "FeatureCollection",
        "features": features,
        "time_tag": "2026-12-31T21:25:00Z",
    } | changes


def read(content):
    return read_ionosphere(json.dumps(content).encode(), 113)


def test_the_newest_map_is_fetched():
    asked = []

    def fetch(url, last_bytes=0):
        asked.append((url, last_bytes > 0))
        return LIST if url == LIST_URL else json.dumps(file()).encode()

    found = fetch_ionosphere(113, fetch)
    assert found.time == TIME
    assert asked[0] == (LIST_URL, True)
    assert asked[1][0].endswith("glotec_icao_20261231T212500Z.geojson")


def test_values_at_the_points_are_those_of_the_file():
    found = read(file())
    layer = found.layer(Location(-88.75 + 2.5 * 40, -177.5 + 5 * 10))
    assert layer.critical_frequency == pytest.approx(8.98e-6 * (41e11) ** 0.5)
    assert layer.height_km == pytest.approx(260)
    assert layer.measured
    assert not found.layer(Location(-60, 0)).measured


def test_values_between_points_and_across_the_date_line():
    found = read(file())
    assert found.layer(Location(1.25, -175)).height_km == pytest.approx(250.5)
    for longitude in (180, -180):
        assert found.layer(Location(1.25, longitude)).height_km == pytest.approx((250 + 321) / 2)


@pytest.mark.parametrize("latitude", [-90, 90])
def test_the_poles(latitude):
    assert read(file()).layer(Location(latitude, 180)).critical_frequency > 0


def test_old():
    assert not make_map().is_old(TIME + timedelta(hours=1.9))
    assert make_map().is_old(TIME + timedelta(hours=2.1))


def damage(point, **values):
    content = file()
    content["features"][point]["properties"].update(values)
    return content


@pytest.mark.parametrize(
    "content",
    [
        [],
        {},
        file(features=[]),
        file(features=file()["features"][:-500]),
        file(features=None),
        file(time_tag="soon"),
        file(time_tag=None),
        file(time_tag="2026-12-31T21:25:00"),
        damage(5, NmF2=None),
        damage(5, NmF2=0),
        damage(5, hmF2=float("nan")),
        damage(5, hmF2=-1),
        damage(5, quality_flag="x"),
    ],
)
def test_unusable_maps_are_refused(content):
    with pytest.raises(ValueError, match="NOAA's ionosphere map"):
        read(content)


@pytest.mark.parametrize(
    "content", [b"", b"[]", b"<html>", LIST.replace(b"/products", b"//evil.example")]
)
def test_an_unusable_list_is_refused(content):
    with pytest.raises(ValueError, match="list"):
        fetch_ionosphere(113, lambda url, last_bytes=0: content)


def test_a_few_gaps_are_filled_from_their_neighbours():
    """NOAA's map of 31 December 2026, 21:55, had two points of -999."""
    content = file()
    middle = 40 * COLUMNS + 10
    gaps = [middle, middle + 1, 0, COLUMNS - 1, *range(50 * COLUMNS, 50 * COLUMNS + 9)]
    for point in gaps:
        content["features"][point]["properties"].update(NmF2=-999.0, hmF2=-999.0)
    found, whole = read(content), read(file())
    for point in gaps[:2]:
        assert found.density[point] == pytest.approx(whole.density[point], rel=0.05)
        assert found.height[point] == pytest.approx(whole.height[point], abs=2)
    assert all(found.quality[point] == 0 for point in gaps)
    assert min(found.height) >= 250


def test_a_map_with_many_gaps_is_refused():
    content = file()
    for feature in content["features"][:500]:
        feature["properties"]["NmF2"] = -999.0
    with pytest.raises(ValueError, match="incomplete"):
        read(content)


@pytest.mark.parametrize(
    "content", [file(features=file()["features"][:-1]), damage(5, NmF2=float("nan"))]
)
def test_an_absent_point_is_a_gap_too(content):
    assert min(read(content).density) >= 1e11
