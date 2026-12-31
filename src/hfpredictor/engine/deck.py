"""Write VOACAP's fixed-width input."""

from hfpredictor.model.circuit import Antenna, AntennaKind, CircuitRequest, Ground
from hfpredictor.model.location import Location

TRANSMIT_FILE = "tx.voa"
RECEIVE_FILE = "rx.voa"
# Supplied with the engine and used unchanged.
_SUPPLIED = {
    AntennaKind.WHIP: "default/swwhip.voa",
    AntennaKind.BROADCAST: "default/const17.voa",
}


def circuit_deck(request: CircuitRequest, bearings: tuple[float, float]) -> str:
    """Input cards. `bearings` are from the transmitter and from the receiver."""
    frequencies = [band.frequency for band in request.bands]
    frequencies += [0.0] * (11 - len(frequencies))
    # The antennas read the letter, the path calculation reads the number.
    path = "L     1" if request.long_path else "S     0"
    cards = [
        "LINEMAX      55",
        "COEFFS    CCIR",
        "TIME          1   24    1    1",
        # No day: with a day VOACAP switches to different ionosphere data.
        f"MONTH      {request.year:4d}{_fixed(request.month, 5, 2)}",
        f"SUNSPOT   {_fixed(request.sunspots, 5, 1)}",
        "LABEL     TX                  RX",
        f"CIRCUIT   {_position(request.transmitter, 5)}{_position(request.receiver, 9)}  {path}",
        f"SYSTEM    {_fixed(1, 5, 0)}{_fixed(request.noise, 5, 0)}"
        f"{_fixed(request.minimum_angle, 5, 2)}{_fixed(request.required_reliability, 5, 0)}"
        f"{_fixed(request.required_snr, 5, 1)}{_fixed(3, 5, 2)}{_fixed(0.1, 5, 2)}",
        "FPROB      1.00 1.00 1.00 0.00",
        _antenna_card(1, request.transmit_antenna, bearings[0], request.power_kw),
        _antenna_card(2, request.receive_antenna, bearings[1], 0),
        "FREQUENCY $" + "".join(_fixed(frequency, 6, 3) for frequency in frequencies),
        f"METHOD    {request.method:5d}    0",
        "EXECUTE",
        "QUIT",
    ]
    return "\n".join(cards) + "\n"


def antenna_files(request: CircuitRequest) -> dict[str, str]:
    """Antenna files this request needs in its own folder."""
    files = {}
    for name, antenna in (
        (TRANSMIT_FILE, request.transmit_antenna),
        (RECEIVE_FILE, request.receive_antenna),
    ):
        if antenna.kind not in _SUPPLIED:
            files[name] = _antenna_file(antenna, request.ground)
    return files


def _antenna_card(end: int, antenna: Antenna, bearing: float, power_kw: float) -> str:
    own_file = TRANSMIT_FILE if end == 1 else RECEIVE_FILE
    file = _SUPPLIED.get(antenna.kind, f"./{own_file}")
    # The engine takes a fixed gain from here, not from the antenna file.
    gain = antenna.gain_dbi if antenna.kind is AntennaKind.FIXED else 0.0
    beam = bearing if antenna.bearing is None else antenna.bearing
    last = power_kw if end == 1 else gain
    return (
        f"ANTENNA   {end:5d}{end:5d}    2   30{_fixed(gain, 10, 3)}"
        f"[{file:<21}]{_fixed(beam % 360, 5, 1)}{_fixed(last, 10, 4)}"
    )


def _antenna_file(antenna: Antenna, ground: Ground) -> str:
    """Negative lengths are in wavelengths, positive ones in metres."""
    dielectric, conductivity = ground.value
    match antenna.kind:
        case AntennaKind.FIXED:
            return _parameters([0, 0])
        case AntennaKind.VERTICAL:  # height, extra gain
            kind, shape = 22, [-0.25, 0]
        case AntennaKind.DIPOLE:  # length, height, extra gain
            kind, shape = 23, [-0.5, antenna.height_m, 0]
        case AntennaKind.YAGI:
            # Height, then driven, reflector and director lengths, director and
            # reflector spacing, and elements. Sizes are the engine's sample.
            kind = 34
            shape = [antenna.height_m, -0.5, -0.58, -0.45, -0.128, -0.235, antenna.elements]
        case _:
            raise ValueError(f"No antenna file for {antenna.kind}")
    return _parameters([0, kind, dielectric, conductivity, 10, *shape])


def _parameters(values: list[float]) -> str:
    lines = ["HFP antenna", f"{len(values):2d}    {len(values):2d} parameters"]
    return "\n".join(lines + [f"{value:g}" for value in values]) + "\n"


def _position(location: Location, width: int) -> str:
    latitude, longitude = round(location.latitude, 2), round(location.longitude, 2)
    return (
        f"{_fixed(abs(latitude), width, 2)}{'N' if latitude >= 0 else 'S'}"
        f"{_fixed(abs(longitude), 9, 2)}{'E' if longitude >= 0 else 'W'}"
    )


def _fixed(value: float, width: int, decimals: int) -> str:
    """A number that fits its column. A wider one would shift the card."""
    # Always with a point: without one the engine reads 145 as 1.45.
    text = f"{value:{width - 1}.0f}." if decimals == 0 else f"{value:{width}.{decimals}f}"
    if len(text) != width:
        raise ValueError(f"{value} does not fit in {width} characters")
    return text
