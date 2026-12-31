"""The ionosphere as it is now: NOAA's GloTEC map. It never changes a prediction.

It is made every 10 minutes from satellite navigation signals:
https://www.swpc.noaa.gov/products/glotec
"""

import json
import math
import re
from array import array
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from hfpredictor.data.download import download
from hfpredictor.model.location import Location
from hfpredictor.model.muf_now import Layer

SERVER = "https://services.swpc.noaa.gov"
LIST_URL = f"{SERVER}/products/glotec/geojson_2d_urt.json"
LIST_END_BYTES = 2000  # the newest map is at the end of a long list
OLD_AFTER = timedelta(hours=2)
EARLY = timedelta(minutes=10)  # for a computer clock that is a little slow
USUAL_FLUX = 120.0  # hardly matters, so a map without space weather will do

COLUMNS, ROWS = 72, 72  # every 5 degrees from 177.5 W, every 2.5 from 88.75 S
MISSING = -999  # NOAA could not work out this point; often a few near a pole
MOST_GAPS = 100  # of 5184 points
_NAME = re.compile(rb'"(/products/glotec/geojson_2d_urt/\w+\.geojson)"')


@dataclass(frozen=True)
class IonosphereMap:
    time: datetime
    solar_flux: float
    density: array  # NmF2, electrons per cubic metre, from the south west, row by row
    height: array  # hmF2, km
    quality: array  # 0 where there are no measurements

    def is_old(self, now: datetime) -> bool:
        """Also true for a time still to come: that date cannot be trusted."""
        return not -EARLY <= now - self.time <= OLD_AFTER

    def layer(self, place: Location) -> Layer:
        x = (place.longitude + 177.5) / 5
        y = min(max((place.latitude + 88.75) / 2.5, 0.0), ROWS - 1.0)
        column, row = math.floor(x), min(math.floor(y), ROWS - 2)
        density = height = quality = 0.0
        for right, across in ((0, 1 - (x - column)), (1, x - column)):
            for up, along in ((0, 1 - (y - row)), (1, y - row)):
                point = (row + up) * COLUMNS + (column + right) % COLUMNS
                share = across * along
                density += share * self.density[point]
                height += share * self.height[point]
                quality += share * self.quality[point]
        # foF2 in MHz from the number of electrons
        return Layer(8.98e-6 * math.sqrt(density), height, quality >= 0.5)


def fetch_ionosphere(
    solar_flux: float = USUAL_FLUX, fetch: Callable[..., bytes] = download
) -> IonosphereMap:
    """Raises OSError or ValueError."""
    names = _NAME.findall(fetch(LIST_URL, last_bytes=LIST_END_BYTES))
    if not names:
        raise ValueError("NOAA's list of ionosphere maps has an unexpected layout")
    return read_ionosphere(fetch(SERVER + names[-1].decode("ascii")), solar_flux)


def read_ionosphere(content: bytes, solar_flux: float) -> IonosphereMap:
    size = ROWS * COLUMNS
    density, height, quality = (array("d", [math.nan]) * size for _ in range(3))
    try:
        found = json.loads(content)
        time = datetime.fromisoformat(found["time_tag"].replace("Z", "+00:00"))
        for feature in found["features"]:
            longitude, latitude = feature["geometry"]["coordinates"][:2]
            column, row = (longitude + 177.5) / 5, (latitude + 88.75) / 2.5
            if column % 1 or row % 1 or not (0 <= column < COLUMNS and 0 <= row < ROWS):
                raise ValueError
            point = int(row) * COLUMNS + int(column)
            values = feature["properties"]
            if values["NmF2"] == MISSING or values["hmF2"] == MISSING:
                continue
            density[point] = values["NmF2"]
            height[point] = values["hmF2"]
            quality[point] = values["quality_flag"]
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise ValueError("NOAA's ionosphere map has an unexpected layout") from None
    _fill_gaps(density, height, quality)
    # A point still missing is "not a number", which fails these too.
    if (
        time.tzinfo is None
        or not all(1e8 <= value <= 1e14 for value in density)
        or not all(100 <= value <= 1000 for value in height)
        or not all(0 <= value <= 5 for value in quality)
    ):
        raise ValueError("NOAA's ionosphere map is incomplete or out of range")
    return IonosphereMap(time.astimezone(UTC), solar_flux, density, height, quality)


def _fill_gaps(density: array, height: array, quality: array) -> None:
    """Give a few missing points the average of those around them."""
    gaps = [point for point, value in enumerate(density) if math.isnan(value)]
    if len(gaps) > MOST_GAPS:
        return
    while gaps:
        found = {}
        for point in gaps:
            row, column = divmod(point, COLUMNS)
            around = [
                y * COLUMNS + (column + x) % COLUMNS
                for y in range(max(row - 1, 0), min(row + 2, ROWS))
                for x in (-1, 0, 1)
            ]
            known = [one for one in around if not math.isnan(density[one])]
            if known:
                found[point] = [
                    sum(values[one] for one in known) / len(known) for values in (density, height)
                ]
        for point, (dense, high) in found.items():
            density[point], height[point], quality[point] = dense, high, 0.0
        gaps = [point for point in gaps if point not in found]
