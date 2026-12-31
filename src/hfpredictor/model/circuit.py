"""A path to predict, and the prediction."""

import enum
from dataclasses import dataclass

from hfpredictor.model.location import Location, distance_km

SMOOTHING_DISTANCE_KM = 7000  # voacap.com: use method 30 for longer paths
LONG_WAY_ROUND_KM = 40030
MAX_FREQUENCIES = 11


class AntennaKind(enum.Enum):
    DIPOLE = "Horizontal dipole"
    YAGI = "Yagi"
    VERTICAL = "Quarter-wave vertical"
    WHIP = "Shortwave whip"
    BROADCAST = "Broadcast curtain (17 dBi)"
    FIXED = "Fixed gain, all directions"


class Ground(enum.Enum):
    """Dielectric constant and conductivity in S/m."""

    POOR = (4, 0.001)
    AVERAGE = (13, 0.005)


@dataclass(frozen=True)
class Antenna:
    kind: AntennaKind
    height_m: float = 10.0  # dipole and yagi
    elements: int = 3  # yagi
    gain_dbi: float = 0.0  # fixed gain
    bearing: float | None = None  # None points it at the other end

    def __post_init__(self) -> None:
        if not 1 <= self.height_m <= 100:
            raise ValueError("Antenna height must be from 1 to 100 m")
        if not 2 <= self.elements <= 10:
            raise ValueError("A yagi must have from 2 to 10 elements")
        if not -30 <= self.gain_dbi <= 30:
            raise ValueError("Antenna gain must be from -30 to 30 dBi")
        if self.bearing is not None and not 0 <= self.bearing < 360:
            raise ValueError("Antenna direction must be from 0 to 359 degrees")


@dataclass(frozen=True)
class Mode:
    name: str
    required_snr: float  # dB-Hz


# Sources are in docs/DESIGN.md, section 5.1.
MODES = (
    Mode("CW", 24),
    Mode("SSB", 45),
    Mode("FT8", 13),
    Mode("WSPR", 3),
    Mode("AM broadcast", 67),
)


@dataclass(frozen=True)
class Band:
    name: str
    frequency: float  # MHz


HAM_BANDS = (
    Band("80 m", 3.6),
    Band("60 m", 5.36),
    Band("40 m", 7.1),
    Band("30 m", 10.12),
    Band("20 m", 14.1),
    Band("17 m", 18.1),
    Band("15 m", 21.1),
    Band("12 m", 24.93),
    Band("10 m", 28.3),
)
BROADCAST_BANDS = (
    Band("75 m", 3.95),
    Band("60 m", 4.9),
    Band("49 m", 6.05),
    Band("41 m", 7.35),
    Band("31 m", 9.65),
    Band("25 m", 11.85),
    Band("22 m", 13.7),
    Band("19 m", 15.4),
    Band("16 m", 17.7),
    Band("13 m", 21.65),
    Band("11 m", 25.8),
)


@dataclass(frozen=True)
class CircuitRequest:
    """Everything that affects the answer."""

    transmitter: Location
    receiver: Location
    month: int
    year: int  # printed only; it does not change the result
    sunspots: float  # after scaling
    bands: tuple[Band, ...]
    transmit_antenna: Antenna
    receive_antenna: Antenna
    power_kw: float
    required_snr: float
    noise: float = 145  # dB below 1 W, in 1 Hz at 3 MHz
    minimum_angle: float = 3
    required_reliability: float = 90  # percent of days
    long_path: bool = False
    ground: Ground = Ground.AVERAGE

    def __post_init__(self) -> None:
        def check(value: float, low: float, high: float, what: str) -> None:
            if not low <= value <= high:  # also refuses "not a number"
                raise ValueError(f"{what} must be from {low:g} to {high:g}")

        check(self.month, 1, 12, "Month")
        check(self.year, 1900, 2100, "Year")
        check(self.sunspots, 0, 300, "Sunspot number")
        check(self.power_kw, 0.0001, 2000, "Power in kW")
        check(self.required_snr, -30, 99, "Required SNR")
        check(self.noise, 100, 200, "Noise")
        check(self.minimum_angle, 0.1, 40, "Minimum takeoff angle")
        check(self.required_reliability, 10, 99, "Required reliability")
        check(len(self.bands), 1, MAX_FREQUENCIES, "The number of frequencies")
        for band in self.bands:
            check(band.frequency, 2, 30, "Frequency in MHz")
        if distance_km(self.transmitter, self.receiver) < 1:
            raise ValueError("From and To are the same place")

    @property
    def distance_km(self) -> float:
        short = distance_km(self.transmitter, self.receiver)
        return LONG_WAY_ROUND_KM - short if self.long_path else short

    @property
    def method(self) -> int:
        return 30 if self.distance_km > SMOOTHING_DISTANCE_KM else 20


class Usability(enum.Enum):
    GOOD = "Good"
    MARGINAL = "Marginal"
    UNLIKELY = "Unlikely"


@dataclass(frozen=True)
class Cell:
    """VOACAP's numbers for one hour and frequency, as printed."""

    mode: str  # hops and layer, such as 2F2
    angle: float  # takeoff, degrees
    muf_days: float  # fraction of days the MUF is above this frequency
    field_strength: float  # dB above 1 uV/m
    signal: float  # dBW
    noise: float  # dBW in 1 Hz
    snr: float  # dB-Hz, median
    # Field strength, signal and SNR are minus infinity if too weak to print.
    reliability: float  # fraction of days the required SNR is reached
    transmit_gain: float  # dBi
    receive_gain: float  # dBi

    def usability(self, required_reliability: float) -> Usability:
        if self.reliability * 100 >= required_reliability - 1e-6:
            return Usability.GOOD
        return Usability.MARGINAL if self.reliability >= 0.5 else Usability.UNLIKELY


@dataclass(frozen=True)
class CircuitResult:
    request: CircuitRequest
    distance_km: float
    bearing: float  # degrees, from the transmitter
    return_bearing: float  # degrees, from the receiver
    muf: tuple[float, ...]  # MHz, by hour from 0 to 23 UTC
    cells: tuple[tuple[Cell, ...], ...]  # by hour, then band

    def best_band(self, hour: int) -> int | None:
        """The band most likely to work, or None if every band is unlikely."""
        cells = self.cells[hour]
        best = max(range(len(cells)), key=lambda band: (cells[band].reliability, cells[band].snr))
        level = cells[best].usability(self.request.required_reliability)
        return None if level is Usability.UNLIKELY else best
