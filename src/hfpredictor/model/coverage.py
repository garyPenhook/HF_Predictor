"""A world map to predict, and the prediction."""

import enum
import math
from dataclasses import dataclass

from hfpredictor.model.circuit import Antenna, AntennaKind, Band, Cell, Ground, Usability
from hfpredictor.model.location import Location

GRID = 61  # points each way: every 6 degrees of longitude, 3 of latitude
DIRECTIONAL = {AntennaKind.DIPOLE, AntennaKind.YAGI}


class Direction(enum.Enum):
    HEARD = "Where am I heard?"  # one transmitter, receivers everywhere
    HEAR = "What can I hear?"  # one receiver, transmitters everywhere


@dataclass(frozen=True)
class MapRequest:
    """Everything that affects one map: one band at one hour."""

    direction: Direction
    station: Location  # the fixed end
    hour: int  # UTC, 0 to 23
    band: Band
    month: int
    sunspots: int  # after scaling; the engine takes whole numbers for maps
    transmit_antenna: Antenna
    receive_antenna: Antenna
    power_kw: float
    required_snr: int
    noise: int = 145
    minimum_angle: float = 3
    required_reliability: int = 90
    long_path: bool = False
    ground: Ground = Ground.AVERAGE

    def __post_init__(self) -> None:
        heard = self.direction is Direction.HEARD
        own = self.transmit_antenna if heard else self.receive_antenna
        if own.kind in DIRECTIONAL and own.bearing is None:
            raise ValueError("The antenna needs a direction: there is no other end to point at")
        for name, value, low, high in (
            ("Hour", self.hour, 0, 23),
            ("Frequency in MHz", self.band.frequency, 2, 30),
            ("Month", self.month, 1, 12),
            ("Sunspot number", self.sunspots, 0, 300),
            ("Power in kW", self.power_kw, 0.0001, 2000),
            ("Required SNR", self.required_snr, -30, 99),
            ("Noise", self.noise, 100, 200),
            ("Lowest angle", self.minimum_angle, 0.1, 40),
            ("Required reliability", self.required_reliability, 10, 99),
        ):
            if not low <= value <= high:
                raise ValueError(f"{name} must be from {low} to {high}")
        for whole in (self.sunspots, self.required_snr, self.noise, self.required_reliability):
            if whole != int(whole):
                raise ValueError("Maps need whole numbers for sunspots, SNR, noise and reliability")


@dataclass(frozen=True)
class MapPoint:
    muf: float
    mode: str
    angle: float
    signal: float
    snr: float
    reliability: float

    def usability(self, required_reliability: float) -> Usability:
        return Cell.usability(self, required_reliability)


@dataclass(frozen=True)
class CoverageMap:
    request: MapRequest
    points: tuple[MapPoint, ...]  # rows from south to north, each from 180 W to 180 E

    def nearest(self, latitude: float, longitude: float) -> MapPoint:
        column = round((longitude + 180) / 360 * (GRID - 1))
        row = round((latitude + 90) / 180 * (GRID - 1))
        return self.points[row * GRID + column]


def sun_overhead(month: int, hour: float) -> tuple[float, float]:
    """Latitude and longitude under the sun, mid-month. Good to a few degrees."""
    day = (month - 1) * 30.4 + 15
    latitude = -23.44 * math.cos(math.radians(360 / 365 * (day + 10)))
    return latitude, (180 - 15 * hour + 180) % 360 - 180


def day_night_line(month: int, hour: float, steps: int = 720) -> list[tuple[float, float]]:
    """Points, as latitude and longitude, where the sun is on the horizon."""
    latitude, longitude = (math.radians(v) for v in sun_overhead(month, hour))
    points = []
    for step in range(steps + 1):
        angle = math.tau * step / steps
        lat = math.asin(math.cos(latitude) * math.cos(angle))
        lon = longitude + math.atan2(math.sin(angle), -math.sin(latitude) * math.cos(angle))
        points.append((math.degrees(lat), (math.degrees(lon) + 180) % 360 - 180))
    return points
