"""Signals really heard lately, from the Reverse Beacon Network's daily files.

About 300 receivers report the call signs they decode, mostly in Morse. Only
counts by area, band and hour are kept; call signs are not.

"Not heard" says nothing: perhaps nobody was sending or listening.
"""

import contextlib
import csv
import gzip
import io
import json
import os
import re
import tempfile
import zipfile
import zlib
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from pathlib import Path
from urllib.parse import unquote

from hfpredictor.data.download import download
from hfpredictor.data.places import Place
from hfpredictor.model.circuit import Band
from hfpredictor.model.location import Location, distance_km, parse_grid

RECEIVERS_URL = "https://www.reversebeacon.net/cont_includes/status.php?t=skt"
DAY_URL = "https://data.reversebeacon.net/rbn_history/{:%Y%m%d}.zip"
DAYS = 3
KEEP_DAYS = 7
_MAX_ZIP = 40_000_000  # a contest weekend day is about 11 MB
_MAX_CSV = 400_000_000

# The name in the files, and the band's range in MHz.
_BANDS = {
    "80m": (3.5, 3.8),
    "60m": (5.25, 5.45),
    "40m": (7.0, 7.2),
    "30m": (10.1, 10.15),
    "20m": (14.0, 14.35),
    "17m": (18.068, 18.168),
    "15m": (21.0, 21.45),
    "12m": (24.89, 24.99),
    "10m": (28.0, 29.7),
}

# A country's middle is no use for a large one, so its call areas are used.
# (rough middle of each area)
_CALL_AREAS = {
    "K": {
        "1": (43, -72), "2": (42, -75), "3": (40.3, -77), "4": (34, -83), "5": (32.5, -95),
        "6": (36.5, -120), "7": (43, -114), "8": (41, -83), "9": (41.5, -88.5), "0": (42, -97),
    },
    "VE": {
        "1": (45.5, -64), "2": (46.5, -72.5), "3": (44.5, -79.5), "4": (50, -97),
        "5": (51.5, -106), "6": (52.5, -114), "7": (49.5, -122), "9": (46, -66.5),
        "VO1": (48, -54), "VO2": (53, -61), "VY1": (61, -135), "VY2": (46.3, -63),
    },
    "VK": {
        "1": (-35, 149), "2": (-33.5, 150), "3": (-37.3, 145), "4": (-25, 152),
        "5": (-34.5, 139), "6": (-32, 117), "7": (-42, 147), "8": (-15, 132),
    },
    "UA": {
        "1": (60, 31), "2": (55.5, 38), "3": (55.5, 38), "4": (54, 48), "5": (55.5, 38),
        "6": (45.5, 41), "7": (46.5, 41),
    },
    "UA9": {"8": (56, 65), "9": (56, 68)},
    "PY": {
        "1": (-22.5, -43), "2": (-23, -47), "3": (-29.5, -52), "4": (-19, -44),
        "5": (-26.5, -50), "6": (-12.5, -39), "7": (-7, -37), "8": (-4, -45),
    },
}  # fmt: skip
# Prefixes that the place list, from 2006, does not have, or has more than once.
_MORE = {
    "3D2": (-17.8, 178),
    "4U1V": (48.2, 16.3),
    "E5/S": (-21.2, -159.8),
    "FK": (-21.5, 165.5),
    "JD/O": (27.1, 142.2),
    "VP8": (-51.7, -59),
    "VP8/H": (-62, -58),
    "CM": (22, -80),
    "E7": (44, 18),
    "EU": (53.5, 28),
    "IT9": (37.5, 14),
    "TA1": (41.2, 28),
    "VR": (22.3, 114.2),
}
# Many Americans keep their call sign when they move, so one is not enough.
_SENDERS_NEEDED = {"K": 3}
_NAMED_GRID = re.compile(r"[?&]c=([A-Z0-9/%-]+)&(?:amp;)?t=de\b")
_GRID = re.compile(r"<td>\s*([A-R]{2}\d\d(?:[A-X]{2})?)\s*</td>", re.IGNORECASE)

SHORTEST_KM = 1500  # nearer, a call area is too rough a position
_AREA_KM = 1000

# (receiver's grid square, sender's area, band, hour)
Cell = tuple[str, str, str, int]


@dataclass(frozen=True)
class HeardDay:
    day: date
    senders: dict[Cell, int]  # how many different call signs

    @cached_property
    def by_area(self) -> dict[str, list[tuple[str, str, int, int]]]:
        """Grid square, band, hour and senders, by the senders' area."""
        found = defaultdict(list)
        for (grid, area, band, hour), senders in self.senders.items():
            found[area].append((grid, band, hour, senders))
        return dict(found)

    @cached_property
    def receivers(self) -> frozenset[str]:
        """The grid squares of the receivers that reported anything."""
        return frozenset(grid for grid, *_ in self.senders)


@dataclass(frozen=True)
class Heard:
    """For one path: on how many days each band and hour was heard."""

    days: tuple[date, ...]
    counts: dict[tuple[int, int], int]  # by hour and band number; never zero
    # If nothing was heard: each end (0 or 1) without a receiver near it, and how
    # many km away the nearest one is, and its grid square.
    remote: tuple[tuple[int, float, str], ...] = ()


def read_receivers(page: bytes) -> dict[str, str]:
    """Each receiver's grid square, by call sign."""
    found = {}
    for row in page.decode("utf-8", "replace").split("<tr")[1:]:
        name, grid = _NAMED_GRID.search(row), _GRID.search(row)
        if name and grid:
            found[unquote(name[1])] = grid[1][:4].upper()
    if len(found) < 20:
        raise ValueError("the list of receivers has an unexpected layout")
    return found


def read_day(day: date, content: bytes, receivers: dict[str, str]) -> HeardDay:
    """Count the senders in one daily file."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            (name,) = archive.infolist()
            if name.file_size > _MAX_CSV:
                raise ValueError
            with archive.open(name) as file:
                return _count(day, io.TextIOWrapper(file, "utf-8", "replace"), receivers)
    except (zipfile.BadZipFile, KeyError, TypeError, ValueError, EOFError, csv.Error, zlib.error):
        raise ValueError(f"the reports of {day} have an unexpected layout") from None


def _count(day: date, file: Iterable[str], receivers: dict[str, str]) -> HeardDay:
    reports: dict[tuple[str, str], int] = defaultdict(int)  # by call sign and band
    heard: dict[Cell, set[str]] = defaultdict(set)
    rows = csv.reader(file)
    columns = next(rows, [])
    receiver, country, band, sender, time, mode = (
        columns.index(name) for name in ("callsign", "dx_pfx", "band", "dx", "date", "tx_mode")
    )
    prefix = f"{day} "
    for row in rows:
        if len(row) != len(columns) or row[band] not in _BANDS:
            continue  # the last line is a count
        if not row[time].startswith(prefix):
            raise ValueError
        if row[mode] != "CW":
            continue
        call = row[sender]
        reports[call, row[band]] += 1
        grid = receivers.get(row[receiver]) or receivers.get(row[receiver].split("-")[0])
        area = _area(row[country], call)
        if grid and area:
            heard[grid, area, row[band], int(row[time][11:13])].add(call)
    senders = {}
    for cell, calls in heard.items():
        # A call sign reported once all day is often a misread one.
        count = sum(reports[call, cell[2]] > 1 for call in calls)
        if count:
            senders[cell] = count
    return HeardDay(day, senders)


def _area(country: str, call: str) -> str:
    """The country's prefix, with the number of the call area in a large country."""
    if country not in _CALL_AREAS:
        return country
    moved = re.search(r"/([A-Z]{0,2}\d)$", call)  # K1ABC/7 or VE2ABC/W7
    # Two digits together are a special call sign, which says nothing.
    found = re.match(r"([A-Z]{0,2})(\d)(?!\d)", moved[1] if moved else call)
    if found is None:
        return ""
    # In Canada these letters are provinces of their own.
    area = found[0] if country == "VE" and found[1] in ("VO", "VY") else found[2]
    return f"{country}/{area}" if area in _CALL_AREAS[country] else ""


def covers(bands: Iterable[Band]) -> bool:
    """Whether there can be reports for any of these bands."""
    return any(low <= band.frequency <= high for band in bands for low, high in _BANDS.values())


class HeardStore:
    """The counts of the last days, in the program's cache folder."""

    def __init__(
        self, folder: Path, places: Iterable[Place], fetch: Callable[..., bytes] = download
    ):
        self._folder = folder
        self._fetch = fetch
        self._areas = _areas(places)

    def load(self, today: date) -> list[HeardDay]:
        """What was fetched before and is still recent, oldest first."""
        days = []
        for path in sorted(self._folder.glob("*.json.gz")):
            try:
                found = _from_json(gzip.decompress(path.read_bytes()))
            except (OSError, EOFError, ValueError, KeyError, TypeError, zlib.error):
                continue  # damaged: it can be fetched again
            if timedelta(0) < today - found.day <= timedelta(days=KEEP_DAYS):
                days.append(found)
            elif found.day < today:
                with contextlib.suppress(OSError):  # in use: next time
                    path.unlink()
        return days[-DAYS:]

    def update(self, today: date) -> tuple[list[HeardDay], Exception | None]:
        """Fetch the days that are missing, and tell what went wrong with any.

        Raises OSError or ValueError if there is nothing at all.
        """
        known = {found.day: found for found in self.load(today)}
        receivers: dict[str, str] = {}
        problem: Exception | None = None
        for back in range(1, DAYS + 1):
            day = today - timedelta(days=back)
            if day in known:
                continue
            try:
                receivers = receivers or read_receivers(self._fetch(RECEIVERS_URL))
                content = self._fetch(DAY_URL.format(day), max_bytes=_MAX_ZIP)
                known[day] = read_day(day, content, receivers)
            except (OSError, ValueError) as error:
                problem = error  # yesterday's file may not be ready yet
                continue
            self._save(known[day])
        if not known:
            raise problem or ValueError("no reports")
        return [known[day] for day in sorted(known)][-DAYS:], problem

    def _save(self, found: HeardDay) -> None:
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            handle, name = tempfile.mkstemp(dir=self._folder, prefix="writing-")
            try:
                with open(handle, "wb") as file:
                    file.write(gzip.compress(_to_json(found)))
                os.replace(name, self._folder / f"{found.day}.json.gz")
            except OSError:
                Path(name).unlink(missing_ok=True)
        except OSError:
            pass  # it is fetched again next time

    def on_path(
        self, days: Iterable[HeardDay], one: Location, other: Location, bands: tuple[Band, ...]
    ) -> Heard | None:
        """Reports between the areas round both ends, whichever end was sending.

        None if the ends are too near each other for such rough positions.
        """
        distance = distance_km(one, other)
        if distance < SHORTEST_KM:
            return None
        reach = min(_AREA_KM, distance * 0.2)
        near = _Near(self._areas, reach)
        numbers: dict[str, list[int]] = defaultdict(list)
        for number, band in enumerate(bands):
            for name, (low, high) in _BANDS.items():
                if low <= band.frequency <= high:
                    numbers[name].append(number)
        counts: dict[tuple[int, int], int] = defaultdict(int)
        days = tuple(days)
        for day in days:
            # The same sender may be heard by many receivers, so take the best one.
            most: dict[tuple[str, str, int, bool], int] = defaultdict(int)
            for way, (start, end) in enumerate(((one, other), (other, one))):
                for area, reports in day.by_area.items():
                    if not near.area(area, start):
                        continue
                    for grid, band, hour, senders in reports:
                        if band in numbers and near.grid(grid, end):
                            key = (area, band, hour, bool(way))
                            most[key] = max(most[key], senders)
            heard = {
                (hour, number)
                for (area, band, hour, _), senders in most.items()
                if senders >= _SENDERS_NEEDED.get(area.split("/")[0], 1)
                for number in numbers[band]
            }
            for cell in heard:
                counts[cell] += 1
        remote = () if counts else tuple(_remote(days, (one, other), reach))
        return Heard(tuple(day.day for day in days), dict(counts), remote)


def _remote(
    days: Iterable[HeardDay], ends: Iterable[Location], reach: float
) -> Iterable[tuple[int, float, str]]:
    """The ends with no receiver within reach, and the nearest receiver to each."""
    grids = sorted(frozenset().union(*(day.receivers for day in days)))
    for number, end in enumerate(ends):
        away = ((distance_km(place, end), grid) for grid in grids if (place := parse_grid(grid)))
        nearest = min(away, default=None)
        if nearest is not None and nearest[0] > reach:
            yield number, *nearest


class _Near:
    """Remembers which squares and areas are near an end."""

    def __init__(self, areas: dict[str, Location], reach: float):
        self._areas = areas
        self._reach = reach
        self._known: dict[tuple[str, Location], bool] = {}

    def area(self, name: str, end: Location) -> bool:
        return self._check(name, end, lambda: self._areas.get(name))

    def grid(self, name: str, end: Location) -> bool:
        return self._check(name, end, lambda: parse_grid(name))

    def _check(self, name: str, end: Location, find: Callable[[], Location | None]) -> bool:
        key = (name, end)
        if key not in self._known:
            place = find()
            self._known[key] = place is not None and distance_km(place, end) <= self._reach
        return self._known[key]


def _areas(places: Iterable[Place]) -> dict[str, Location]:
    found: dict[str, Location | None] = {}
    for place in places:
        if place.detail == "country":
            prefix = place.name.split()[0]
            # Some prefixes stand for several islands far apart.
            found[prefix] = None if prefix in found else place.location
    found |= {prefix: Location(*position) for prefix, position in _MORE.items()}
    for country, areas in _CALL_AREAS.items():
        found |= {f"{country}/{digit}": Location(*where) for digit, where in areas.items()}
    return {prefix: location for prefix, location in found.items() if location is not None}


def _to_json(found: HeardDay) -> bytes:
    cells = [[*cell, senders] for cell, senders in found.senders.items()]
    return json.dumps({"day": str(found.day), "cells": cells}).encode("ascii")


def _from_json(content: bytes) -> HeardDay:
    found = json.loads(content)
    senders, grids = {}, set()
    for grid, area, band, hour, count in found["cells"]:
        if grid not in grids:
            grids.add(parse_grid(grid) and grid)
        if band not in _BANDS or hour not in range(24) or not isinstance(area, str):
            raise ValueError
        senders[grid, area, band, hour] = int(count)
    day = HeardDay(date.fromisoformat(found["day"]), senders)
    day.by_area  # noqa: B018  (made here, in the background)
    return day


def utc_day(now: datetime) -> date:
    return now.astimezone(UTC).date()
