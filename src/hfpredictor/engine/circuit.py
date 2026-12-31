"""Predict one path: write the input, run the engine, read the output."""

import math
import re
import threading

from hfpredictor.engine.deck import antenna_files, circuit_deck
from hfpredictor.engine.runner import EngineJob, EngineRunner, RunKind
from hfpredictor.model.circuit import Cell, CircuitRequest, CircuitResult
from hfpredictor.model.location import Location

_ROWS = {
    "MODE": "mode",
    "TANGLE": "angle",
    "MUFday": "muf_days",
    "DBU": "field_strength",
    "S DBW": "signal",
    "N DBW": "noise",
    "SNR": "snr",
    "REL": "reliability",
    "TGAIN": "transmit_gain",
    "RGAIN": "receive_gain",
}
# Each row has 12 columns of 5 characters, the MUF's first, then its label.
_FIRST, _WIDTH, _LABEL = 6, 5, 67
# Positions, then the two bearings and the distance in nautical miles and km.
_PATH = re.compile(r".*[NS].*[EW] -.*[NS].*[EW]\s+([\d.]+)\s+([\d.]+)\s+[\d.]+\s+([\d.]+)\s*$")


def predict_circuit(
    runner: EngineRunner, request: CircuitRequest, cancel: threading.Event | None = None
) -> CircuitResult:
    bearings = (
        _bearing(request.transmitter, request.receiver, request.long_path),
        _bearing(request.receiver, request.transmitter, request.long_path),
    )
    job = EngineJob(
        RunKind.CIRCUIT,
        circuit_deck(request, bearings),
        # Reading it is the completeness check.
        lambda outputs: read_circuit(outputs[0], request) and None,
        files=antenna_files(request),
    )
    (text,) = runner.run(job, cancel)
    return read_circuit(text, request)


_MAY_OVERFLOW = ("field_strength", "signal", "snr")


def read_circuit(text: str, request: CircuitRequest) -> CircuitResult:
    """Read the output. Raises ValueError if anything expected is missing."""
    path = None
    hours: dict[int, dict[str, list[str]]] = {}
    current: dict[str, list[str]] = {}
    lines = text.splitlines()
    for number, line in enumerate(lines):
        if "AZIMUTHS" in line and path is None and number + 1 < len(lines):
            path = _PATH.match(lines[number + 1])
        label = line[_LABEL:].strip()
        if label == "FREQ":
            hour = int(float(line[1:_FIRST]))
            if hour in hours:
                raise ValueError(f"hour {hour} appears twice")
            current = hours[hour] = {}
        if label in _ROWS or label == "FREQ":
            current[label] = [
                line[start : start + _WIDTH].strip()
                for start in range(_FIRST, _FIRST + 12 * _WIDTH, _WIDTH)
            ]
    if path is None:
        raise ValueError("the path line is missing")
    if sorted(hours) != list(range(1, 25)):
        raise ValueError(f"only {len(hours)} of 24 hours found")

    in_order = [hours[hour or 24] for hour in range(24)]  # hour 24 is 00 UTC
    return CircuitResult(
        request=request,
        distance_km=float(path[3]),
        bearing=float(path[1]) % 360,
        return_bearing=float(path[2]) % 360,
        muf=tuple(_number(rows["FREQ"][0]) for rows in in_order),
        cells=tuple(_cells(rows, request) for rows in in_order),
    )


def _cells(rows: dict[str, list[str]], request: CircuitRequest) -> tuple[Cell, ...]:
    missing = _ROWS.keys() - rows.keys()
    if missing:
        raise ValueError(f"rows missing: {', '.join(sorted(missing))}")
    cells = []
    for column, band in enumerate(request.bands, start=1):
        if abs(_number(rows["FREQ"][column]) - band.frequency) > 0.0501:
            raise ValueError(f"{band.frequency} MHz expected, found {rows['FREQ'][column]}")
        values = {
            name: rows[label][column] if name == "mode" else _number(rows[label][column])
            for label, name in _ROWS.items()
            if not (name in _MAY_OVERFLOW and rows[label][column] == "*" * _WIDTH)
        }
        if len(values) < len(_ROWS):
            # Too weak for five characters, below -999. Then no day can work.
            if values["reliability"] != 0:
                raise ValueError("a signal too weak to print, but usable")
            values = dict.fromkeys(_MAY_OVERFLOW, -math.inf) | values
        cells.append(Cell(**values))
    return tuple(cells)


def _number(text: str) -> float:
    value = float(text)  # also refuses "-" and "*****"
    if not math.isfinite(value):
        raise ValueError(f"unusable number {text}")
    return value


def _bearing(start: Location, end: Location, long_path: bool) -> float:
    lat1, lat2 = math.radians(start.latitude), math.radians(end.latitude)
    turn = math.radians(end.longitude - start.longitude)
    y = math.sin(turn) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(turn)
    # Rounded here so that 359.96 becomes 0.0 and not 360.0.
    return round(math.degrees(math.atan2(y, x)) + (180 if long_path else 0), 1) % 360
