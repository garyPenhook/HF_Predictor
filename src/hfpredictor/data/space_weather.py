"""Today's space weather from NOAA. It never changes a prediction."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from hfpredictor.data.download import download

BULLETIN_URL = "https://services.swpc.noaa.gov/text/wwv.txt"
SCALES_URL = "https://services.swpc.noaa.gov/products/noaa-scales.json"
# NOAA issues the bulletin every three hours.
OLD_AFTER = timedelta(hours=6)
# The levels are renewed all the time, and a blackout may last only minutes.
LEVELS_OLD_AFTER = timedelta(hours=1)

WORDS = ("none", "minor", "moderate", "strong", "severe", "extreme")
# What NOAA says each level does to HF:
# https://www.spaceweather.gov/noaa-scales-explanation
_BLACKOUT = (
    "",
    "weak or slightly degraded signals on the sunlit side of the Earth, with some lost contacts",
    "limited blackout on the sunlit side of the Earth, for tens of minutes",
    "wide blackout on the sunlit side of the Earth, for about an hour",
    "blackout on most of the sunlit side of the Earth, for one to two hours",
    "complete blackout on the whole sunlit side of the Earth, for hours",
)
_STORM = (
    "",
    "NOAA lists no effect on HF at this level",
    "signals can fade at higher latitudes",
    "signals may come and go",
    "signals come and go",
    "HF may be impossible in many areas for one to two days",
)
_RADIATION = (
    "",
    "minor effects on paths through the polar regions",
    "small effects on paths through the polar regions",
    "degraded paths through the polar regions",
    "blackout likely on paths through the polar regions",
    "complete blackout possible on paths through the polar regions",
)


@dataclass(frozen=True)
class SpaceWeather:
    issued: datetime  # flux, A and K
    levels_time: datetime  # blackout, radiation and storm
    solar_flux: int
    a_index: int
    k_index: float
    blackout: int  # NOAA scales, 0 to 5
    radiation: int
    storm: int
    storm_expected: int  # the highest forecast for today and tomorrow

    def is_old(self, now: datetime) -> bool:
        return now - self.issued > OLD_AFTER

    def levels_are_old(self, now: datetime) -> bool:
        return now - self.levels_time > LEVELS_OLD_AFTER

    def forecast(self) -> str:
        """A storm stronger than the present one, or nothing."""
        level = self.storm_expected
        if level <= self.storm:
            return ""
        return f"Expected today or tomorrow: {WORDS[level]} geomagnetic storm: {_STORM[level]}."

    def warnings(self) -> list[str]:
        """What is happening now, and what NOAA says it does to HF."""
        found = []
        for level, name, effects in (
            (self.blackout, "radio blackout", _BLACKOUT),
            (self.storm, "geomagnetic storm", _STORM),
            (self.radiation, "solar radiation storm", _RADIATION),
        ):
            if level:
                found.append(f"{WORDS[level].capitalize()} {name}: {effects[level]}.")
        return found


def fetch_space_weather(fetch: Callable[[str], bytes] = download) -> SpaceWeather:
    """Raises OSError or ValueError."""
    return read_space_weather(fetch(BULLETIN_URL), fetch(SCALES_URL))


def read_space_weather(bulletin: bytes, scales: bytes) -> SpaceWeather:
    text = " ".join(bulletin.decode("ascii", "replace").split())

    def find(pattern: str, highest: float) -> str:
        match = re.search(pattern, text, re.IGNORECASE)
        if match is None or float(match[1]) > highest:
            raise ValueError("NOAA's bulletin has an unexpected layout")
        return match[1]

    issued = re.search(r":Issued: (\d{4} \w{3} \d{1,2} \d{4}) UTC", text)
    if issued is None:
        raise ValueError("NOAA's bulletin has no date")
    levels = json.loads(scales)
    return SpaceWeather(
        issued=_date(issued[1]),
        levels_time=_levels_time(levels),
        solar_flux=int(find(r"solar flux (\d+)", 1000)),
        a_index=int(find(r"A-index (?:of |was )?(\d+)", 400)),
        k_index=float(find(r"K-index at .{5,40}? was (\d+(?:\.\d+)?)", 9)),
        blackout=_level(levels, "0", "R"),
        radiation=_level(levels, "0", "S"),
        storm=_level(levels, "0", "G"),
        storm_expected=max(_level(levels, "1", "G"), _level(levels, "2", "G")),
    )


def _date(text: str) -> datetime:
    """Month names are read here because strptime follows the system language."""
    year, month, day, clock = text.split()
    months = ("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec").split()
    return datetime(
        int(year), months.index(month) + 1, int(day), int(clock[:2]), int(clock[2:]), tzinfo=UTC
    )


def _levels_time(levels: object) -> datetime:
    try:
        stamp = f"{levels['0']['DateStamp']}T{levels['0']['TimeStamp']}+00:00"
        return datetime.fromisoformat(stamp)
    except (KeyError, TypeError, ValueError):
        raise ValueError("NOAA's storm levels have no usable date") from None


def _level(levels: object, day: str, kind: str) -> int:
    try:
        level = int(levels[day][kind]["Scale"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("NOAA's storm levels have an unexpected layout") from None
    if not 0 <= level <= 5:
        raise ValueError("NOAA's storm levels are out of range")
    return level
