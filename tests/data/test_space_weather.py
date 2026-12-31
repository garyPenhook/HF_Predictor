import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from hfpredictor.data.space_weather import (
    BULLETIN_URL,
    SpaceWeather,
    fetch_space_weather,
    read_space_weather,
)

# Real files from 31 December 2026
FOLDER = Path(__file__).with_name("noaa")
BULLETIN = (FOLDER / "wwv.txt").read_bytes()
SCALES = (FOLDER / "noaa-scales.json").read_bytes()
ISSUED = datetime(2026, 12, 31, 21, 5, tzinfo=UTC)
LEVELS = datetime(2026, 12, 31, 21, 13, tzinfo=UTC)


def test_reads_real_files():
    weather = fetch_space_weather(lambda url: BULLETIN if url == BULLETIN_URL else SCALES)
    assert weather == SpaceWeather(ISSUED, LEVELS, 113, 19, 3.0, 0, 0, 0, storm_expected=1)
    assert weather.warnings() == []


def test_old_after_two_missed_bulletins():
    weather = read_space_weather(BULLETIN, SCALES)
    assert not weather.is_old(ISSUED + timedelta(hours=5))
    assert not weather.levels_are_old(LEVELS + timedelta(minutes=50))
    assert weather.levels_are_old(LEVELS + timedelta(minutes=70))
    assert weather.is_old(ISSUED + timedelta(hours=7))


def test_forecast_says_what_it_does_to_hf():
    weather = SpaceWeather(ISSUED, LEVELS, 100, 5, 1, 0, 0, 0, storm_expected=5)
    assert "HF may be impossible" in weather.forecast()
    assert SpaceWeather(ISSUED, LEVELS, 100, 5, 1, 0, 0, 2, storm_expected=2).forecast() == ""


@pytest.mark.parametrize("level", range(1, 6))
def test_every_level_has_an_explanation(level):
    weather = SpaceWeather(ISSUED, LEVELS, 100, 5, 1, level, level, level, 0)
    assert len(weather.warnings()) == 3
    assert all(not warning.endswith(": .") for warning in weather.warnings())


@pytest.mark.parametrize(
    "bulletin, scales",
    [
        (b"", SCALES),
        (b"<html>", SCALES),
        (BULLETIN.replace(b"Solar flux 113", b"Solar flux n/a"), SCALES),
        (BULLETIN.replace(b"was 3.00", b"was 30.0"), SCALES),
        (BULLETIN.replace(b"2026 Dec", b"2026 Xyz"), SCALES),
        (BULLETIN, b""),
        (BULLETIN, b"[]"),
        (BULLETIN, SCALES.replace(b"21:13:00", b"soon")),
        (BULLETIN, json.dumps({"0": {"R": {"Scale": None}}}).encode()),
        (BULLETIN, SCALES.replace(b'"G": {"Scale": "0"', b'"G": {"Scale": "9"')),
    ],
)
def test_unexpected_content_is_refused(bulletin, scales):
    with pytest.raises(ValueError):
        read_space_weather(bulletin, scales)
