"""Places on the Earth, and the ways to write them."""

import math
import re
from dataclasses import dataclass

EARTH_RADIUS_KM = 6371.0
_GRID = re.compile(r"[A-R]{2}(?:[0-9]{2}(?:[A-X]{2})?)?")
# Size of the square in degrees of longitude and latitude, by length of the locator.
_GRID_SIZE = {2: (20.0, 10.0), 4: (2.0, 1.0), 6: (2 / 24, 1 / 24)}


@dataclass(frozen=True)
class Location:
    latitude: float
    longitude: float
    name: str = ""

    def __post_init__(self) -> None:
        if not -90 <= self.latitude <= 90:
            raise ValueError("Latitude must be from 90 S to 90 N")
        if not -180 <= self.longitude <= 180:
            raise ValueError("Longitude must be from 180 W to 180 E")


def parse_grid(text: str) -> Location:
    """Centre of a grid square given by 2, 4 or 6 characters, such as IO91wm."""
    locator = text.strip().upper()
    if not _GRID.fullmatch(locator):
        raise ValueError("Use 2, 4 or 6 characters, like IO, IO91 or IO91wm")
    longitude = (ord(locator[0]) - 65) * 20 - 180.0
    latitude = (ord(locator[1]) - 65) * 10 - 90.0
    if len(locator) >= 4:
        longitude += int(locator[2]) * 2
        latitude += int(locator[3])
    if len(locator) == 6:
        longitude += (ord(locator[4]) - 65) / 12
        latitude += (ord(locator[5]) - 65) / 24
    width, height = _GRID_SIZE[len(locator)]
    name = locator[:4] + locator[4:].lower()
    return Location(latitude + height / 2, longitude + width / 2, name)


def format_grid(location: Location) -> str:
    """The 6-character grid square that contains the location."""
    # Count whole sub-squares, so rounding cannot give a digit of 10. The
    # north pole and 180 E belong to the last square. The tiny addition keeps
    # a point typed exactly on an edge in the square that starts there.
    column = min(int((location.longitude + 180) * 12 + 1e-9), 18 * 240 - 1)
    row = min(int((location.latitude + 90) * 24 + 1e-9), 18 * 240 - 1)
    return (
        chr(65 + column // 240)
        + chr(65 + row // 240)
        + str(column % 240 // 24)
        + str(row % 240 // 24)
        + chr(97 + column % 24)
        + chr(97 + row % 24)
    )


def parse_coordinates(text: str) -> Location:
    """Read latitude and longitude, as decimals or degrees and minutes."""
    help_text = "Use latitude then longitude, like 51.5, -0.12 or 51 30 N 0 7 W"
    cleaned = text.upper().replace("\N{MINUS SIGN}", "-")
    cleaned = re.sub(r"[°º'\"′″’”,;]", " ", cleaned)
    tokens = re.findall(r"[+-]?\d+(?:\.\d*)?|[+-]?\.\d+|[NSEW]|\S", cleaned)
    letters = [token for token in tokens if token in "NSEW"]
    try:
        numbers = [float(token) for token in tokens if token not in "NSEW"]
    except ValueError:
        raise ValueError(help_text) from None

    if not letters:
        if len(numbers) != 2:
            raise ValueError(help_text)
        return Location(*numbers)

    if len(letters) != 2 or (letters[0] in "NS") == (letters[1] in "NS"):
        raise ValueError("Give one of N or S, and one of E or W")
    # The letters come all before their numbers, or all after.
    split = tokens.index(letters[1]) if tokens[0] in "NSEW" else tokens.index(letters[0]) + 1
    values = {}
    for part in (tokens[:split], tokens[split:]):
        found = [token for token in part if token in "NSEW"]
        if len(found) != 1:
            raise ValueError(help_text)
        values["latitude" if found[0] in "NS" else "longitude"] = _degrees(
            [token for token in part if token not in "NSEW"], found[0], help_text
        )
    return Location(**values)


def _degrees(parts: list[str], letter: str, help_text: str) -> float:
    if not 1 <= len(parts) <= 3 or any(part[0] in "+-" for part in parts):
        raise ValueError(help_text)
    numbers = [float(part) for part in parts]
    if any(number >= 60 for number in numbers[1:]):
        raise ValueError("Minutes and seconds must be less than 60")
    value = sum(number / 60**power for power, number in enumerate(numbers))
    return -value if letter in "SW" else value


def format_coordinates(location: Location) -> str:
    north = "N" if location.latitude >= 0 else "S"
    east = "E" if location.longitude >= 0 else "W"
    return f"{abs(location.latitude):.2f} {north}  {abs(location.longitude):.2f} {east}"


def distance_km(one: Location, two: Location) -> float:
    """Shortest distance over the Earth's surface."""
    lat1, lat2 = math.radians(one.latitude), math.radians(two.latitude)
    half_lat = (lat2 - lat1) / 2
    half_lon = math.radians(two.longitude - one.longitude) / 2
    a = math.sin(half_lat) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(half_lon) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, a)))


def initial_bearing(start: Location, end: Location, long_path: bool) -> float:
    """Degrees from north at the start, to one decimal."""
    lat1, lat2 = math.radians(start.latitude), math.radians(end.latitude)
    turn = math.radians(end.longitude - start.longitude)
    y = math.sin(turn) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(turn)
    # Rounded here so that 359.96 becomes 0.0 and not 360.0.
    return round(math.degrees(math.atan2(y, x)) + (180 if long_path else 0), 1) % 360


def place_name(location: Location) -> str:
    return location.name or format_coordinates(location)
