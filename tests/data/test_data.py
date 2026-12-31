import json
from pathlib import Path

import pytest

from hfpredictor.data.places import Place, PlaceList, load_places
from hfpredictor.data.sunspots import SUPPLIED, load_sunspots, update_sunspots
from hfpredictor.model.location import Location

ENGINE_DATA = Path(__file__).resolve().parents[2] / "engine" / "data"


@pytest.fixture(scope="module")
def places():
    return PlaceList(load_places(ENGINE_DATA))


@pytest.mark.parametrize(
    "text, first",
    [
        ("JA", "JA Japan"),
        ("japan", "JA Japan"),
        ("K", "K United States"),
        ("vk", "VK Australia"),
        ("South Korea", "HL South Korea"),
        ("eswatini", "3DA Eswatini"),
        ("kosovo", "Z6 Kosovo"),
        ("DL", "DL Germany"),
        ("HB", "HB Switzerland"),
        ("peru", "OA Peru"),
        ("armenia", "EK Armenia"),
        ("Malmo", "Malmö"),
        ("göteborg", "Gothenburg (Göteborg)"),
        ("Horby", "Hörby"),
        ("Hradec Kralove", "Hradec Králové-Stezery"),
        ("belgr", "Belgrade (Beograd)"),
    ],
)
def test_search_puts_the_obvious_place_first(places, text, first):
    assert places.search(text)[0].name == first


def test_search_finds_broadcast_sites_and_cities(places):
    assert any("broadcast site" in p.detail for p in places.search("Meyerton"))
    assert places.search("meyerton")[0].location.latitude == pytest.approx(-26.583, abs=0.01)
    labels = [p.label for p in places.search("aberdeen")]
    assert len(labels) >= 2 and len(set(labels)) == len(labels)


def test_exact_needs_one_answer(places):
    assert places.exact("ja japan").name == "JA Japan"
    assert places.exact("Aberdeen") is None  # several countries
    assert places.exact("jap") is None
    assert places.exact("") is None


@pytest.mark.parametrize("name", ["Rome", "Peru", "Armenia", "Syracuse", "DL", "BY"])
def test_a_name_with_several_meanings_is_never_chosen_silently(places, name):
    assert places.exact(name) is None


def test_no_place_has_broken_letters(places):
    assert not [p.label for p in places.places if any("\u2500" <= c <= "\u25ff" for c in p.label)]


def test_a_nameless_place_does_not_break_the_search():
    odd = Place("\u00b4", "", Location(1, 2))
    assert PlaceList([odd]).search("ger") == []


def test_search_ignores_nonsense(places):
    assert places.search("zzzzqq") == []
    assert places.search("   ") == []


def test_supplied_numbers_cover_the_coming_years(tmp_path):
    table = load_sunspots(tmp_path / "none.json")
    assert table.number(2026, 12) == json.loads(SUPPLIED.read_text())["values"]["2026-12"]
    assert table.number(2030, 12) is not None
    assert table.number(2050, 1) is None


def feed(values):
    return lambda: json.dumps([{"time-tag": k, "predicted_ssn": v} for k, v in values.items()]).encode()


GOOD = {f"2027-{month:02d}": 50.0 + month for month in range(1, 13)}


def test_update_is_saved_and_used(tmp_path):
    file = tmp_path / "new" / "sunspots.json"
    assert update_sunspots(file, feed(GOOD)).number(2027, 3) == 53
    assert load_sunspots(file).number(2027, 3) == 53
    assert [p.name for p in file.parent.iterdir()] == ["sunspots.json"]


@pytest.mark.parametrize(
    "content",
    [b"", b"<html>", b"{}", b"[]", b"[1,2]", feed(GOOD | {"2027-01": 9999})(),
     feed(GOOD | {"2027-01": None})(), feed(GOOD | {"2027-13": 5})(), feed(GOOD | {"2027-01": float("nan")})()],
)
def test_bad_update_keeps_the_old_file(tmp_path, content):
    file = tmp_path / "sunspots.json"
    update_sunspots(file, feed(GOOD))
    before = file.read_bytes()
    with pytest.raises(ValueError):
        update_sunspots(file, lambda: content)
    assert file.read_bytes() == before


@pytest.mark.parametrize("content", ["", "{", "[]", '{"values": 3}', '{"source":1,"retrieved":2,"values":{}}'])
def test_damaged_saved_file_falls_back(tmp_path, content):
    file = tmp_path / "sunspots.json"
    file.write_text(content)
    assert load_sunspots(file) == load_sunspots(tmp_path / "none.json")
