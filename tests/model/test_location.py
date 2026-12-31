import pytest

from hfpredictor.model.location import (
    Location,
    distance_km,
    format_coordinates,
    format_grid,
    parse_coordinates,
    parse_grid,
)


@pytest.mark.parametrize(
    "text, latitude, longitude",
    [
        ("IO", 55, -10),
        ("IO91", 51.5, -1),
        ("io91WM", 51.5208, -0.125),
        (" FN31pr ", 41.7292, -72.7083),
        ("AA00aa", -89.9792, -179.9583),
        ("RR99xx", 89.9792, 179.9583),
    ],
)
def test_grid_gives_centre_of_square(text, latitude, longitude):
    found = parse_grid(text)
    assert found.latitude == pytest.approx(latitude, abs=1e-3)
    assert found.longitude == pytest.approx(longitude, abs=1e-3)


@pytest.mark.parametrize("text", ["", "I", "IO9", "IO91w", "SO91", "IO91YY", "IO91wm12", "91IO", "IO 91"])
def test_bad_grid(text):
    with pytest.raises(ValueError, match="2, 4 or 6"):
        parse_grid(text)


@pytest.mark.parametrize("text", ["IO91wm", "AA00aa", "RR99xx", "JJ00aa", "PM95vq", "GF15vc"])
def test_grid_round_trip(text):
    assert format_grid(parse_grid(text)) == text


@pytest.mark.parametrize(
    "latitude, longitude, grid",
    [(90, 180, "RR99xx"), (-90, -180, "AA00aa"), (0, 0, "JJ00aa"), (51.0, -0.1, "IO91wa")],
)
def test_grid_at_edges(latitude, longitude, grid):
    assert format_grid(Location(latitude, longitude)) == grid


@pytest.mark.parametrize(
    "text",
    [
        "51.5, -0.12",
        "51.5 -0.12",
        "51.5N 0.12W",
        "51.5 n, 0.12 w",
        "N51.5 W0.12",
        "0.12W 51.5N",
        "51 30 N 0 7 12 W",
        "51°30'N 0°7'12\"W",
        "51° 30′ N, 0° 7′ 12″ W",
        "51.5, \N{MINUS SIGN}0.12",
    ],
)
def test_coordinate_forms(text):
    found = parse_coordinates(text)
    assert (found.latitude, found.longitude) == pytest.approx((51.5, -0.12))


@pytest.mark.parametrize(
    "text",
    ["", "51.5", "51.5N", "91, 0", "0, 181", "51 30 0 7", "51N 30N", "51 61 N 0 0 E",
     "-51 N 0 W", "abc", "51.5N 0.12", "N E", "51..5 0", "5 6 7 8 N 1 E", "nan, 0", "1e9 0"],
)
def test_bad_coordinates(text):
    with pytest.raises(ValueError):
        parse_coordinates(text)


def test_formatting_can_be_read_back():
    place = Location(-34.61, -58.37)
    assert format_coordinates(place) == "34.61 S  58.37 W"
    assert parse_coordinates(format_coordinates(place)) == place


def test_distance():
    # The engine gives 2440.5 km for this path.
    tangier, belgrade = Location(35.8, -5.9), Location(44.9, 20.5)
    assert distance_km(tangier, belgrade) == pytest.approx(2440.5, rel=0.002)
    assert distance_km(tangier, tangier) == 0
    assert distance_km(Location(0, 0), Location(0, 180)) == pytest.approx(20015, abs=1)
    assert distance_km(Location(10, 179.9), Location(10, -179.9)) < 25
