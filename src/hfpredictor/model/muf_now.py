"""The highest usable frequency on a path, from a map of the ionosphere.

ITU-R P.1240-2 for the frequency, P.1239 for the E layer. The F1 layer is left out.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from hfpredictor.model.location import EARTH_RADIUS_KM, Location, distance_km

LONGEST_HOP_KM = 4000
EQUATOR_KM = 40030
# Waves turn back as if from a mirror above the layer's peak. With this value the
# hops become too long at the same distance as in VOACAP (docs/DESIGN.md, 2b).
REFLECTION = 1.2
E_LAYER_KM = 110


@dataclass(frozen=True)
class Layer:
    """The F2 layer above one place."""

    critical_frequency: float  # foF2, MHz
    height_km: float  # hmF2
    measured: bool  # False: no measurements near, so only an estimate


class Ionosphere(Protocol):
    time: datetime
    solar_flux: float

    def layer(self, place: Location) -> Layer: ...


@dataclass(frozen=True)
class MufNow:
    time: datetime
    frequency: float  # MHz
    measured: bool


def muf_now(
    ionosphere: Ionosphere,
    start: Location,
    end: Location,
    long_path: bool,
    minimum_angle: float = 3,
) -> MufNow:
    distance = distance_km(start, end)
    if long_path:
        distance = EQUATOR_KM - distance

    def along(km: float) -> Location:
        return _along(start, end, km, long_path)

    layer_e = _e_layer_muf(ionosphere, along, distance, minimum_angle)
    hop = _HopModel(ionosphere, along(distance / 2), minimum_angle)
    if distance <= hop.longest:
        return MufNow(ionosphere.time, max(hop.muf(distance), layer_e), hop.layer.measured)
    # Several hops. The first and the last one decide, and the weaker sets the limit.
    length = distance / math.ceil(distance / hop.longest)
    ends = [
        _HopModel(ionosphere, along(km), minimum_angle)
        for km in (length / 2, distance - length / 2)
    ]
    frequency = min(end.muf(min(length, end.longest)) for end in ends)
    return MufNow(ionosphere.time, max(frequency, layer_e), all(end.layer.measured for end in ends))


class _HopModel:
    """P.1240 section 3, at one place."""

    def __init__(self, ionosphere: Ionosphere, place: Location, minimum_angle: float):
        self.layer = ionosphere.layer(place)
        # Shimazaki's relation, equation 2 of ITU-R P.533, turned round.
        m = 1490 / (self.layer.height_km + 176)
        x = max(2.0, self.layer.critical_frequency / e_layer(ionosphere, place))
        self._b = m - 0.124 + (m * m - 4) * (0.0215 + 0.005 * math.sin(7.854 / x - 1.9635))
        self._scale = 4780 + (12610 + 2140 / x**2 - 49720 / x**4 + 688900 / x**6) * (
            1 / self._b - 0.303
        )
        self._scale = min(self._scale, LONGEST_HOP_KM)
        # A longer hop would have to leave below the lowest angle, as in VOACAP.
        height = min(self.layer.height_km * REFLECTION, 500)
        self.longest = min(self._scale, _longest_hop(height, minimum_angle))
        self._gyro = _gyrofrequency(place)

    def muf(self, distance: float) -> float:
        factor = 1 + self._shape(distance) / self._shape(3000) * (self._b - 1)
        extra = self._gyro / 2 * (1 - distance / self._scale)
        return factor * self.layer.critical_frequency + extra

    def _shape(self, distance: float) -> float:
        z = 1 - 2 * distance / self._scale
        terms = (0.74, -0.591, -0.424, -0.090, 0.088, 0.181, 0.096)
        return sum(term * z**power for power, term in enumerate(terms))


def _e_layer_muf(
    ionosphere: Ionosphere,
    along: Callable[[float], Location],
    distance: float,
    minimum_angle: float,
) -> float:
    """By one or two hops, or 0. The factor is from P.1240 section 5.

    For two hops P.1240 takes the factor for 2000 km whatever the length. The real
    hop length and the weaker hop are used here, as in P.533 section 3.3.
    """
    hops = max(1, math.ceil(distance / min(2000, _longest_hop(E_LAYER_KM, minimum_angle))))
    if hops > 2:
        return 0.0
    x = (distance / hops - 1150) / 1150
    factor = 3.94 + 2.80 * x - 1.70 * x**2 - 0.60 * x**3 + 0.96 * x**4
    centres = [along(distance * (hop + 0.5) / hops) for hop in range(hops)]
    return factor * min(e_layer(ionosphere, place) for place in centres)


def _longest_hop(height_km: float, minimum_angle: float) -> float:
    angle = math.radians(minimum_angle)
    turn = math.acos(math.cos(angle) / (1 + height_km / EARTH_RADIUS_KM)) - angle
    return 2 * EARTH_RADIUS_KM * turn


def e_layer(ionosphere: Ionosphere, place: Location) -> float:
    """foE in MHz, from the sun's height: P.1239 section 4."""
    sun_latitude, sun_longitude = _sun(ionosphere.time)
    latitude, sun = math.radians(place.latitude), math.radians(sun_latitude)
    turn = math.radians((place.longitude - sun_longitude + 180) % 360 - 180)
    cosine = math.sin(latitude) * math.sin(sun)
    cosine += math.cos(latitude) * math.cos(sun) * math.cos(turn)
    zenith = math.degrees(math.acos(max(-1.0, min(1.0, cosine))))

    flux = ionosphere.solar_flux
    activity = 1 + 0.0094 * (flux - 66)
    if abs(place.latitude) < 32:
        exponent, main = -1.93 + 1.92 * math.cos(latitude), 23 + 116 * math.cos(latitude)
    else:
        exponent, main = 0.11 - 0.49 * math.cos(latitude), 92 + 35 * math.cos(latitude)
    season_angle = min(abs(place.latitude - sun_latitude), 80.0)
    season = math.cos(math.radians(season_angle)) ** exponent
    power = 1.31 if abs(place.latitude) <= 12 else 1.20
    if zenith <= 73:
        day = math.cos(math.radians(zenith)) ** power
    elif zenith < 90:
        day = math.cos(math.radians(zenith - 6.27e-13 * (zenith - 50) ** 8)) ** power
    else:
        day = 0.072**power * math.exp(25.2 - 0.28 * zenith)
        sunset = -math.tan(latitude) * math.tan(sun)
        if abs(sunset) < 1:  # otherwise the sun does not rise
            hours = (turn - math.acos(sunset)) % math.tau * 12 / math.pi
            day = max(day, 0.072**power * math.exp(-1.4 * hours))
    lowest = 0.004 * (1 + 0.021 * flux) ** 2
    return max(activity * season * main * day, lowest) ** 0.25


def _sun(time: datetime) -> tuple[float, float]:
    """Latitude and longitude under the sun, to within a few degrees."""
    day = time.timetuple().tm_yday
    latitude = -23.44 * math.cos(math.radians(360 / 365 * (day + 10)))
    return latitude, 180 - 15 * (time.hour + time.minute / 60)


def _gyrofrequency(place: Location) -> float:
    """In MHz at 300 km, for the Earth as a simple magnet. Right to about 0.2 MHz."""
    pole_latitude, pole_longitude = math.radians(78.3), math.radians(-69)
    latitude, longitude = math.radians(place.latitude), math.radians(place.longitude)
    sine = math.sin(pole_latitude) * math.sin(latitude)
    sine += math.cos(pole_latitude) * math.cos(latitude) * math.cos(longitude - pole_longitude)
    return 0.76 * math.sqrt(1 + 3 * sine * sine)


def _along(start: Location, end: Location, km: float, long_path: bool) -> Location:
    """The point this far from the start on the great circle."""
    a = _vector(start)
    b = _vector(end)
    dot = sum(p * q for p, q in zip(a, b))
    side = [q - dot * p for p, q in zip(a, b)]
    size = math.sqrt(sum(v * v for v in side))
    if size < 1e-9:  # the same place, or exactly opposite: any direction will do
        side, size = [-a[2] * a[0], -a[2] * a[1], 1 - a[2] * a[2]], 0.0
        size = math.sqrt(sum(v * v for v in side))
        if size < 1e-9:
            side, size = [1.0, 0.0, 0.0], 1.0
    angle = km / EQUATOR_KM * math.tau * (-1 if long_path else 1)
    x, y, z = (p * math.cos(angle) + q / size * math.sin(angle) for p, q in zip(a, side))
    return Location(math.degrees(math.asin(max(-1.0, min(1.0, z)))), math.degrees(math.atan2(y, x)))


def _vector(place: Location) -> tuple[float, float, float]:
    latitude, longitude = math.radians(place.latitude), math.radians(place.longitude)
    return (
        math.cos(latitude) * math.cos(longitude),
        math.cos(latitude) * math.sin(longitude),
        math.sin(latitude),
    )
