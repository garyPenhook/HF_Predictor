"""Countries, cities and broadcast sites, and searching them."""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from hfpredictor.model.location import Location

_LINE = re.compile(
    r"(?P<name>\S.*?)\s+(\d{1,2}) (\d{2}) ([NS])\s+(\d{1,3}) (\d{2}) ([EW])(?:\s|$)"
)
_WORD = re.compile(r"[^\W\d_][\w']*")
_COUNTRIES = "dxcc1.geo"
_BROADCAST = "hflist05082006.geo"
_CITIES = (
    "africa.geo",
    "caribean.geo",
    "europe.geo",
    "fareast.geo",
    "namerica.geo",
    "oceanic.geo",
    "samerica.geo",
    "westasia.geo",
)
# The supplied country list dates from about 2006.
_RENAMED = {
    "3DA Swaziland": "3DA Eswatini",
    "4W East Timor (UNTAET)": "4W Timor-Leste",
    "9Q Dem. Rep. Congo (Zaire)": "9Q Dem. Rep. Congo",
    "OH0 Eland Is": "OH0 Aland Is",
    "OJ0 Mdrket Reef": "OJ0 Market Reef",
    "PJ2 Neth Antilles": "PJ2 Curacao",
    "PJ5 St Maarten, Saba, St Eus": "PJ5 Saba & St Eustatius",
    "T8 Belau": "T8 Palau",
    "YU Yugoslavia": "YU Serbia",
    "Z3 Macedonia": "Z3 North Macedonia",
    "ZK1 No. Cook Is": "E5 North Cook Is",
    "ZK1 So. Cook Is": "E5 South Cook Is",
    "ZK2 Niue": "E6 Niue",
}
_ADDED = (
    ("4O Montenegro", 42.4, 19.3),
    ("FJ St Barthelemy", 17.9, -62.8),
    ("PJ4 Bonaire", 12.2, -68.3),
    ("PJ7 Sint Maarten", 18.0, -63.1),
    ("Z6 Kosovo", 42.7, 21.2),
    ("Z8 South Sudan", 4.9, 31.6),
)


@dataclass(frozen=True)
class Place:
    name: str
    detail: str  # country, or what kind of place it is
    location: Location

    @property
    def label(self) -> str:
        return f"{self.name}, {self.detail}" if self.detail else self.name


class PlaceList:
    """Places in order of importance, with a search as the user types."""

    def __init__(self, places: Iterable[Place]):
        unique = {place.label: place for place in reversed(list(places))}
        self.places = tuple(reversed(unique.values()))
        self._keys = [(plain(p.name), plain(p.label), _aliases(p)) for p in self.places]

    def search(self, text: str, limit: int = 30) -> list[Place]:
        wanted = plain(text)
        if not wanted:
            return []
        found = []
        for order, (name, label, aliases) in enumerate(self._keys):
            words = name.split()
            if wanted == label or wanted in aliases:
                rank = 0
            elif words and words[0] == wanted:  # a call sign prefix
                rank = 1
            elif " ".join(words[1:]).startswith(wanted):  # the name after a prefix
                rank = 2
            elif name.startswith(wanted):
                rank = 3
            elif f" {wanted}" in f" {label}":
                rank = 4
            else:
                continue
            found.append((rank, order))
        return [self.places[order] for _, order in sorted(found)[:limit]]

    def exact(self, text: str) -> Place | None:
        """The place with this name or label, if there is exactly one."""
        wanted = plain(text)
        by_label = [self.places[i] for i, key in enumerate(self._keys) if key[1] == wanted]
        by_name = [self.places[i] for i, key in enumerate(self._keys) if wanted in key[2]]
        found = by_label or by_name
        return found[0] if len(found) == 1 else None


def load_places(engine_data: Path) -> list[Place]:
    """Countries first, then broadcast sites, then cities."""
    folder = engine_data / "geocity"
    places = []
    for name, location in _read(folder / _COUNTRIES):
        name = _RENAMED.get(name, name).replace(" So. ", " South ").replace(" No. ", " North ")
        places.append(_place(name, "country", location))
    places += [_place(name, "country", Location(lat, lon)) for name, lat, lon in _ADDED]
    for text, location in _read(folder / _BROADCAST):
        name, detail = _split(re.sub(r"^[A-Z0-9]{2,3}\s+", "", text))  # without the site's code
        places.append(_place(name, f"{detail} broadcast site".strip(), location))
    for file in _CITIES:
        for text, location in _read(folder / file):
            name, detail = _split(text)
            places.append(_place(_title(name), _title(detail), location))
    return places


def _place(name: str, detail: str, location: Location) -> Place:
    label = f"{name}, {detail}" if detail and detail != "country" else name
    return Place(name, detail, Location(location.latitude, location.longitude, label))


def _read(path: Path) -> list[tuple[str, Location]]:
    found = []
    for line in path.read_bytes().splitlines():
        match = _LINE.match(_decode(line))
        if match is None:
            continue  # title, heading or empty
        name, *position = match.groups()
        latitude = (int(position[0]) + int(position[1]) / 60) * (-1 if position[2] == "S" else 1)
        longitude = (int(position[3]) + int(position[4]) / 60) * (-1 if position[5] == "W" else 1)
        try:
            found.append((name.strip(), Location(latitude, longitude)))
        except ValueError:
            continue  # a wrong line in the old list
    return found


def _decode(line: bytes) -> str:
    """The files mix two encodings. Their accented letters do not overlap."""
    accents = [byte for byte in line if byte > 127]
    return line.decode("latin-1" if accents and min(accents) >= 0xC0 else "cp437")


def _aliases(place: Place) -> set[str]:
    """Every name a person may use for this place, for finding doubles."""
    name = plain(place.name)
    found = {name}
    if place.detail == "country":
        found.add(name.partition(" ")[2])  # without the call sign prefix
    main, bracket, other = name.partition(" (")
    if bracket:
        found |= {main, other.rstrip(")")}
    return found - {""}


def _split(text: str) -> tuple[str, str]:
    """Separate the place from the country, which is set apart by spaces."""
    parts = re.split(r"\s{2,}", text.replace("{", " ").replace("}", " ").strip())
    return parts[0], ", ".join(parts[1:])


def _title(text: str) -> str:
    if text in {"USA", "UK"} or (len(text) <= 3 and text.isupper()):
        return text
    return ", ".join(
        part if part == "USA" or len(part) == 2 else _WORD.sub(lambda word: word[0].capitalize(), part)
        for part in text.split(", ")
    )


def plain(text: str) -> str:
    """Lower case without accents or repeated spaces, for comparing."""
    decomposed = unicodedata.normalize("NFKD", text)
    bare = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(bare.casefold().split())
